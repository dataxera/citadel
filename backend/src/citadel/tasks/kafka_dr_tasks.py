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
from citadel.platform_service.kafka.model import KafkaPlatform, KafkaPlatformState
from citadel.platform_service.kafka.service import (
    KafkaPlatformService,
    _find_ready_broker_pod,
    _inspect_mm2_cr,
    build_promote_dr_state,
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

DR_LOCK_PREFIX = "kafka_dr"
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
    replication_policy: str = "identity",
    reconfigure_source_as_replica: bool = True,
    run_id: int | None = None,
) -> dict[str, Any]:
    """Build initial dr_state payload for a multi-step Kafka DR promotion workflow."""
    return build_promote_dr_state(
        source_id=source_id,
        replication_policy=replication_policy,
        reconfigure_source_as_replica=reconfigure_source_as_replica,
        run_id=run_id,
    )


async def _load_state_for_update(
    session: AsyncSession, platform_id: int
) -> KafkaPlatformState | None:
    """Load KafkaPlatformState row with a row-level lock."""
    stmt = (
        select(KafkaPlatformState)
        .where(KafkaPlatformState.platform_id == platform_id)
        .with_for_update()
    )
    res = await session.exec(stmt)
    return res.first()


def _persist_dr_state(state: KafkaPlatformState, dr_state: dict[str, Any]) -> None:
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


async def _check_kafka_reachable(
    svc: KafkaPlatformService, model: KafkaPlatform
) -> bool:
    """Return True if at least one Kafka broker pod is Running and Ready."""
    try:
        kubeconfig = await svc.kubeconfig(model)
        namespace = await svc._resolve_namespace(model)
    except Exception as exc:
        logger.info(f"Kafka cluster {model.name} unreachable: {exc}")
        return False

    def _probe() -> bool:
        k8s_client = svc._build_k8s_client(kubeconfig)
        core_v1 = client.CoreV1Api(k8s_client)
        pod_name, ready_count = _find_ready_broker_pod(core_v1, namespace, model.name)
        return bool(pod_name and ready_count >= 1)

    try:
        return await asyncio.to_thread(_probe)
    except Exception as exc:
        logger.info(f"Kafka cluster {model.name} probe failed: {exc}")
        return False


async def _step_check_source_and_drain_lag(
    svc: KafkaPlatformService,
    model: KafkaPlatform,
    dr_state: dict[str, Any],
    on_progress: Any = None,
) -> None:
    """Check if source Kafka is reachable and drain MirrorMaker 2 lag to 0 if online."""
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

    is_up = await _check_kafka_reachable(svc, source_model)
    ctx["source_was_up"] = is_up
    if not is_up:
        if on_progress:
            await on_progress(
                f"Source cluster '{source_model.name}' is unreachable; proceeding with failover."
            )
        return

    deadline = asyncio.get_running_loop().time() + DEFAULT_WAIT_TIMEOUT_SECONDS
    last_msg: str | None = None
    while True:
        rep_status = await svc.get_replication_status(model)
        sync_state = rep_status.get("sync_state")
        lag = rep_status.get("total_lag_messages")
        if lag is None:
            msg = f"Sync: {sync_state}, lag unavailable; proceeding."
            if on_progress:
                await on_progress(msg)
            return
        msg = f"Sync: {sync_state}, lag: {lag:,} message(s)"
        if msg != last_msg:
            last_msg = msg
            if on_progress:
                await on_progress(msg)
        if lag == 0:
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(
                f"Timed out waiting for Kafka replication lag to drain ({msg})"
            )
        await asyncio.sleep(DEFAULT_POLL_INTERVAL_SECONDS)


