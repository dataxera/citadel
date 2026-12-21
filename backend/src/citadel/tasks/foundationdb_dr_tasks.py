# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import logging
from typing import Any
from kubernetes import client
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.requests import Request

from citadel.celery_app import app
from citadel.fw.model import get_engine, ts_now
from citadel.platform_service.doris_disaggregated.model import (
    DorisDisaggregatedPlatform,
    DorisDisaggregatedPlatformState,
)
from citadel.platform_service.doris_disaggregated.service import (
    DorisDisaggregatedPlatformService,
)
from citadel.platform_service.foundationdb.model import (
    FoundationDBPlatform,
    FoundationDBPlatformState,
)
from citadel.platform_service.foundationdb.service import (
    FDB_DR_AGENT_DEPLOYMENT_SUFFIX,
    FoundationDBPlatformService,
    _exec_in_dr_agent_pod,
    _inspect_fdb_cluster_cr,
    build_fdb_promote_dr_state,
)
from citadel.tasks.base import run_async
from citadel.tasks.resiliency import (
    acquire_task_lock,
    is_task_locked,
    release_task_lock,
    run_with_lock_heartbeat,
)
from citadel.tasks.tracker import sync_task_run

logger = logging.getLogger(__name__)

DR_LOCK_PREFIX = "foundationdb_dr"
DEFAULT_WAIT_TIMEOUT_SECONDS = 900
REVERSE_AGENT_WAIT_TIMEOUT_SECONDS = 120
DEFAULT_POLL_INTERVAL_SECONDS = 5


def _now_iso() -> str:
    """Return current UTC timestamp in ISO 8601 format."""
    return ts_now().isoformat()


def _make_background_request() -> Request:
    """Create a minimal Starlette Request for service instantiation in Celery."""
    return Request({"type": "http", "headers": []})


def _build_promote_dr_state(
    *,
    source_id: int | None = None,
    dr_tag: str = "default",
    dr_agent_count: int = 2,
    repoint_dependents: bool = True,
    run_id: int | None = None,
) -> dict[str, Any]:
    """Build initial dr_state payload for a multi-step FoundationDB DR promotion workflow."""
    return build_fdb_promote_dr_state(
        source_id=source_id,
        dr_tag=dr_tag,
        dr_agent_count=dr_agent_count,
        repoint_dependents=repoint_dependents,
        run_id=run_id,
    )


async def _load_state_for_update(
    session: AsyncSession, platform_id: int
) -> FoundationDBPlatformState | None:
    """Load FoundationDBPlatformState row with a row-level lock."""
    stmt = (
        select(FoundationDBPlatformState)
        .where(FoundationDBPlatformState.platform_id == platform_id)
        .with_for_update()
    )
    res = await session.exec(stmt)
    return res.first()


def _persist_dr_state(
    state: FoundationDBPlatformState, dr_state: dict[str, Any]
) -> None:
    """Persist updated dr_state into state.extra_data and mark modified."""
    extra = deepcopy(state.extra_data or {})
    dr_state["updated_at"] = _now_iso()
    extra["dr_state"] = dr_state
    state.extra_data = extra
    flag_modified(state, "extra_data")


async def _sync_failover_run(
    session: AsyncSession, dr_state: dict[str, Any]
) -> None:
    """Synchronize dr_state fields into the unified BackgroundTaskRun record."""
    await sync_task_run(
        session,
        dr_state.get("run_id"),
        status=dr_state.get("status"),
        steps=dr_state.get("steps"),
        context=dr_state.get("context"),
        error=dr_state.get("error"),
        completed_at=dr_state.get("completed_at"),
    )


