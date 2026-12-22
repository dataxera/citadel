# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Crash-resilient Celery tasks for coupled Apache Doris native SQL restore workflows."""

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
from citadel.platform_service.doris.backup_helpers import (
    build_drop_repository_sql,
    build_restore_snapshot_sql,
    exec_doris_sql_in_fe_pod,
    parse_tsv_rows,
    validate_identifier,
)
from citadel.platform_service.doris.model import DorisPlatform, DorisPlatformState
from citadel.platform_service.doris.service import (
    DorisPlatformService,
    _decrypt_or_raw,
)
from citadel.tasks.base import run_async
from citadel.tasks.resiliency import (
    acquire_task_lock,
    is_task_locked,
    release_task_lock,
    run_with_lock_heartbeat,
)
from citadel.tasks.tracker import BackgroundTaskRun, sync_task_run

logger = logging.getLogger(__name__)

RESTORE_LOCK_PREFIX = "doris_restore"
DEFAULT_WAIT_TIMEOUT_SECONDS = 900
DEFAULT_RESTORE_POLL_TIMEOUT_SECONDS = 3600
DEFAULT_POLL_INTERVAL_SECONDS = 5


def _now_iso() -> str:
    """Return current timezone-aware ISO 8601 timestamp."""
    return ts_now().isoformat()


def _make_background_request() -> Request:
    """Create a minimal Starlette Request for service instantiation in Celery."""
    return Request({"type": "http", "headers": []})


def _lock_key(platform_id: int) -> str:
    """Return the Redis distributed lock key for a coupled Doris restore workflow."""
    return f"{RESTORE_LOCK_PREFIX}:{platform_id}"


async def _load_state_for_update(
    session: AsyncSession, platform_id: int
) -> DorisPlatformState | None:
    """Load DorisPlatformState row with a row-level lock."""
    stmt = (
        select(DorisPlatformState)
        .where(DorisPlatformState.platform_id == platform_id)
        .with_for_update()
    )
    res = await session.exec(stmt)
    return res.first()


def _persist_restore_state(
    state: DorisPlatformState, restore_state: dict[str, Any]
) -> None:
    """Persist restore_state dictionary onto DorisPlatformState.extra_data."""
    extra = dict(state.extra_data or {})
    restore_state["updated_at"] = _now_iso()
    extra["restore_state"] = deepcopy(restore_state)
    state.extra_data = extra
    flag_modified(state, "extra_data")


def _get_step(restore_state: dict[str, Any], step_key: str) -> dict[str, Any] | None:
    """Return the mutable step dict matching step_key inside restore_state."""
    for step in restore_state.get("steps") or []:
        if step.get("key") == step_key:
            return step
    return None


def _all_steps_terminal(restore_state: dict[str, Any]) -> bool:
    """Return True when every workflow step is completed or failed."""
    steps = restore_state.get("steps") or []
    return bool(steps) and all(
        s.get("status") in ("completed", "failed") for s in steps
    )


