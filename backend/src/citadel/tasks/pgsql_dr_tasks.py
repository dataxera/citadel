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
from citadel.platform_service.pgsql.model import (
    PgSqlPlatform,
    PgSqlPlatformState,
)
from citadel.platform_service.pgsql.service import (
    PgSqlPlatformService,
    _exec_pg_sql,
    _inspect_cnpg_cluster,
    build_promote_dr_state,
)
from citadel.tasks.base import run_async
from citadel.tasks.tracker import sync_task_run
from citadel.tasks.resiliency import (
    acquire_task_lock,
    is_task_locked,
    release_task_lock,
    run_with_lock_heartbeat,
)

logger = logging.getLogger(__name__)

DR_LOCK_PREFIX = "pgsql_dr"
DEFAULT_WAIT_TIMEOUT_SECONDS = 900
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
    replication_mode: str = "streaming",
    replica_source_port: int = 5432,
    run_id: int | None = None,
) -> dict[str, Any]:
    """Build initial dr_state payload for a multi-step DR failover/promotion workflow."""
    return build_promote_dr_state(
        source_id=source_id,
        replication_mode=replication_mode,
        replica_source_port=replica_source_port,
        run_id=run_id,
    )


async def _load_state_for_update(
    session: AsyncSession, platform_id: int
) -> PgSqlPlatformState | None:
    """Load PgSqlPlatformState row with a row-level lock."""
    stmt = (
        select(PgSqlPlatformState)
        .where(PgSqlPlatformState.platform_id == platform_id)
        .with_for_update()
    )
    res = await session.exec(stmt)
    return res.first()


def _persist_dr_state(state: PgSqlPlatformState, dr_state: dict[str, Any]) -> None:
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


async def _step_fence_source_readonly(
    svc: PgSqlPlatformService, model: PgSqlPlatform, dr_state: dict[str, Any]
) -> None:
    """Check if source cluster is up and fence it to read-only if reachable."""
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
    if not source_state or not source_state.active or source_model.is_stopped:
        ctx["source_was_up"] = False
        return

    try:
        source_kubeconfig = await svc.kubeconfig(source_model)
        source_ns = await svc._resolve_namespace(source_model)
    except Exception as exc:
        logger.info(f"Source cluster {source_model.name} unreachable during fence: {exc}")
        ctx["source_was_up"] = False
        return

    def _check_up() -> str | None:
        k8s_client = svc._build_k8s_client(source_kubeconfig)
        custom_api = client.CustomObjectsApi(k8s_client)
        core_v1 = client.CoreV1Api(k8s_client)

        info = _inspect_cnpg_cluster(custom_api, source_ns, source_model.name)
        src_pod = info.get("current_primary")
        ready = int(info.get("ready_instances") or 0)
        if not src_pod or ready < 1:
            return None

        ping = _exec_pg_sql(core_v1, source_ns, src_pod, "SELECT 1;")
        if not ping:
            return None
        return src_pod

    try:
        src_pod = await asyncio.to_thread(_check_up)
    except Exception as exc:
        logger.info(f"Source cluster {source_model.name} unreachable during fence: {exc}")
        src_pod = None

    if not src_pod:
        ctx["source_was_up"] = False
        return

    extra = deepcopy(source_state.extra_data or {})
    extra["fenced_readonly"] = True
    source_state.extra_data = extra
    flag_modified(source_state, "extra_data")
    await svc.session.commit()
    await svc.deploy(source_model)

    def _check_readonly_and_terminate() -> str:
        k8s_client = svc._build_k8s_client(source_kubeconfig)
        core_v1 = client.CoreV1Api(k8s_client)
        ro_val = _exec_pg_sql(
            core_v1, source_ns, src_pod, "SHOW default_transaction_read_only;"
        )
        if ro_val.strip().lower() == "on":
            _exec_pg_sql(
                core_v1,
                source_ns,
                src_pod,
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid <> pg_backend_pid() AND backend_type = 'client backend';",
            )
        return ro_val

    deadline = asyncio.get_running_loop().time() + 60
    last_val = ""
    while True:
        last_val = await asyncio.to_thread(_check_readonly_and_terminate)
        if last_val.strip().lower() == "on":
            break
        if asyncio.get_running_loop().time() >= deadline:
            raise RuntimeError(
                f"Failed to fence source cluster '{source_model.name}' to read-only (got '{last_val}')"
            )
        await asyncio.sleep(2)

    ctx["source_was_up"] = True