async def _step_stop_mm2_and_promote(
    svc: KafkaPlatformService,
    model: KafkaPlatform,
    dr_state: dict[str, Any],
) -> None:
    """Clean up cross-cluster Cilium shadow Services, flip model to primary, and deploy."""
    ctx = dr_state.get("context") or {}
    source_id = ctx.get("source_id") or model.replica_source_id

    if model.is_replica:
        if source_id and not model.replica_source_bootstrap:
            try:
                source_model = await svc.get(source_id)
                if await svc._is_cross_cluster_pair(source_model, model):
                    source_ns = await svc._resolve_namespace(source_model)
                    target_kc = await svc.kubeconfig(model)
                    await svc._delete_cilium_repl_services(
                        target_kc,
                        source_ns,
                        source_model.name,
                        int(source_model.replica_count or 3),
                    )
            except Exception as exc:
                logger.debug(
                    f"Could not clean up old shadow Cilium Services on Kafka promote: {exc}"
                )

        # Preserve original replication settings in context for optional reverse-replication
        ctx.setdefault("topics_pattern", model.topics_pattern)
        ctx.setdefault("topics_exclude_pattern", model.topics_exclude_pattern)
        ctx.setdefault("groups_pattern", model.groups_pattern)
        ctx.setdefault("groups_exclude_pattern", model.groups_exclude_pattern)
        ctx.setdefault("sync_group_offsets", bool(model.sync_group_offsets))
        ctx.setdefault("mm2_replicas", int(model.mm2_replicas or 1))

        model.promoted_from_id = source_id
        model.is_replica = False
        model.replica_source_id = None
        model.replica_source_bootstrap = None
        await svc.session.commit()

    await svc.deploy(model)


async def _step_wait_mm2_stopped_and_healthy(
    svc: KafkaPlatformService,
    model: KafkaPlatform,
    *,
    timeout_seconds: int = DEFAULT_WAIT_TIMEOUT_SECONDS,
    poll_interval: int = DEFAULT_POLL_INTERVAL_SECONDS,
    on_progress: Any = None,
) -> None:
    """Wait until MirrorMaker 2 CR is removed and all target Kafka broker pods are Ready."""
    kubeconfig = await svc.kubeconfig(model)
    namespace = await svc._resolve_namespace(model)
    mm2_name = f"{model.name}-mm2"
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    last_detail: str | None = None

    def _check() -> tuple[bool, str]:
        k8s_client = svc._build_k8s_client(kubeconfig)
        custom_api = client.CustomObjectsApi(k8s_client)
        core_v1 = client.CoreV1Api(k8s_client)
        mm2_info = _inspect_mm2_cr(custom_api, namespace, mm2_name)
        if mm2_info is not None:
            return False, f"Waiting for MirrorMaker 2 '{mm2_name}' to be removed"
        _pod, ready_count = _find_ready_broker_pod(core_v1, namespace, model.name)
        expected = int(model.replica_count or 1)
        if ready_count >= expected:
            return True, f"MM2 removed; brokers ready ({ready_count}/{expected})"
        return False, f"MM2 removed; waiting for brokers ({ready_count}/{expected})"

    while True:
        done, detail = await asyncio.to_thread(_check)
        if detail != last_detail:
            last_detail = detail
            if on_progress:
                await on_progress(detail)
        if done:
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(
                f"Timed out waiting for promoted Kafka cluster '{model.name}' ({detail})"
            )
        await asyncio.sleep(poll_interval)


async def _step_reconfigure_source_as_replica(
    svc: KafkaPlatformService,
    model: KafkaPlatform,
    dr_state: dict[str, Any],
    *,
    timeout_seconds: int = DEFAULT_WAIT_TIMEOUT_SECONDS,
    poll_interval: int = DEFAULT_POLL_INTERVAL_SECONDS,
    on_progress: Any = None,
) -> None:
    """Reconfigure the old source Kafka cluster as a reverse DR replica of the promoted primary."""
    ctx = dr_state.get("context") or {}
    source_id = ctx.get("source_id") or model.promoted_from_id
    if not source_id:
        return

    try:
        source_model = await svc.get(source_id)
    except Exception:
        raise RuntimeError(
            f"Old source Kafka cluster (id={source_id}) no longer exists."
        )

    is_up = await _check_kafka_reachable(svc, source_model)
    if not is_up:
        raise RuntimeError(
            f"Old source cluster '{source_model.name}' is currently unreachable. "
            "Bring it back online and click Resume to configure reverse replication."
        )

    already_configured = (
        source_model.is_replica and source_model.replica_source_id == model.id
    )
    if not already_configured:
        source_model.is_replica = True
        source_model.replica_source_id = model.id
        source_model.replication_policy = ctx.get("replication_policy") or "identity"
        source_model.replica_source_bootstrap = None
        if ctx.get("topics_pattern") is not None:
            source_model.topics_pattern = ctx["topics_pattern"]
        if ctx.get("topics_exclude_pattern") is not None:
            source_model.topics_exclude_pattern = ctx["topics_exclude_pattern"]
        if ctx.get("groups_pattern") is not None:
            source_model.groups_pattern = ctx["groups_pattern"]
        if ctx.get("groups_exclude_pattern") is not None:
            source_model.groups_exclude_pattern = ctx["groups_exclude_pattern"]
        if ctx.get("sync_group_offsets") is not None:
            source_model.sync_group_offsets = bool(ctx["sync_group_offsets"])
        if ctx.get("mm2_replicas") is not None:
            source_model.mm2_replicas = int(ctx["mm2_replicas"])
        await svc.session.commit()

        if on_progress:
            await on_progress(
                f"Deploying reverse MirrorMaker 2 on '{source_model.name}'..."
            )
        await svc.deploy(source_model)

    source_kc = await svc.kubeconfig(source_model)
    source_ns = await svc._resolve_namespace(source_model)
    mm2_name = f"{source_model.name}-mm2"
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    last_detail: str | None = None

    def _check_mm2_ready() -> tuple[bool, str]:
        k8s_client = svc._build_k8s_client(source_kc)
        custom_api = client.CustomObjectsApi(k8s_client)
        info = _inspect_mm2_cr(custom_api, source_ns, mm2_name)
        if not info:
            return False, f"Waiting for reverse MirrorMaker 2 '{mm2_name}' to be created"
        if info.get("ready"):
            return True, f"Reverse MirrorMaker 2 '{mm2_name}' is Ready"
        return False, info.get("ready_message") or f"Reverse MirrorMaker 2 '{mm2_name}' initializing"

    while True:
        ready, detail = await asyncio.to_thread(_check_mm2_ready)
        if detail != last_detail:
            last_detail = detail
            if on_progress:
                await on_progress(detail)
        if ready:
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(
                f"Timed out waiting for reverse MirrorMaker 2 '{mm2_name}' ({detail})"
            )
        await asyncio.sleep(poll_interval)