async def _step_deploy_and_wait_target(
    svc: DorisPlatformService,
    target: DorisPlatform,
    restore_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """Deploy a newly provisioned Doris cluster and wait until FE and all BEs are alive."""
    if on_progress:
        await on_progress(f"Deploying target Doris cluster '{target.name}'...")
    await svc.deploy(target)

    kubeconfig = await svc.kubeconfig(target)
    namespace = await svc._resolve_namespace(target)
    admin_pass = _decrypt_or_raw(target.admin_password)
    deadline = asyncio.get_running_loop().time() + DEFAULT_WAIT_TIMEOUT_SECONDS
    last_detail = ""

    def _check_ready() -> tuple[bool, str]:
        k8s_client = svc._build_k8s_client(kubeconfig)
        core_v1 = client.CoreV1Api(k8s_client)
        pods = core_v1.list_namespaced_pod(namespace=namespace)
        fe_ready = sum(
            1
            for p in pods.items
            if p.metadata.name.startswith(f"{target.name}-fe-")
            and p.status.phase == "Running"
            and all(c.ready for c in (p.status.container_statuses or []))
        )
        be_ready = sum(
            1
            for p in pods.items
            if p.metadata.name.startswith(f"{target.name}-be-")
            and p.status.phase == "Running"
            and all(c.ready for c in (p.status.container_statuses or []))
        )
        if fe_ready < target.fe_replicas or be_ready < target.be_replicas:
            return (
                False,
                f"Waiting for pods (FE {fe_ready}/{target.fe_replicas}, BE {be_ready}/{target.be_replicas})",
            )
        try:
            exec_doris_sql_in_fe_pod(
                core_v1, namespace, target.name, admin_pass, "SELECT 1;", timeout=30
            )
            be_rows = parse_tsv_rows(
                exec_doris_sql_in_fe_pod(
                    core_v1,
                    namespace,
                    target.name,
                    admin_pass,
                    "SHOW BACKENDS;",
                    timeout=30,
                )
            )
            alive_count = sum(
                1 for r in be_rows if (r.get("Alive") or "").lower() == "true"
            )
            if alive_count < target.be_replicas:
                return (
                    False,
                    f"Waiting for alive Doris backends ({alive_count}/{target.be_replicas})",
                )
            return True, f"Target ready (FE {fe_ready}/{target.fe_replicas}, BE alive {alive_count})"
        except Exception as exc:
            return False, f"Waiting for Doris SQL readiness ({exc})"

    while True:
        ready, detail = await asyncio.to_thread(_check_ready)
        if detail != last_detail:
            last_detail = detail
            if on_progress:
                await on_progress(detail)
        if ready:
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(
                f"Timed out waiting for target Doris cluster '{target.name}' ({detail})"
            )
        await asyncio.sleep(DEFAULT_POLL_INTERVAL_SECONDS)


async def _step_configure_repository(
    svc: DorisPlatformService,
    target: DorisPlatform,
    restore_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """Create or verify the S3 repository (read-only for cross-cluster or new-cluster restores)."""
    ctx = restore_state.get("context") or {}
    target_mode = ctx.get("target_mode") or "same_cluster"
    read_only = target_mode != "same_cluster"
    repo_name = str(ctx.get("repo_name") or "")
    s3_storage_id = int(ctx["s3_storage_id"])
    destination = str(ctx["backup_destination"])
    if on_progress:
        mode_label = "read-only" if read_only else "writable"
        await on_progress(f"Configuring {mode_label} repository '{repo_name}'...")
    await svc.ensure_backup_repository(
        target,
        s3_storage_id=s3_storage_id,
        backup_destination=destination,
        repo_name=repo_name,
        read_only=read_only,
        force_recreate=read_only,
    )


async def _step_restore_databases(
    svc: DorisPlatformService,
    target: DorisPlatform,
    restore_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """Idempotently restore every selected database snapshot from S3 and poll until FINISHED."""
    ctx = restore_state.setdefault("context", {})
    repo_name = str(ctx.get("repo_name") or "")
    replication_num = int(ctx.get("replication_num") or min(3, target.be_replicas))
    completed_dbs = set(ctx.get("completed_databases") or [])
    kubeconfig = await svc.kubeconfig(target)
    namespace = await svc._resolve_namespace(target)
    admin_pass = _decrypt_or_raw(target.admin_password)

    for entry in ctx.get("databases") or []:
        db_name = validate_identifier(str(entry["database"]), "database name")
        snap_name = str(entry["snapshot_name"])
        backup_ts = str(entry["backup_timestamp"])
        if db_name in completed_dbs:
            continue

        if on_progress:
            await on_progress(f"Restoring database '{db_name}' from snapshot '{snap_name}'...")

        def _start_or_attach() -> str:
            k8s_client = svc._build_k8s_client(kubeconfig)
            core_v1 = client.CoreV1Api(k8s_client)
            exec_doris_sql_in_fe_pod(
                core_v1,
                namespace,
                target.name,
                admin_pass,
                f"CREATE DATABASE IF NOT EXISTS `{db_name}`;",
            )
            existing_jobs = parse_tsv_rows(
                exec_doris_sql_in_fe_pod(
                    core_v1,
                    namespace,
                    target.name,
                    admin_pass,
                    f"SHOW RESTORE FROM `{db_name}`;",
                )
            )
            for row in existing_jobs:
                label = row.get("Label") or row.get("SnapshotName") or ""
                state = (row.get("State") or "").upper()
                if label == snap_name and state == "FINISHED":
                    return "already_finished"
                if label == snap_name and state not in ("CANCELLED", ""):
                    return "already_running"

            restore_sql = build_restore_snapshot_sql(
                db_name,
                snap_name,
                repo_name,
                backup_ts,
                replication_num=replication_num,
            )
            exec_doris_sql_in_fe_pod(
                core_v1, namespace, target.name, admin_pass, restore_sql
            )
            return "started"

        action = await asyncio.to_thread(_start_or_attach)
        if action != "already_finished":
            deadline = (
                asyncio.get_running_loop().time() + DEFAULT_RESTORE_POLL_TIMEOUT_SECONDS
            )
            last_state = ""

            def _poll_restore() -> tuple[bool, str, str]:
                k8s_client = svc._build_k8s_client(kubeconfig)
                core_v1 = client.CoreV1Api(k8s_client)
                rows = parse_tsv_rows(
                    exec_doris_sql_in_fe_pod(
                        core_v1,
                        namespace,
                        target.name,
                        admin_pass,
                        f"SHOW RESTORE FROM `{db_name}`;",
                    )
                )
                job = next(
                    (
                        r
                        for r in rows
                        if (r.get("Label") or r.get("SnapshotName") or "") == snap_name
                    ),
                    None,
                )
                if not job:
                    return False, "PENDING", ""
                st = (job.get("State") or "").upper()
                msg = job.get("Status") or job.get("TaskErrMsg") or ""
                return st in ("FINISHED", "CANCELLED"), st, msg

            while True:
                done, st, msg = await asyncio.to_thread(_poll_restore)
                if st != last_state:
                    last_state = st
                    if on_progress:
                        await on_progress(f"Restoring '{db_name}': {st}")
                if done:
                    if st == "CANCELLED":
                        raise RuntimeError(
                            f"Restore of database '{db_name}' cancelled: {msg}"
                        )
                    break
                if asyncio.get_running_loop().time() >= deadline:
                    raise TimeoutError(
                        f"Timed out restoring database '{db_name}' (last state: {last_state})"
                    )
                await asyncio.sleep(DEFAULT_POLL_INTERVAL_SECONDS)

        completed_dbs.add(db_name)
        ctx["completed_databases"] = sorted(completed_dbs)
        if on_progress:
            await on_progress(f"Restored database '{db_name}' successfully")


async def _step_verify_and_cleanup(
    svc: DorisPlatformService,
    target: DorisPlatform,
    restore_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """Verify restored databases/tables exist and drop any temporary read-only repository."""
    ctx = restore_state.setdefault("context", {})
    kubeconfig = await svc.kubeconfig(target)
    namespace = await svc._resolve_namespace(target)
    admin_pass = _decrypt_or_raw(target.admin_password)
    repo_name = str(ctx.get("repo_name") or "")
    cleanup_repo = bool(ctx.get("cleanup_repo"))

    def _verify_and_drop() -> dict[str, int]:
        k8s_client = svc._build_k8s_client(kubeconfig)
        core_v1 = client.CoreV1Api(k8s_client)
        verified: dict[str, int] = {}
        for entry in ctx.get("databases") or []:
            db_name = validate_identifier(str(entry["database"]), "database name")
            rows = parse_tsv_rows(
                exec_doris_sql_in_fe_pod(
                    core_v1,
                    namespace,
                    target.name,
                    admin_pass,
                    f"SHOW TABLES FROM `{db_name}`;",
                )
            )
            verified[db_name] = len(rows)
        if cleanup_repo and repo_name:
            try:
                exec_doris_sql_in_fe_pod(
                    core_v1,
                    namespace,
                    target.name,
                    admin_pass,
                    build_drop_repository_sql(repo_name),
                )
            except Exception as exc:
                logger.warning(
                    "Failed to drop temporary Doris restore repository '%s': %s",
                    repo_name,
                    exc,
                )
        return verified

    verified_counts = await asyncio.to_thread(_verify_and_drop)
    ctx["verified_databases"] = verified_counts
    if on_progress:
        summary = ", ".join(f"{db} ({cnt} tables)" for db, cnt in verified_counts.items())
        await on_progress(f"Verified restored databases: {summary}")


async def _run_restore_workflow(platform_id: int) -> None:
    """Execute incomplete steps of a coupled Doris restore workflow sequentially."""
    engine = get_engine()
    req = _make_background_request()

    async with AsyncSession(engine) as session:
        model = await session.get(DorisPlatform, platform_id)
        state = await _load_state_for_update(session, platform_id)
        if not model or not state:
            return
        restore_state = deepcopy((state.extra_data or {}).get("restore_state") or {})
        if not restore_state or restore_state.get("status") != "in_progress":
            return
        if _all_steps_terminal(restore_state):
            has_failure = any(
                s.get("status") == "failed" for s in (restore_state.get("steps") or [])
            )
            restore_state["status"] = "error" if has_failure else "completed"
            restore_state["completed_at"] = _now_iso()
            _persist_restore_state(state, restore_state)
            await sync_task_run(
                session,
                restore_state.get("run_id"),
                status=restore_state["status"],
                steps=restore_state.get("steps"),
                context=restore_state.get("context"),
                error=restore_state.get("error"),
                completed_at=restore_state["completed_at"],
            )
            await session.commit()
            return

    step_order = [s["key"] for s in (restore_state.get("steps") or [])]

    for step_key in step_order:
        async with AsyncSession(engine) as session:
            model = await session.get(DorisPlatform, platform_id)
            state = await _load_state_for_update(session, platform_id)
            if not model or not state:
                return
            restore_state = deepcopy((state.extra_data or {}).get("restore_state") or {})
            if restore_state.get("status") != "in_progress":
                return
            step = _get_step(restore_state, step_key)
            if not step or step.get("status") == "completed":
                continue
            step["status"] = "running"
            step["attempts"] = int(step.get("attempts") or 0) + 1
            step["updated_at"] = _now_iso()
            _persist_restore_state(state, restore_state)
            await sync_task_run(
                session,
                restore_state.get("run_id"),
                status="in_progress",
                steps=restore_state.get("steps"),
                context=restore_state.get("context"),
            )
            await session.commit()

        async def _update_progress(message: str) -> None:
            async with AsyncSession(engine) as prog_session:
                prog_state = await _load_state_for_update(prog_session, platform_id)
                if not prog_state:
                    return
                prog_rs = deepcopy((prog_state.extra_data or {}).get("restore_state") or {})
                prog_step = _get_step(prog_rs, step_key)
                if prog_step:
                    prog_step["message"] = message
                    prog_step["updated_at"] = _now_iso()
                prog_rs["context"] = deepcopy(restore_state.get("context") or {})
                _persist_restore_state(prog_state, prog_rs)
                await sync_task_run(
                    prog_session,
                    prog_rs.get("run_id"),
                    steps=prog_rs.get("steps"),
                    context=prog_rs.get("context"),
                )
                await prog_session.commit()

        try:
            async with AsyncSession(engine) as step_session:
                step_model = await step_session.get(DorisPlatform, platform_id)
                if not step_model:
                    raise RuntimeError(f"Doris platform {platform_id} disappeared during restore")
                doris_svc = DorisPlatformService(req, step_session)
                if step_key == "deploy_and_wait_target":
                    await _step_deploy_and_wait_target(
                        doris_svc, step_model, restore_state, on_progress=_update_progress
                    )
                elif step_key == "configure_repository":
                    await _step_configure_repository(
                        doris_svc, step_model, restore_state, on_progress=_update_progress
                    )
                elif step_key == "restore_databases":
                    await _step_restore_databases(
                        doris_svc, step_model, restore_state, on_progress=_update_progress
                    )
                elif step_key == "verify_and_cleanup":
                    await _step_verify_and_cleanup(
                        doris_svc, step_model, restore_state, on_progress=_update_progress
                    )
                await step_session.commit()
        except Exception as exc:
            logger.exception(
                "Doris restore step '%s' failed for platform %s: %s",
                step_key,
                platform_id,
                exc,
            )
            async with AsyncSession(engine) as err_session:
                err_state = await _load_state_for_update(err_session, platform_id)
                if err_state:
                    err_rs = deepcopy((err_state.extra_data or {}).get("restore_state") or {})
                    err_step = _get_step(err_rs, step_key)
                    if err_step:
                        err_step["status"] = "failed"
                        err_step["message"] = str(exc)[:500]
                        err_step["updated_at"] = _now_iso()
                    err_rs["context"] = deepcopy(restore_state.get("context") or {})
                    err_rs["status"] = "error"
                    err_rs["error"] = str(exc)[:500]
                    err_rs["completed_at"] = _now_iso()
                    _persist_restore_state(err_state, err_rs)
                    await sync_task_run(
                        err_session,
                        err_rs.get("run_id"),
                        status="error",
                        steps=err_rs.get("steps"),
                        context=err_rs.get("context"),
                        error=err_rs["error"],
                        completed_at=err_rs["completed_at"],
                    )
                    await err_session.commit()
            return

        async with AsyncSession(engine) as done_session:
            done_state = await _load_state_for_update(done_session, platform_id)
            if not done_state:
                return
            done_rs = deepcopy((done_state.extra_data or {}).get("restore_state") or {})
            done_step = _get_step(done_rs, step_key)
            if done_step:
                done_step["status"] = "completed"
                done_step["updated_at"] = _now_iso()
            done_rs["context"] = deepcopy(restore_state.get("context") or {})
            if _all_steps_terminal(done_rs):
                done_rs["status"] = "completed"
                done_rs["error"] = None
                done_rs["completed_at"] = _now_iso()
            _persist_restore_state(done_state, done_rs)
            await sync_task_run(
                done_session,
                done_rs.get("run_id"),
                status=done_rs["status"],
                steps=done_rs.get("steps"),
                context=done_rs.get("context"),
                error=done_rs.get("error"),
                completed_at=done_rs.get("completed_at"),
            )
            await done_session.commit()


async def _mark_restore_workflow_error(platform_id: int, exc: Exception) -> None:
    """Persist an error status when a Doris restore task fails outside step handlers."""
    engine = get_engine()
    error_msg = str(exc)[:500]
    now_iso = _now_iso()
    try:
        async with AsyncSession(engine) as session:
            state = await _load_state_for_update(session, platform_id)
            if not state:
                return
            rs = deepcopy((state.extra_data or {}).get("restore_state") or {})
            if not rs or rs.get("status") != "in_progress":
                return
            rs["status"] = "error"
            rs["error"] = error_msg
            rs["completed_at"] = now_iso
            for step in rs.get("steps") or []:
                if step.get("status") == "running":
                    step["status"] = "failed"
                    step["message"] = error_msg
                    step["updated_at"] = now_iso
            _persist_restore_state(state, rs)
            await sync_task_run(
                session,
                rs.get("run_id"),
                status="error",
                steps=rs.get("steps"),
                context=rs.get("context"),
                error=error_msg,
                completed_at=now_iso,
            )
            await session.commit()
    except Exception:
        logger.exception(
            "Failed to persist terminal error state for Doris restore platform %s",
            platform_id,
        )


async def _execute_doris_restore_async(platform_id: int) -> None:
    """Acquire Redis lock with heartbeat and execute the Doris restore workflow."""
    key = _lock_key(platform_id)
    acquired = await acquire_task_lock(key)
    if not acquired:
        logger.info("Skipping Doris restore for platform %s; lock '%s' already held", platform_id, key)
        return
    try:
        await run_with_lock_heartbeat(
            key, lambda: _run_restore_workflow(platform_id)
        )
    except Exception as exc:
        logger.exception(
            "Unhandled error executing Doris restore workflow for platform %s: %s",
            platform_id,
            exc,
        )
        await _mark_restore_workflow_error(platform_id, exc)
        raise
    finally:
        await release_task_lock(key)


@app.task(acks_late=True, reject_on_worker_lost=True)
def execute_doris_restore_task(platform_id: int) -> None:
    """Celery task entrypoint to execute a coupled Doris native SQL restore workflow."""
    run_async(_execute_doris_restore_async(platform_id))


async def _recover_stuck_doris_restore_tasks(stale_seconds: int = 60) -> int:
    """Find interrupted in_progress Doris restore workflows and re-dispatch safely."""
    engine = get_engine()
    dispatched = 0
    now = datetime.now(tz=timezone.utc)

    async with AsyncSession(engine) as session:
        stmt = select(DorisPlatformState).with_for_update()
        states = (await session.exec(stmt)).all()
        to_dispatch: list[int] = []
        active_run_ids: set[int] = set()

        for state in states:
            extra = state.extra_data if isinstance(state.extra_data, dict) else {}
            rs = deepcopy(extra.get("restore_state") or {})
            if not rs or rs.get("status") != "in_progress":
                continue

            if _all_steps_terminal(rs):
                has_failure = any(
                    s.get("status") == "failed" for s in (rs.get("steps") or [])
                )
                rs["status"] = "error" if has_failure else "completed"
                rs["completed_at"] = _now_iso()
                _persist_restore_state(state, rs)
                await sync_task_run(
                    session,
                    rs.get("run_id"),
                    status=rs["status"],
                    steps=rs.get("steps"),
                    context=rs.get("context"),
                    error=rs.get("error"),
                    completed_at=rs["completed_at"],
                )
                continue

            if rs.get("run_id"):
                active_run_ids.add(int(rs["run_id"]))

            if await is_task_locked(_lock_key(state.platform_id)):
                continue

            incomplete_steps = [
                s for s in (rs.get("steps") or []) if s.get("status") in ("pending", "running")
            ]
            if not incomplete_steps:
                continue
            first_step = incomplete_steps[0]
            if stale_seconds > 0 and first_step.get("updated_at"):
                try:
                    updated_dt = datetime.fromisoformat(
                        str(first_step["updated_at"]).replace("Z", "+00:00")
                    )
                    if updated_dt.tzinfo is None:
                        updated_dt = updated_dt.replace(tzinfo=timezone.utc)
                    if (now - updated_dt).total_seconds() < stale_seconds:
                        continue
                except ValueError:
                    pass

            first_step["updated_at"] = _now_iso()
            _persist_restore_state(state, rs)
            to_dispatch.append(state.platform_id)

        orphan_stmt = select(BackgroundTaskRun).where(
            BackgroundTaskRun.task_type == "doris_restore",
            BackgroundTaskRun.status == "in_progress",
        )
        for run in (await session.exec(orphan_stmt)).all():
            if run.id in active_run_ids:
                continue
            now_iso = _now_iso()
            await sync_task_run(
                session,
                run.id,
                status="error",
                steps=run.steps,
                context=run.context,
                error="Workflow state is no longer active or target cluster was removed.",
                completed_at=now_iso,
            )

        await session.commit()

    for pid in to_dispatch:
        execute_doris_restore_task.delay(pid)
        dispatched += 1
    return dispatched


@app.task(acks_late=False, reject_on_worker_lost=False, max_retries=0)
def recover_stuck_doris_restore_tasks(stale_seconds: int = 60) -> int:
    """Periodic watchdog task to recover stuck coupled Doris restore workflows."""
    return run_async(_recover_stuck_doris_restore_tasks(stale_seconds=stale_seconds))