async def _wait_cnpg_cluster_stopped(
    svc: PgSqlPlatformService,
    model: PgSqlPlatform,
    *,
    timeout_seconds: int = DEFAULT_WAIT_TIMEOUT_SECONDS,
    poll_interval: int = DEFAULT_POLL_INTERVAL_SECONDS,
    on_progress: Any = None,
) -> None:
    """Wait until a hibernated CNPG Cluster has 0 ready instances."""
    kubeconfig = await svc.kubeconfig(model)
    namespace = await svc._resolve_namespace(model)
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    last_detail: str | None = None

    def _check() -> tuple[bool, str]:
        k8s_client = svc._build_k8s_client(kubeconfig)
        custom_api = client.CustomObjectsApi(k8s_client)
        info = _inspect_cnpg_cluster(custom_api, namespace, model.name)
        if not info:
            return True, "Cluster not present"
        phase = info.get("phase") or "unknown"
        ready = int(info.get("ready_instances") or 0)
        if ready == 0 or phase == "Cluster in hibernation":
            return True, f"Stopped ({phase}, ready={ready})"
        return False, f"Stopping source cluster ({phase}, ready={ready})"

    while True:
        stopped, detail = await asyncio.to_thread(_check)
        if detail != last_detail:
            last_detail = detail
            if on_progress:
                await on_progress(detail)
        if stopped:
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(
                f"Timed out waiting for source cluster '{model.name}' to stop ({detail})"
            )
        await asyncio.sleep(poll_interval)