async def _wait_dr_agent_ready(
    svc: FoundationDBPlatformService,
    model: FoundationDBPlatform,
    *,
    timeout_seconds: int = REVERSE_AGENT_WAIT_TIMEOUT_SECONDS,
    poll_interval: int = DEFAULT_POLL_INTERVAL_SECONDS,
    on_progress: Any = None,
) -> None:
    """Wait until the <cluster>-dr-agent Deployment has at least one ready replica."""
    kubeconfig = await svc.kubeconfig(model)
    namespace = await svc._resolve_namespace(model)
    deploy_name = f"{model.name}-{FDB_DR_AGENT_DEPLOYMENT_SUFFIX}"
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    last_detail: str | None = None

    def _check() -> tuple[bool, str]:
        k8s_client = svc._build_k8s_client(kubeconfig)
        apps_api = client.AppsV1Api(k8s_client)
        try:
            dep = apps_api.read_namespaced_deployment(
                name=deploy_name, namespace=namespace
            )
        except client.exceptions.ApiException as exc:
            if exc.status == 404:
                return False, f"Deployment {deploy_name} not created yet"
            return False, f"K8s API error: {exc.reason}"
        ready = int((dep.status.ready_replicas if dep.status else 0) or 0)
        if ready >= 1:
            return True, f"DR agent {deploy_name} ready ({ready})"
        return False, f"Waiting for {deploy_name} ({ready} ready)"

    while True:
        ready, detail = await asyncio.to_thread(_check)
        if detail != last_detail:
            last_detail = detail
            if on_progress:
                await on_progress(detail)
        if ready:
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(
                f"Timed out waiting for DR agent '{deploy_name}' ({detail})"
            )
        await asyncio.sleep(poll_interval)


