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
from citadel.platform_service.pgsql.model import PgSqlPlatform, PgSqlPlatformState
from citadel.platform_service.pgsql.service import PgSqlPlatformService
from citadel.tasks.base import run_async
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


def _build_promote_dr_state() -> dict[str, Any]:
    """Build initial dr_state payload for a multi-step DR promotion workflow."""
    now = _now_iso()
    return {
        "operation": "promote",
        "status": "in_progress",
        "started_at": now,
        "updated_at": now,
        "completed_at": None,
        "error": None,
        "steps": [
            {
                "key": "promote_cluster",
                "label": "Update cluster spec & deploy standalone primary",
                "status": "pending",
                "message": "Waiting to start",
                "updated_at": now,
                "attempts": 0,
            },
            {
                "key": "wait_cluster_promoted",
                "label": "Wait for CNPG cluster promotion & healthy primary",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
            {
                "key": "verify_rw_pooler",
                "label": "Verify read-write PgBouncer pooler readiness",
                "status": "pending",
                "message": "Waiting for previous step",
                "updated_at": now,
                "attempts": 0,
            },
        ],
    }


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


async def _step_promote_cluster(
    svc: PgSqlPlatformService, model: PgSqlPlatform
) -> None:
    """Switch model from DR replica to standalone primary and deploy via ArgoCD."""
    if model.is_replica:
        model.promoted_from_id = model.replica_source_id
        model.is_replica = False
        model.replica_source_id = None
        model.replica_source_host = None
        await svc.session.flush()
    await svc.deploy(model)

    # Also patch the live CNPG Cluster CR directly so promotion begins immediately
    # without waiting for ArgoCD's periodic sync, and request an ArgoCD refresh.
    kubeconfig = await svc.kubeconfig(model)
    namespace = await svc._resolve_namespace(model)

    def _patch_live_cluster() -> None:
        k8s_client = svc._build_k8s_client(kubeconfig)
        custom_api = client.CustomObjectsApi(k8s_client)
        try:
            custom_api.patch_namespaced_custom_object(
                group="postgresql.cnpg.io",
                version="v1",
                namespace=namespace,
                plural="clusters",
                name=model.name,
                body={"spec": {"replica": {"enabled": False}}},
            )
        except client.exceptions.ApiException as exc:
            logger.debug(
                f"Could not patch Cluster/{model.name} replica.enabled=false: {exc.reason}"
            )
        try:
            custom_api.patch_namespaced_custom_object(
                group="argoproj.io",
                version="v1alpha1",
                namespace="argocd",
                plural="applications",
                name=model.name,
                body={"metadata": {"annotations": {"argocd.argoproj.io/refresh": "normal"}}},
            )
        except client.exceptions.ApiException as exc:
            logger.debug(
                f"Could not refresh ArgoCD Application/{model.name}: {exc.reason}"
            )

    await asyncio.to_thread(_patch_live_cluster)


async def _wait_cnpg_cluster_healthy(
    svc: PgSqlPlatformService,
    model: PgSqlPlatform,
    *,
    require_not_replica: bool = False,
    timeout_seconds: int = DEFAULT_WAIT_TIMEOUT_SECONDS,
    poll_interval: int = DEFAULT_POLL_INTERVAL_SECONDS,
    on_progress: Any = None,
) -> None:
    """Poll Kubernetes CNPG Cluster CR until healthy (and optionally non-replica)."""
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
            if not model.is_replica:
                try:
                    custom_api.patch_namespaced_custom_object(
                        group="postgresql.cnpg.io",
                        version="v1",
                        namespace=namespace,
                        plural="clusters",
                        name=model.name,
                        body={"spec": {"replica": {"enabled": False}}},
                    )
                except client.exceptions.ApiException:
                    pass
            return False, "Cluster spec.replica.enabled is still true (waiting for ArgoCD sync)"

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
                    await prog_session.commit()

            try:
                if operation == "promote":
                    if step_key == "promote_cluster":
                        await _step_promote_cluster(svc, model)
                    elif step_key == "wait_cluster_promoted":
                        await _step_wait_cluster_promoted(svc, model, on_progress=_update_progress)
                    elif step_key == "verify_rw_pooler":
                        await _step_verify_rw_pooler(svc, model)
                    else:
                        raise ValueError(f"Unknown promote step: {step_key}")
                else:
                    raise ValueError(f"Unknown DR operation: {operation}")

                state = await _load_state_for_update(session, platform_id)
                if not state:
                    return
                dr_state = deepcopy((state.extra_data or {}).get("dr_state") or {})
                for s in dr_state.get("steps") or []:
                    if s.get("key") == step_key:
                        s["status"] = "completed"
                        s["message"] = "Completed"
                        s["updated_at"] = _now_iso()
                        break
                _persist_dr_state(state, dr_state)
                await session.commit()

            except Exception as exc:
                logger.exception(
                    f"PgSQL DR {operation} step '{step_key}' failed for platform {platform_id}: {exc}"
                )
                state = await _load_state_for_update(session, platform_id)
                if state:
                    dr_state = deepcopy((state.extra_data or {}).get("dr_state") or {})
                    for s in dr_state.get("steps") or []:
                        if s.get("key") == step_key:
                            s["status"] = "failed"
                            s["message"] = str(exc)
                            s["updated_at"] = _now_iso()
                            break
                    dr_state["status"] = "error"
                    dr_state["error"] = str(exc)
                    _persist_dr_state(state, dr_state)
                    await session.commit()
                return

        # All steps completed
        state = await _load_state_for_update(session, platform_id)
        if state:
            dr_state = deepcopy((state.extra_data or {}).get("dr_state") or {})
            dr_state["status"] = "completed"
            dr_state["completed_at"] = _now_iso()
            dr_state["error"] = None
            _persist_dr_state(state, dr_state)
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
            to_dispatch.append(state.platform_id)

        await session.commit()

    for pid in to_dispatch:
        execute_pgsql_dr_task.delay(pid)


@app.task(acks_late=True, reject_on_worker_lost=True)
def recover_stuck_pgsql_dr_tasks(stale_seconds: int = 60) -> None:
    """Celery Beat / startup watchdog task to recover stuck PostgreSQL DR workflows."""
    run_async(_recover_stuck_pgsql_dr_tasks(stale_seconds=stale_seconds))