async def _step_wait_zero_lag_and_stop_source(
    svc: PgSqlPlatformService,
    model: PgSqlPlatform,
    dr_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """If source is up, wait for 0 replication lag and stop (hibernate) source cluster."""
    ctx = dr_state.setdefault("context", {})
    source_id = ctx.get("source_id") or model.replica_source_id
    if not source_id:
        return

    try:
        source_model = await svc.get(source_id)
    except Exception:
        return

    source_was_up = bool(ctx.get("source_was_up"))
    if not source_was_up:
        if not source_model.is_stopped:
            try:
                await svc.stop_cluster(source_model)
            except Exception as exc:
                logger.info(
                    f"Source cluster {source_model.name} is down; marking is_stopped=True in DB ({exc})"
                )
                source_model.is_stopped = True
                await svc.session.flush()
        return

    if not source_model.is_stopped:
        deadline = asyncio.get_running_loop().time() + DEFAULT_WAIT_TIMEOUT_SECONDS
        last_msg: str | None = None
        while True:
            rep_status = await svc.get_replication_status(model)
            sync_state = rep_status.get("sync_state")
            lag_bytes = rep_status.get("lag_bytes")
            msg = f"Sync: {sync_state}, lag: {lag_bytes if lag_bytes is not None else 'unknown'} B"
            if msg != last_msg:
                last_msg = msg
                if on_progress:
                    await on_progress(msg)
            if sync_state == "synchronized" and lag_bytes == 0:
                break
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError(
                    f"Timed out waiting for 0 replication lag before stopping '{source_model.name}' ({msg})"
                )
            await asyncio.sleep(DEFAULT_POLL_INTERVAL_SECONDS)

        if on_progress:
            await on_progress(f"Stopping source cluster '{source_model.name}'...")

    await svc.stop_cluster(source_model)
    await svc.session.commit()
    await _wait_cnpg_cluster_stopped(svc, source_model, on_progress=on_progress)


async def _step_promote_cluster(
    svc: PgSqlPlatformService, model: PgSqlPlatform, dr_state: dict[str, Any]
) -> None:
    """Switch model from DR replica to standalone primary and deploy via ArgoCD."""
    ctx = dr_state.get("context") or {}
    source_id = ctx.get("source_id") or model.replica_source_id

    if model.is_replica:
        if source_id and model.replication_mode in ("streaming", "hybrid") and not model.replica_source_host:
            try:
                source_model = await svc.get(source_id)
                source_project = await svc.project(source_model)
                target_project = await svc.project(model)
                if (
                    source_project
                    and target_project
                    and source_project.k8s_cluster_id != target_project.k8s_cluster_id
                ):
                    source_ns = await svc._resolve_namespace(source_model)
                    model_ns = await svc._resolve_namespace(model)
                    if (source_model.name, source_ns) != (model.name, model_ns):
                        target_kc = await svc.kubeconfig(model)
                        await svc._delete_cilium_repl_service(
                            target_kc, source_ns, f"{source_model.name}-repl"
                        )
            except Exception as exc:
                logger.debug(f"Could not clean up old shadow Cilium service on promote: {exc}")

        if source_id and not model.backup_destination:
            try:
                source_model = await svc.get(source_id)
                if source_model.backup_destination:
                    model.backup_destination = source_model.backup_destination
                    model.s3_storage_id = source_model.s3_storage_id
                    model.backup_retention_policy = source_model.backup_retention_policy
                    model.backup_encryption = source_model.backup_encryption
            except Exception as exc:
                logger.debug(f"Could not inherit backup config from source {source_id}: {exc}")

        model.promoted_from_id = source_id
        model.is_replica = False
        model.replica_source_id = None
        model.replica_source_host = None
        await svc.session.commit()
    await svc.deploy(model)


async def _wait_cnpg_cluster_healthy(
    svc: PgSqlPlatformService,
    model: PgSqlPlatform,
    *,
    require_not_replica: bool = False,
    require_is_replica: bool = False,
    timeout_seconds: int = DEFAULT_WAIT_TIMEOUT_SECONDS,
    poll_interval: int = DEFAULT_POLL_INTERVAL_SECONDS,
    on_progress: Any = None,
) -> None:
    """Poll Kubernetes CNPG Cluster CR until healthy (and optionally non-replica/replica)."""
    kubeconfig = await svc.kubeconfig(model)
    namespace = await svc._resolve_namespace(model)
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    last_detail: str | None = None

    def _check() -> tuple[bool, str]:
        k8s_client = svc._build_k8s_client(kubeconfig)
        custom_api = client.CustomObjectsApi(k8s_client)
        try:
            cluster = custom_api.get_namespaced_custom_object(
                group="postgresql.cnpg.io",
                version="v1",
                namespace=namespace,
                plural="clusters",
                name=model.name,
            )
        except client.exceptions.ApiException as exc:
            if exc.status == 404:
                return False, f"Cluster {model.name} not created yet"
            return False, f"K8s API error: {exc.reason}"

        spec = cluster.get("spec") or {}
        if require_not_replica and (spec.get("replica") or {}).get("enabled"):
            return False, "Cluster spec.replica.enabled is still true (waiting for ArgoCD sync)"
        if require_is_replica and not (spec.get("replica") or {}).get("enabled"):
            return False, "Cluster spec.replica.enabled is not true yet (waiting for ArgoCD sync)"

        status = cluster.get("status") or {}
        phase = status.get("phase", "unknown")
        ready = int(status.get("readyInstances") or 0)
        if phase == "Cluster in healthy state" and ready >= model.instances:
            return True, f"Healthy ({ready}/{model.instances})"
        return False, f"Phase: {phase}, Ready: {ready}/{model.instances}"

    while True:
        ready, detail = await asyncio.to_thread(_check)
        if detail != last_detail:
            last_detail = detail
            logger.info(f"Waiting for CNPG cluster '{model.name}': {detail}")
            if on_progress:
                await on_progress(detail)
        if ready:
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(
                f"Timed out waiting for cluster '{model.name}' to become healthy ({detail})"
            )
        await asyncio.sleep(poll_interval)


async def _step_wait_cluster_promoted(
    svc: PgSqlPlatformService, model: PgSqlPlatform, on_progress: Any = None
) -> None:
    """Wait until CNPG Cluster CR has promoted and is healthy."""
    await _wait_cnpg_cluster_healthy(
        svc, model, require_not_replica=True, on_progress=on_progress
    )


async def _step_verify_rw_pooler(
    svc: PgSqlPlatformService, model: PgSqlPlatform
) -> None:
    """Wait until the read-write PgBouncer pooler deployment has ready replicas."""
    kubeconfig = await svc.kubeconfig(model)
    namespace = await svc._resolve_namespace(model)
    pooler_name = f"{model.name}-pooler-rw"
    deadline = asyncio.get_running_loop().time() + DEFAULT_WAIT_TIMEOUT_SECONDS

    def _check() -> tuple[bool, str]:
        k8s_client = svc._build_k8s_client(kubeconfig)
        apps_api = client.AppsV1Api(k8s_client)
        try:
            dep = apps_api.read_namespaced_deployment(name=pooler_name, namespace=namespace)
            ready = int((dep.status.ready_replicas if dep.status else 0) or 0)
            if ready >= 1:
                return True, f"Pooler {pooler_name} ready ({ready})"
            return False, f"Pooler {pooler_name} has {ready} ready replicas"
        except client.exceptions.ApiException as exc:
            if exc.status == 404:
                return False, f"Deployment {pooler_name} not created yet"
            return False, f"K8s API error: {exc.reason}"

    while True:
        ready, detail = await asyncio.to_thread(_check)
        if ready:
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(
                f"Timed out waiting for pooler '{pooler_name}' ({detail})"
            )
        await asyncio.sleep(DEFAULT_POLL_INTERVAL_SECONDS)


async def _step_reconfigure_source_as_replica(
    svc: PgSqlPlatformService,
    model: PgSqlPlatform,
    dr_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """Reconfigure the old source cluster as a DR replica of the promoted primary and start it."""
    ctx = dr_state.get("context") or {}
    source_id = ctx.get("source_id") or model.promoted_from_id
    if not source_id:
        return

    try:
        source_model = await svc.get(source_id)
    except Exception:
        return

    already_reconfigured = (
        source_model.is_replica
        and source_model.replica_source_id == model.id
        and not source_model.is_stopped
    )
    if already_reconfigured:
        source_kubeconfig = await svc.kubeconfig(source_model)
        source_ns = await svc._resolve_namespace(source_model)

        def _is_k8s_replica_configured() -> bool:
            k8s_client = svc._build_k8s_client(source_kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            try:
                cluster = custom_api.get_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=source_ns,
                    plural="clusters",
                    name=source_model.name,
                )
                return bool(((cluster.get("spec") or {}).get("replica") or {}).get("enabled"))
            except client.exceptions.ApiException:
                return False

        already_reconfigured = await asyncio.to_thread(_is_k8s_replica_configured)

    if not already_reconfigured:
        source_kubeconfig = await svc.kubeconfig(source_model)
        source_ns = await svc._resolve_namespace(source_model)

        try:
            target_ns = await svc._resolve_namespace(model)
            if (source_model.name, source_ns) != (model.name, target_ns):
                await svc._delete_cilium_repl_service(
                    source_kubeconfig, source_ns, f"{source_model.name}-repl"
                )
        except Exception as exc:
            logger.debug(f"Could not clean up old primary Cilium service on demote: {exc}")

        source_model.is_replica = True
        source_model.replica_source_id = model.id
        source_model.replication_mode = ctx.get("replication_mode") or "streaming"
        source_model.replica_source_port = int(ctx.get("replica_source_port") or 5432)
        source_model.replica_source_host = None
        source_model.enable_backup = False
        source_model.is_stopped = False
        source_state = await svc.platform_state(source_model)
        if source_state and isinstance(source_state.extra_data, dict) and source_state.extra_data.get("fenced_readonly"):
            extra = deepcopy(source_state.extra_data)
            extra.pop("fenced_readonly", None)
            source_state.extra_data = extra
            flag_modified(source_state, "extra_data")
        await svc.session.commit()

        if on_progress:
            await on_progress(
                f"Updating ArgoCD Application for '{source_model.name}' to replica mode..."
            )
        # Deploy ArgoCD Application FIRST so selfHeal recreates the Cluster in replica mode
        await svc.deploy(source_model)

        if on_progress:
            await on_progress(
                f"Cleaning up old primary CR/PVCs on '{source_model.name}'..."
            )

        def _cleanup_old_cluster_and_pvcs() -> None:
            k8s_client = svc._build_k8s_client(source_kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            core_v1 = client.CoreV1Api(k8s_client)
            try:
                custom_api.delete_namespaced_custom_object(
                    group="postgresql.cnpg.io",
                    version="v1",
                    namespace=source_ns,
                    plural="clusters",
                    name=source_model.name,
                )
            except client.exceptions.ApiException as exc:
                if exc.status != 404:
                    raise

            pvcs = core_v1.list_namespaced_persistent_volume_claim(
                namespace=source_ns,
                label_selector=f"cnpg.io/cluster={source_model.name}",
            )
            for pvc in pvcs.items:
                if pvc.metadata and pvc.metadata.name:
                    try:
                        core_v1.delete_namespaced_persistent_volume_claim(
                            name=pvc.metadata.name, namespace=source_ns
                        )
                    except client.exceptions.ApiException as exc:
                        if exc.status != 404:
                            raise

        await asyncio.to_thread(_cleanup_old_cluster_and_pvcs)

    await _wait_cnpg_cluster_healthy(
        svc, source_model, require_is_replica=True, on_progress=on_progress
    )


async def _run_dr_workflow(platform_id: int) -> None:
    """Execute pending/running steps sequentially for a PostgreSQL DR workflow."""
    async with AsyncSession(get_engine(), expire_on_commit=False) as session:
        state = await _load_state_for_update(session, platform_id)
        if not state:
            return
        dr_state = deepcopy((state.extra_data or {}).get("dr_state") or {})
        if not dr_state or dr_state.get("status") != "in_progress":
            return

        svc = PgSqlPlatformService(_make_background_request(), session)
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
                f"Executing PgSQL DR {operation} step '{step_key}' (attempt {current_step['attempts']}) for platform {platform_id}"
            )

            async def _update_progress(msg: str, _key: str = step_key) -> None:
                async with AsyncSession(get_engine(), expire_on_commit=False) as prog_session:
                    prog_state = await _load_state_for_update(prog_session, platform_id)
                    if not prog_state:
                        return
                    prog_dr = deepcopy((prog_state.extra_data or {}).get("dr_state") or {})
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
                    if step_key == "fence_source_readonly":
                        await _step_fence_source_readonly(svc, model, dr_state)
                    elif step_key == "wait_zero_lag_and_stop_source":
                        await _step_wait_zero_lag_and_stop_source(
                            svc, model, dr_state, on_progress=_update_progress
                        )
                    elif step_key == "promote_cluster":
                        await _step_promote_cluster(svc, model, dr_state)
                    elif step_key == "wait_cluster_promoted":
                        await _step_wait_cluster_promoted(
                            svc, model, on_progress=_update_progress
                        )
                    elif step_key == "verify_rw_pooler":
                        await _step_verify_rw_pooler(svc, model)
                    elif step_key == "reconfigure_source_as_replica":
                        await _step_reconfigure_source_as_replica(
                            svc, model, dr_state, on_progress=_update_progress
                        )
                    else:
                        raise ValueError(f"Unknown promote step: {step_key}")
                else:
                    raise ValueError(f"Unknown DR operation: {operation}")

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
                    f"PgSQL DR {operation} step '{step_key}' failed for platform {platform_id}: {exc}"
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


async def _execute_pgsql_dr_async(platform_id: int) -> None:
    """Acquire distributed lock and run DR workflow with heartbeat renewal."""
    lock_key = f"{DR_LOCK_PREFIX}:{platform_id}"
    acquired = await acquire_task_lock(lock_key)
    if not acquired:
        logger.info(
            f"DR task lock '{lock_key}' already held; skipping duplicate execution."
        )
        return
    try:
        await run_with_lock_heartbeat(
            lock_key, lambda: _run_dr_workflow(platform_id)
        )
    finally:
        await release_task_lock(lock_key)


@app.task(acks_late=True, reject_on_worker_lost=True)
def execute_pgsql_dr_task(platform_id: int) -> None:
    """Celery task executing multi-step PostgreSQL DR promote/failback workflows."""
    run_async(_execute_pgsql_dr_async(platform_id))


async def _recover_stuck_pgsql_dr_tasks(stale_seconds: int = 60) -> None:
    """Recover interrupted or unfinalized PostgreSQL DR workflows."""
    now = datetime.now(timezone.utc)
    to_dispatch: list[int] = []

    async with AsyncSession(get_engine(), expire_on_commit=False) as session:
        stmt = select(PgSqlPlatformState)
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
        execute_pgsql_dr_task.delay(pid)


@app.task(acks_late=True, reject_on_worker_lost=True)
def recover_stuck_pgsql_dr_tasks(stale_seconds: int = 60) -> None:
    """Celery Beat / startup watchdog task to recover stuck PostgreSQL DR workflows."""
    run_async(_recover_stuck_pgsql_dr_tasks(stale_seconds=stale_seconds))