async def _step_check_source_and_prepare_switch(
    svc: FoundationDBPlatformService,
    model: FoundationDBPlatform,
    dr_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """Check if source cluster is healthy and prepare reverse dr-agent pods for fdbdr switch."""
    ctx = dr_state.setdefault("context", {})
    source_id = ctx.get("source_id") or model.replica_source_id
    if not source_id:
        ctx["source_was_up"] = False
        return

    try:
        source_model = await svc.get(source_id)
    except Exception:
        ctx["source_was_up"] = False
        return

    source_state = await svc.platform_state(source_model)
    if not source_state or not source_state.active:
        ctx["source_was_up"] = False
        return

    try:
        source_kc = await svc.kubeconfig(source_model)
        source_ns = await svc._resolve_namespace(source_model)
    except Exception as exc:
        logger.info(
            f"Source FDB cluster '{source_model.name}' unreachable during DR check: {exc}"
        )
        ctx["source_was_up"] = False
        return

    def _check_source_healthy() -> bool:
        k8s_client = svc._build_k8s_client(source_kc)
        custom_api = client.CustomObjectsApi(k8s_client)
        info = _inspect_fdb_cluster_cr(custom_api, source_ns, source_model.name)
        return bool(info and info.get("healthy"))

    try:
        source_healthy = await asyncio.to_thread(_check_source_healthy)
    except Exception as exc:
        logger.info(
            f"Source FDB cluster '{source_model.name}' health check failed: {exc}"
        )
        source_healthy = False

    if not source_healthy:
        ctx["source_was_up"] = False
        if on_progress:
            await on_progress(
                f"Source cluster '{source_model.name}' is offline/unhealthy; will run unplanned failover (fdbdr abort --dstonly)."
            )
        return

    ctx["source_was_up"] = True
    dr_tag = ctx.get("dr_tag") or model.dr_tag or "default"
    dr_agent_count = int(ctx.get("dr_agent_count") or model.dr_agent_count or 2)
    if on_progress:
        await on_progress(
            f"Preparing reverse DR agents on source cluster '{source_model.name}'..."
        )
    await svc.upsert_dr_resources_for_reverse_switch(
        source_model,
        model,
        dr_tag=dr_tag,
        dr_agent_count=dr_agent_count,
    )
    await _wait_dr_agent_ready(
        svc,
        source_model,
        timeout_seconds=REVERSE_AGENT_WAIT_TIMEOUT_SECONDS,
        on_progress=on_progress,
    )


async def _step_wait_sync_and_failover(
    svc: FoundationDBPlatformService,
    model: FoundationDBPlatform,
    dr_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """Wait for low lag & run fdbdr switch (planned) or fdbdr abort --dstonly (unplanned)."""
    ctx = dr_state.setdefault("context", {})
    if not model.is_replica and ctx.get("failover_executed"):
        return

    dr_tag = ctx.get("dr_tag") or model.dr_tag or "default"
    source_was_up = bool(ctx.get("source_was_up"))
    replica_kc = await svc.kubeconfig(model)
    replica_ns = await svc._resolve_namespace(model)

    if source_was_up:
        deadline = asyncio.get_running_loop().time() + DEFAULT_WAIT_TIMEOUT_SECONDS
        last_msg: str | None = None
        while True:
            rep_status = await svc.get_replication_status(model)
            sync_state = rep_status.get("sync_state")
            lag_seconds = rep_status.get("lag_seconds")
            msg = (
                f"Sync: {sync_state}, lag: "
                f"{f'{lag_seconds:.2f}s' if lag_seconds is not None else 'unknown'}"
            )
            if msg != last_msg:
                last_msg = msg
                if on_progress:
                    await on_progress(msg)
            if sync_state == "synchronized" or (
                lag_seconds is not None and lag_seconds <= 5.0
            ):
                break
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError(
                    f"Timed out waiting for DR sync before switching '{model.name}' ({msg})"
                )
            await asyncio.sleep(DEFAULT_POLL_INTERVAL_SECONDS)

        if on_progress:
            await on_progress(f"Executing fdbdr switch for tag '{dr_tag}'...")
        command = [
            "fdbdr",
            "switch",
            "-s",
            "/var/fdb-source/cluster-file",
            "-d",
            "/var/fdb-dest/cluster-file",
            "-t",
            dr_tag,
        ]
    else:
        if on_progress:
            await on_progress(
                f"Executing unplanned failover (fdbdr abort --dstonly) for tag '{dr_tag}'..."
            )
        command = [
            "fdbdr",
            "abort",
            "-d",
            "/var/fdb-dest/cluster-file",
            "-t",
            dr_tag,
            "--dstonly",
        ]

    def _run_fdbdr() -> str:
        k8s_client = svc._build_k8s_client(replica_kc)
        core_v1 = client.CoreV1Api(k8s_client)
        return _exec_in_dr_agent_pod(core_v1, replica_ns, model.name, command)

    output = await asyncio.to_thread(_run_fdbdr)
    logger.info(
        f"Executed {' '.join(command)} for FoundationDB cluster '{model.name}': {output[:500]}"
    )
    ctx["failover_executed"] = True


async def _step_promote_cluster(
    svc: FoundationDBPlatformService,
    model: FoundationDBPlatform,
    dr_state: dict[str, Any],
) -> None:
    """Update replica model to standalone primary, remove DR resources, and deploy."""
    ctx = dr_state.get("context") or {}
    source_id = ctx.get("source_id") or model.replica_source_id

    if model.is_replica:
        if source_id and not model.backup_destination:
            try:
                source_model = await svc.get(source_id)
                if source_model.backup_destination:
                    model.backup_destination = source_model.backup_destination
                    model.s3_storage_id = source_model.s3_storage_id
                    model.backup_snapshot_period_seconds = (
                        source_model.backup_snapshot_period_seconds
                    )
                    model.backup_agent_count = source_model.backup_agent_count
            except Exception as exc:
                logger.debug(
                    f"Could not inherit backup config from FDB source {source_id}: {exc}"
                )

        model.promoted_from_id = source_id
        model.is_replica = False
        model.replica_source_id = None
        model.replica_source_connection_string = None
        await svc.session.commit()

    kubeconfig = await svc.kubeconfig(model)
    namespace = await svc._resolve_namespace(model)
    await svc.delete_dr_resources(kubeconfig, namespace, model.name)
    await svc.deploy(model)


async def _step_wait_cluster_promoted(
    svc: FoundationDBPlatformService,
    model: FoundationDBPlatform,
    on_progress: Any = None,
) -> None:
    """Wait until the promoted FoundationDBCluster CR is healthy and reconciled."""
    kubeconfig = await svc.kubeconfig(model)
    namespace = await svc._resolve_namespace(model)
    deadline = asyncio.get_running_loop().time() + DEFAULT_WAIT_TIMEOUT_SECONDS
    last_detail: str | None = None

    def _check() -> tuple[bool, str]:
        k8s_client = svc._build_k8s_client(kubeconfig)
        custom_api = client.CustomObjectsApi(k8s_client)
        info = _inspect_fdb_cluster_cr(custom_api, namespace, model.name)
        if not info:
            return False, f"FoundationDBCluster {model.name} not found yet"
        healthy = bool(info.get("healthy"))
        desired = int(info.get("desired_process_groups") or 0)
        reconciled = int(info.get("reconciled_process_groups") or 0)
        if healthy and desired > 0 and reconciled >= desired:
            return True, f"Healthy ({reconciled}/{desired} process groups)"
        return False, f"Healthy={healthy}, ProcessGroups: {reconciled}/{desired}"

    while True:
        ready, detail = await asyncio.to_thread(_check)
        if detail != last_detail:
            last_detail = detail
            if on_progress:
                await on_progress(detail)
        if ready:
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(
                f"Timed out waiting for promoted FoundationDB cluster '{model.name}' ({detail})"
            )
        await asyncio.sleep(DEFAULT_POLL_INTERVAL_SECONDS)


async def _step_repoint_dependent_doris(
    svc: FoundationDBPlatformService,
    model: FoundationDBPlatform,
    dr_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """Verify instance keys in the promoted FDB and re-point active dependent disaggregated Doris clusters."""
    ctx = dr_state.setdefault("context", {})
    if not ctx.get("repoint_dependents", True):
        if on_progress:
            await on_progress("Skipped (auto re-point disabled)")
        return

    source_id = ctx.get("source_id") or model.promoted_from_id
    if not source_id:
        if on_progress:
            await on_progress("No source FDB cluster ID recorded; nothing to re-point.")
        return

    stmt = (
        select(DorisDisaggregatedPlatform, DorisDisaggregatedPlatformState)
        .join(
            DorisDisaggregatedPlatformState,
            DorisDisaggregatedPlatformState.platform_id
            == DorisDisaggregatedPlatform.id,
        )
        .where(DorisDisaggregatedPlatform.platform_fdb_id == source_id)
    )
    res = await svc.session.exec(stmt)
    rows = res.all()

    already_repointed = {
        entry.get("id")
        for entry in (ctx.get("repointed_doris") or [])
        if isinstance(entry, dict) and entry.get("id") is not None
    }
    doris_svc = DorisDisaggregatedPlatformService(svc.request, svc.session)
    repointed_list = list(ctx.get("repointed_doris") or [])

    for doris, doris_state in rows:
        if not doris_state or not doris_state.active:
            continue
        if doris_state.status == "decommissioning":
            continue
        if doris.id in already_repointed:
            continue

        if doris.cloud_instance_id:
            if on_progress:
                await on_progress(
                    f"Verifying Doris instance '{doris.cloud_instance_id}' for '{doris.name}' in '{model.name}'..."
                )
            check = await svc.check_doris_instance_exists(model, doris.cloud_instance_id)
            if check.get("locked"):
                raise RuntimeError(
                    f"Promoted FoundationDB cluster '{model.name}' is still locked (1038); "
                    f"cannot re-point Doris '{doris.name}'."
                )
            if check.get("available") and not check.get("exists"):
                raise RuntimeError(
                    f"Doris instance '{doris.cloud_instance_id}' for '{doris.name}' was not found "
                    f"in promoted FoundationDB cluster '{model.name}'."
                )

        if on_progress:
            await on_progress(
                f"Re-pointing Doris '{doris.name}' to promoted FoundationDB '{model.name}'..."
            )
        await doris_svc.switch_fdb(
            doris,
            model.id,
            force=True,
            wait_ready=True,
            on_progress=on_progress,
        )
        repointed_list.append(
            {
                "id": doris.id,
                "name": doris.name,
                "title": doris.title,
                "cloud_instance_id": doris.cloud_instance_id,
            }
        )
        ctx["repointed_doris"] = repointed_list
        already_repointed.add(doris.id)
        await svc.session.commit()

    if not repointed_list and on_progress:
        await on_progress("No active dependent Doris clusters to re-point.")


async def _step_reconfigure_source_as_replica(
    svc: FoundationDBPlatformService,
    model: FoundationDBPlatform,
    dr_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """Reconfigure the old source cluster as a DR replica of the promoted primary if it was online."""
    ctx = dr_state.get("context") or {}
    source_id = ctx.get("source_id") or model.promoted_from_id
    if not ctx.get("source_was_up") or not source_id:
        if on_progress:
            await on_progress(
                "Source cluster unreachable; skipped reverse DR reconfiguration."
            )
        return

    try:
        source_model = await svc.get(source_id)
    except Exception:
        return

    already_reconfigured = (
        source_model.is_replica and source_model.replica_source_id == model.id
    )
    if not already_reconfigured:
        source_model.is_replica = True
        source_model.replica_source_id = model.id
        source_model.dr_tag = ctx.get("dr_tag") or "default"
        source_model.dr_agent_count = int(ctx.get("dr_agent_count") or 2)
        source_model.replica_source_connection_string = None
        source_model.enable_backup = False
        await svc.session.commit()
        if on_progress:
            await on_progress(
                f"Deploying '{source_model.name}' in DR replica mode..."
            )
        await svc.deploy(source_model)

    await _wait_dr_agent_ready(
        svc,
        source_model,
        timeout_seconds=REVERSE_AGENT_WAIT_TIMEOUT_SECONDS,
        on_progress=on_progress,
    )


async def _run_dr_workflow(platform_id: int) -> None:
    """Execute pending/running steps sequentially for a FoundationDB DR workflow."""
    async with AsyncSession(get_engine(), expire_on_commit=False) as session:
        state = await _load_state_for_update(session, platform_id)
        if not state:
            return
        dr_state = deepcopy((state.extra_data or {}).get("dr_state") or {})
        if not dr_state or dr_state.get("status") != "in_progress":
            return

        svc = FoundationDBPlatformService(_make_background_request(), session)
        operation = dr_state.get("operation")
        step_keys = [s.get("key") for s in (dr_state.get("steps") or [])]

        for step_key in step_keys:
            current_step = next(
                (s for s in (dr_state.get("steps") or []) if s.get("key") == step_key),
                None,
            )
            if not current_step or current_step.get("status") == "completed":
                continue

            current_step["status"] = "running"
            current_step["attempts"] = int(current_step.get("attempts") or 0) + 1
            current_step["message"] = "Executing..."
            current_step["updated_at"] = _now_iso()
            _persist_dr_state(state, dr_state)
            await _sync_failover_run(session, dr_state)
            await session.commit()

            model = await svc.get(platform_id)
            logger.info(
                f"Executing FoundationDB DR {operation} step '{step_key}' "
                f"(attempt {current_step['attempts']}) for platform {platform_id}"
            )

            async def _update_progress(msg: str, _key: str = step_key) -> None:
                async with AsyncSession(
                    get_engine(), expire_on_commit=False
                ) as prog_session:
                    prog_state = await _load_state_for_update(prog_session, platform_id)
                    if not prog_state:
                        return
                    prog_dr = deepcopy(
                        (prog_state.extra_data or {}).get("dr_state") or {}
                    )
                    for s in prog_dr.get("steps") or []:
                        if s.get("key") == _key:
                            s["message"] = msg
                            s["updated_at"] = _now_iso()
                            break
                    _persist_dr_state(prog_state, prog_dr)
                    await _sync_failover_run(prog_session, prog_dr)
                    await prog_session.commit()

            try:
                if operation == "promote":
                    if step_key == "check_source_and_prepare_switch":
                        await _step_check_source_and_prepare_switch(
                            svc, model, dr_state, on_progress=_update_progress
                        )
                    elif step_key == "wait_sync_and_failover":
                        await _step_wait_sync_and_failover(
                            svc, model, dr_state, on_progress=_update_progress
                        )
                    elif step_key == "promote_cluster":
                        await _step_promote_cluster(svc, model, dr_state)
                    elif step_key == "wait_cluster_promoted":
                        await _step_wait_cluster_promoted(
                            svc, model, on_progress=_update_progress
                        )
                    elif step_key == "repoint_dependent_doris":
                        await _step_repoint_dependent_doris(
                            svc, model, dr_state, on_progress=_update_progress
                        )
                    elif step_key == "reconfigure_source_as_replica":
                        await _step_reconfigure_source_as_replica(
                            svc, model, dr_state, on_progress=_update_progress
                        )
                    else:
                        raise ValueError(f"Unknown FoundationDB promote step: {step_key}")
                else:
                    raise ValueError(f"Unknown FoundationDB DR operation: {operation}")

                state = await _load_state_for_update(session, platform_id)
                if not state:
                    return
                latest_ctx = deepcopy(dr_state.get("context") or {})
                dr_state = deepcopy((state.extra_data or {}).get("dr_state") or {})
                dr_state["context"] = latest_ctx
                for s in dr_state.get("steps") or []:
                    if s.get("key") == step_key:
                        s["status"] = "completed"
                        s["message"] = "Completed"
                        s["updated_at"] = _now_iso()
                        break
                _persist_dr_state(state, dr_state)
                await _sync_failover_run(session, dr_state)
                await session.commit()

            except Exception as exc:
                logger.exception(
                    f"FoundationDB DR {operation} step '{step_key}' failed for platform {platform_id}: {exc}"
                )
                state = await _load_state_for_update(session, platform_id)
                if state:
                    latest_ctx = deepcopy(dr_state.get("context") or {})
                    dr_state = deepcopy((state.extra_data or {}).get("dr_state") or {})
                    dr_state["context"] = latest_ctx
                    for s in dr_state.get("steps") or []:
                        if s.get("key") == step_key:
                            s["status"] = "failed"
                            s["message"] = str(exc)
                            s["updated_at"] = _now_iso()
                            break
                    dr_state["status"] = "error"
                    dr_state["error"] = str(exc)
                    _persist_dr_state(state, dr_state)
                    await _sync_failover_run(session, dr_state)
                    await session.commit()
                return

        # All steps completed
        state = await _load_state_for_update(session, platform_id)
        if state:
            latest_ctx = deepcopy(dr_state.get("context") or {})
            dr_state = deepcopy((state.extra_data or {}).get("dr_state") or {})
            dr_state["context"] = latest_ctx
            dr_state["status"] = "completed"
            dr_state["completed_at"] = _now_iso()
            dr_state["error"] = None
            _persist_dr_state(state, dr_state)
            await _sync_failover_run(session, dr_state)
            await session.commit()


async def _execute_foundationdb_dr_async(platform_id: int) -> None:
    """Acquire distributed lock and run FoundationDB DR workflow with heartbeat renewal."""
    lock_key = f"{DR_LOCK_PREFIX}:{platform_id}"
    acquired = await acquire_task_lock(lock_key)
    if not acquired:
        logger.info(
            f"FoundationDB DR task lock '{lock_key}' already held; skipping duplicate execution."
        )
        return
    try:
        await run_with_lock_heartbeat(
            lock_key, lambda: _run_dr_workflow(platform_id)
        )
    finally:
        await release_task_lock(lock_key)


@app.task(acks_late=True, reject_on_worker_lost=True)
def execute_foundationdb_dr_task(platform_id: int) -> None:
    """Celery task executing multi-step FoundationDB DR promote/switchover workflows."""
    run_async(_execute_foundationdb_dr_async(platform_id))


async def _recover_stuck_foundationdb_dr_tasks(stale_seconds: int = 60) -> None:
    """Recover interrupted or unfinalized FoundationDB DR workflows."""
    now = datetime.now(timezone.utc)
    to_dispatch: list[int] = []

    async with AsyncSession(get_engine(), expire_on_commit=False) as session:
        stmt = select(FoundationDBPlatformState)
        states = (await session.exec(stmt)).all()
        for state in states:
            dr_state = deepcopy((state.extra_data or {}).get("dr_state") or {})
            if dr_state.get("status") != "in_progress":
                continue

            steps = dr_state.get("steps") or []
            if steps and all(s.get("status") == "completed" for s in steps):
                dr_state["status"] = "completed"
                dr_state["completed_at"] = _now_iso()
                dr_state["error"] = None
                _persist_dr_state(state, dr_state)
                await _sync_failover_run(session, dr_state)
                continue

            lock_key = f"{DR_LOCK_PREFIX}:{state.platform_id}"
            if await is_task_locked(lock_key):
                continue

            if stale_seconds > 0:
                updated_raw = dr_state.get("updated_at")
                if updated_raw:
                    try:
                        updated_dt = datetime.fromisoformat(
                            str(updated_raw).replace("Z", "+00:00")
                        )
                        if (now - updated_dt).total_seconds() < stale_seconds:
                            continue
                    except ValueError:
                        pass

            dr_state["updated_at"] = _now_iso()
            _persist_dr_state(state, dr_state)
            await _sync_failover_run(session, dr_state)
            to_dispatch.append(state.platform_id)

        await session.commit()

    for pid in to_dispatch:
        execute_foundationdb_dr_task.delay(pid)


@app.task(acks_late=True, reject_on_worker_lost=True)
def recover_stuck_foundationdb_dr_tasks(stale_seconds: int = 60) -> None:
    """Celery Beat / startup watchdog task to recover stuck FoundationDB DR workflows."""
    run_async(_recover_stuck_foundationdb_dr_tasks(stale_seconds=stale_seconds))
