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
from citadel.backup_service.doris.backup_helpers import (
    build_drop_repository_sql,
    build_restore_snapshot_sql,
    build_s3_client,
    build_s3_tvf_insert_sql,
    exec_doris_sql_in_fe_pod,
    get_s3_json_by_key,
    parse_s3_uri,
    parse_tsv_rows,
    sanitize_log_text,
    should_use_path_style,
    validate_identifier,
)
from citadel.service.s3_storage.model import S3Storage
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


async def _step_configure_repository(
    svc: DorisPlatformService,
    target: DorisPlatform,
    restore_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """Create or verify the S3 repository (read-only for cross-cluster restores)."""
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
    reserve_replica = bool(ctx.get("reserve_replica"))
    scope_mode = str(ctx.get("scope_mode") or "include")
    table_entries_by_db = ctx.get("table_entries_by_db") or {}
    completed_dbs = set(ctx.get("completed_databases") or [])
    kubeconfig = await svc.kubeconfig(target)
    namespace = await svc._resolve_namespace(target)
    admin_pass = _decrypt_or_raw(target.admin_password)

    for entry in ctx.get("databases") or []:
        db_name = validate_identifier(str(entry["database"]), "database name")
        snap_name = str(entry["snapshot_name"])
        backup_ts = str(entry["backup_timestamp"])
        db_table_entries = table_entries_by_db.get(db_name) or None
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
                replication_num=None if reserve_replica else replication_num,
                reserve_replica=reserve_replica,
                scope_mode=scope_mode,
                table_entries=db_table_entries,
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
                if step_key == "configure_repository":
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


DDL_REPLAY_ORDER: tuple[str, ...] = (
    "catalog",
    "database",
    "table",
    "view",
    "materialized_view",
    "role",
    "user",
    "grant",
)


def _is_already_exists_error(exc: Exception) -> bool:
    """Return True when a Doris SQL error indicates the object already exists."""
    msg = str(exc).lower()
    return (
        "already exists" in msg
        or "errcode = 2" in msg and "exist" in msg
        or "duplicate" in msg and "exist" in msg
    )


def _drop_sql_for_statement(stmt: dict[str, Any]) -> str | None:
    """Build a DROP IF EXISTS statement for conflict_mode='replace'."""
    kind = str(stmt.get("kind") or "")
    db = stmt.get("database")
    name = str(stmt.get("name") or "")
    if not name:
        return None
    if kind == "catalog":
        return f"DROP CATALOG IF EXISTS `{validate_identifier(name, 'catalog')}`;"
    if kind == "database":
        return f"DROP DATABASE IF EXISTS `{validate_identifier(name, 'database')}`;"
    if kind == "table" and db:
        return f"DROP TABLE IF EXISTS `{validate_identifier(db, 'database')}`.`{validate_identifier(name, 'table')}`;"
    if kind == "view" and db:
        return f"DROP VIEW IF EXISTS `{validate_identifier(db, 'database')}`.`{validate_identifier(name, 'view')}`;"
    if kind == "materialized_view" and db:
        return f"DROP MATERIALIZED VIEW IF EXISTS `{validate_identifier(db, 'database')}`.`{validate_identifier(name, 'materialized view')}`;"
    return None


async def _execute_ddl_restore_async(platform_id: int) -> dict[str, Any]:
    """Replay a Doris DDL & Metadata bundle from S3 in dependency order."""
    key = _lock_key(platform_id)
    if not await acquire_task_lock(key):
        return {"status": "skipped", "reason": "locked"}
    engine = get_engine()
    req = _make_background_request()
    warnings: list[str] = []
    applied = 0
    skipped = 0
    try:
        async with AsyncSession(engine) as session:
            target = await session.get(DorisPlatform, platform_id)
            state = await _load_state_for_update(session, platform_id)
            if not target or not state:
                return {"status": "missing"}
            rs = deepcopy((state.extra_data or {}).get("restore_state") or {})
            if not rs or rs.get("status") != "in_progress":
                return {"status": "idle"}
            ctx = rs.setdefault("context", {})
            s3_storage = await session.get(S3Storage, int(ctx["s3_storage_id"]))
            if not s3_storage:
                raise RuntimeError("S3 storage not found for DDL restore")
            bucket, _ = parse_s3_uri(str(ctx["backup_destination"]))
            bundle_key = f"{str(ctx['s3_prefix']).rstrip('/')}/bundle.json"
            s3_client = build_s3_client(s3_storage)
            bundle = await asyncio.to_thread(get_s3_json_by_key, s3_client, bucket, bundle_key)
            if not bundle:
                raise RuntimeError(f"DDL bundle '{bundle_key}' not found in S3")

            conflict_mode = str(ctx.get("conflict_mode") or "skip").lower()
            allowed_types = set(ctx.get("object_types") or DDL_REPLAY_ORDER)
            allowed_dbs = {d for d in (ctx.get("databases") or []) if d}
            statements = list(bundle.get("statements") or [])
            order_idx = {k: i for i, k in enumerate(DDL_REPLAY_ORDER)}
            statements.sort(key=lambda s: order_idx.get(str(s.get("kind") or ""), 99))

            doris_svc = DorisPlatformService(req, session)
            kubeconfig = await doris_svc.kubeconfig(target)
            namespace = await doris_svc._resolve_namespace(target)
            admin_pass = _decrypt_or_raw(target.admin_password)

            def _replay() -> tuple[int, int, list[str]]:
                k8s_client = doris_svc._build_k8s_client(kubeconfig)
                core_v1 = client.CoreV1Api(k8s_client)
                local_applied = 0
                local_skipped = 0
                local_warnings: list[str] = []
                for stmt in statements:
                    kind = str(stmt.get("kind") or "")
                    if kind not in allowed_types:
                        continue
                    db_name = stmt.get("database")
                    if allowed_dbs and db_name and db_name not in allowed_dbs:
                        continue
                    sql = str(stmt.get("sql") or "").strip()
                    if not sql or sql.startswith("--"):
                        local_skipped += 1
                        continue
                    if stmt.get("warning"):
                        local_warnings.append(f"[{kind}] {stmt.get('name')}: {stmt['warning']}")
                    if kind == "table" and db_name:
                        exec_doris_sql_in_fe_pod(
                            core_v1,
                            namespace,
                            target.name,
                            admin_pass,
                            f"CREATE DATABASE IF NOT EXISTS `{validate_identifier(db_name, 'database')}`;",
                        )
                    if conflict_mode == "replace":
                        drop_sql = _drop_sql_for_statement(stmt)
                        if drop_sql:
                            exec_doris_sql_in_fe_pod(
                                core_v1, namespace, target.name, admin_pass, drop_sql
                            )
                    exec_sql = f"USE `{validate_identifier(db_name, 'database')}`; {sql}" if (
                        db_name and kind in ("table", "view", "materialized_view")
                    ) else sql
                    if not exec_sql.endswith(";"):
                        exec_sql += ";"
                    try:
                        exec_doris_sql_in_fe_pod(
                            core_v1, namespace, target.name, admin_pass, exec_sql
                        )
                        local_applied += 1
                    except Exception as exc:
                        if conflict_mode == "skip" and _is_already_exists_error(exc):
                            local_skipped += 1
                            continue
                        if kind in ("user", "role", "grant"):
                            local_warnings.append(
                                f"[{kind}] {stmt.get('name')}: {sanitize_log_text(str(exc))[:200]}"
                            )
                            local_skipped += 1
                            continue
                        raise
                return local_applied, local_skipped, local_warnings

            applied, skipped, warnings = await asyncio.to_thread(_replay)
            ctx["applied_count"] = applied
            ctx["skipped_count"] = skipped
            ctx["warnings"] = warnings
            now_iso = _now_iso()
            rs["status"] = "completed"
            rs["error"] = None
            rs["completed_at"] = now_iso
            for step in rs.get("steps") or []:
                step["status"] = "completed"
                step["updated_at"] = now_iso
                step["message"] = f"Applied {applied}, skipped {skipped}"
            _persist_restore_state(state, rs)
            await sync_task_run(
                session,
                rs.get("run_id"),
                status="completed",
                steps=rs.get("steps"),
                context=ctx,
                completed_at=now_iso,
            )
            await session.commit()
            return {"status": "completed", "applied": applied, "skipped": skipped, "warnings": warnings}
    except Exception as exc:
        logger.exception("DDL restore failed for platform %s: %s", platform_id, exc)
        await _mark_restore_workflow_error(platform_id, exc)
        raise
    finally:
        await release_task_lock(key)


@app.task(acks_late=True, reject_on_worker_lost=True)
def execute_doris_ddl_restore_task(platform_id: int) -> dict[str, Any]:
    """Celery task entrypoint to replay a Doris DDL & Metadata backup bundle."""
    return run_async(_execute_ddl_restore_async(platform_id))


async def _execute_export_restore_async(platform_id: int) -> dict[str, Any]:
    """Restore exported Parquet tables from S3 into Doris via S3 TVF INSERT INTO."""
    key = _lock_key(platform_id)
    if not await acquire_task_lock(key):
        return {"status": "skipped", "reason": "locked"}
    engine = get_engine()
    req = _make_background_request()
    try:
        async with AsyncSession(engine) as session:
            target = await session.get(DorisPlatform, platform_id)
            state = await _load_state_for_update(session, platform_id)
            if not target or not state:
                return {"status": "missing"}
            rs = deepcopy((state.extra_data or {}).get("restore_state") or {})
            if not rs or rs.get("status") != "in_progress":
                return {"status": "idle"}
            ctx = rs.setdefault("context", {})
            s3_storage = await session.get(S3Storage, int(ctx["s3_storage_id"]))
            if not s3_storage:
                raise RuntimeError("S3 storage not found for export restore")
            bucket, _ = parse_s3_uri(str(ctx["backup_destination"]))
            endpoint = (s3_storage.endpoint_url or "").strip()
            region = s3_storage.region or "us-east-1"
            access_key = s3_storage.access_key or ""
            secret_key = _decrypt_or_raw(s3_storage.secret_key or "")
            use_path_style = should_use_path_style(endpoint)
            truncate_before = bool(ctx.get("truncate_before_load"))
            target_db_override = ctx.get("target_database") or None
            table_mappings = ctx.get("table_mappings") or {}
            tables = list(ctx.get("tables") or [])

            doris_svc = DorisPlatformService(req, session)
            kubeconfig = await doris_svc.kubeconfig(target)
            namespace = await doris_svc._resolve_namespace(target)
            admin_pass = _decrypt_or_raw(target.admin_password)

            def _load_tables() -> dict[str, int]:
                k8s_client = doris_svc._build_k8s_client(kubeconfig)
                core_v1 = client.CoreV1Api(k8s_client)
                counts: dict[str, int] = {}
                for entry in tables:
                    src_db = validate_identifier(str(entry["database"]), "source database")
                    src_tbl = validate_identifier(str(entry["table"]), "source table")
                    dst_db = validate_identifier(
                        str(target_db_override or src_db), "target database"
                    )
                    dst_tbl = validate_identifier(
                        str(table_mappings.get(f"{src_db}.{src_tbl}") or src_tbl),
                        "target table",
                    )
                    tbl_prefix = str(entry["s3_prefix"]).rstrip("/")
                    s3_uri = f"s3://{bucket}/{tbl_prefix}/*.parquet"
                    if truncate_before:
                        exec_doris_sql_in_fe_pod(
                            core_v1,
                            namespace,
                            target.name,
                            admin_pass,
                            f"TRUNCATE TABLE `{dst_db}`.`{dst_tbl}`;",
                        )
                    insert_sql = build_s3_tvf_insert_sql(
                        target_db=dst_db,
                        target_table=dst_tbl,
                        s3_uri=s3_uri,
                        endpoint=endpoint,
                        region=region,
                        access_key=access_key,
                        secret_key=secret_key,
                        file_format="parquet",
                        use_path_style=use_path_style,
                    )
                    exec_doris_sql_in_fe_pod(
                        core_v1,
                        namespace,
                        target.name,
                        admin_pass,
                        insert_sql,
                        timeout=DEFAULT_RESTORE_POLL_TIMEOUT_SECONDS,
                    )
                    cnt_rows = parse_tsv_rows(
                        exec_doris_sql_in_fe_pod(
                            core_v1,
                            namespace,
                            target.name,
                            admin_pass,
                            f"SELECT COUNT(*) AS cnt FROM `{dst_db}`.`{dst_tbl}`;",
                        )
                    )
                    counts[f"{dst_db}.{dst_tbl}"] = int(
                        (cnt_rows[0].get("cnt") if cnt_rows else 0) or 0
                    )
                return counts

            row_counts = await asyncio.to_thread(_load_tables)
            ctx["row_counts"] = row_counts
            now_iso = _now_iso()
            rs["status"] = "completed"
            rs["error"] = None
            rs["completed_at"] = now_iso
            for step in rs.get("steps") or []:
                step["status"] = "completed"
                step["updated_at"] = now_iso
                step["message"] = f"Loaded {len(row_counts)} table(s)"
            _persist_restore_state(state, rs)
            await sync_task_run(
                session,
                rs.get("run_id"),
                status="completed",
                steps=rs.get("steps"),
                context=ctx,
                completed_at=now_iso,
            )
            await session.commit()
            return {"status": "completed", "row_counts": row_counts}
    except Exception as exc:
        logger.exception("Export restore failed for platform %s: %s", platform_id, exc)
        await _mark_restore_workflow_error(platform_id, exc)
        raise
    finally:
        await release_task_lock(key)


@app.task(acks_late=True, reject_on_worker_lost=True)
def execute_doris_export_restore_task(platform_id: int) -> dict[str, Any]:
    """Celery task entrypoint to restore Doris Parquet exports via S3 TVF."""
    return run_async(_execute_export_restore_async(platform_id))