async def _run_dr_workflow(platform_id: int) -> None:
    """Execute pending/running steps sequentially for a Kafka DR promote workflow."""
    async with AsyncSession(get_engine(), expire_on_commit=False) as session:
        state = await _load_state_for_update(session, platform_id)
        if not state:
            return
        dr_state = deepcopy((state.extra_data or {}).get("dr_state") or {})
        if not dr_state or dr_state.get("status") != "in_progress":
            return

        svc = KafkaPlatformService(_make_background_request(), session)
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
                f"Executing Kafka DR {operation} step '{step_key}' (attempt {current_step['attempts']}) for platform {platform_id}"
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
                    if step_key == "check_source_and_drain_lag":
                        await _step_check_source_and_drain_lag(
                            svc, model, dr_state, on_progress=_update_progress
                        )
                    elif step_key == "stop_mm2_and_promote":
                        await _step_stop_mm2_and_promote(svc, model, dr_state)
                    elif step_key == "wait_mm2_stopped_and_healthy":
                        await _step_wait_mm2_stopped_and_healthy(
                            svc, model, on_progress=_update_progress
                        )
                    elif step_key == "reconfigure_source_as_replica":
                        await _step_reconfigure_source_as_replica(
                            svc, model, dr_state, on_progress=_update_progress
                        )
                    else:
                        raise ValueError(f"Unknown Kafka promote step: {step_key}")
                else:
                    raise ValueError(f"Unknown Kafka DR operation: {operation}")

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
                    f"Kafka DR {operation} step '{step_key}' failed for platform {platform_id}: {exc}"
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


async def _execute_kafka_dr_async(platform_id: int) -> None:
    """Acquire distributed lock and run Kafka DR workflow with heartbeat renewal."""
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
def execute_kafka_dr_task(platform_id: int) -> None:
    """Celery task executing multi-step Kafka DR promote workflows."""
    run_async(_execute_kafka_dr_async(platform_id))


async def _recover_stuck_kafka_dr_tasks(stale_seconds: int = 60) -> None:
    """Recover interrupted or unfinalized Kafka DR workflows."""
    now = datetime.now(timezone.utc)
    to_dispatch: list[int] = []

    async with AsyncSession(get_engine(), expire_on_commit=False) as session:
        stmt = select(KafkaPlatformState)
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
        execute_kafka_dr_task.delay(pid)


@app.task(acks_late=True, reject_on_worker_lost=True)
def recover_stuck_kafka_dr_tasks(stale_seconds: int = 60) -> None:
    """Celery Beat / startup watchdog task to recover stuck Kafka DR workflows."""
    run_async(_recover_stuck_kafka_dr_tasks(stale_seconds=stale_seconds))
