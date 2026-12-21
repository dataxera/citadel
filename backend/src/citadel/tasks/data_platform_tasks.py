# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from datetime import datetime, timezone
import logging
from types import SimpleNamespace
from typing import Any

from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.celery_app import app
from citadel.fw.model import get_engine, ts_now
from citadel.tasks.base import run_async
from citadel.platform_service.airflow.service import AirflowPlatformService
from citadel.platform_service.base import PlatformService
from citadel.platform_service.doris.service import DorisPlatformService
from citadel.platform_service.doris_disaggregated.service import (
    DorisDisaggregatedPlatformService,
)
from citadel.platform_service.foundationdb.service import FoundationDBPlatformService
from citadel.platform_service.hive_metastore.service import HiveMetastorePlatformService
from citadel.platform_service.kafka.service import KafkaPlatformService
from citadel.platform_service.nifi.service import NifiPlatformService
from citadel.platform_service.pgsql.service import PgSqlPlatformService
from citadel.platform_service.superset.service import SupersetPlatformService
from citadel.platform_service.trino.service import TrinoPlatformService
from citadel.service.data_platform.model import (
    DataPlatform,
    build_initial_deploy_state,
)
from citadel.service.fleet.blueprints import BLUEPRINT_CATALOG
from citadel.tasks.resiliency import (
    acquire_task_lock,
    is_task_locked,
    release_task_lock,
    run_with_lock_heartbeat,
)

logger = logging.getLogger(__name__)

_PLATFORM_SERVICE_MAP: dict[str, type[PlatformService[Any]]] = {
    "pgsql": PgSqlPlatformService,
    "hive_metastore": HiveMetastorePlatformService,
    "trino": TrinoPlatformService,
    "superset": SupersetPlatformService,
    "doris": DorisPlatformService,
    "doris_disaggregated": DorisDisaggregatedPlatformService,
    "foundationdb": FoundationDBPlatformService,
    "kafka": KafkaPlatformService,
    "nifi": NifiPlatformService,
    "airflow": AirflowPlatformService,
}


def _lock_key(data_platform_id: int) -> str:
    """Return the distributed lock key for a DataPlatform deployment task."""
    return f"data_platform_deploy:{data_platform_id}"


def _upstream_step_keys(blueprint_id: str, step_key: str) -> list[str]:
    """Return the list of upstream step_keys that a step depends on via fk_wiring."""
    bp = BLUEPRINT_CATALOG.get(blueprint_id)
    if not bp:
        return []
    step_def = next((s for s in bp.steps if s.step_key == step_key), None)
    if not step_def:
        return []
    deps: list[str] = []
    for target in step_def.fk_wiring.values():
        if isinstance(target, list):
            deps.extend(target)
        elif isinstance(target, str):
            deps.append(target)
    return deps


def _make_worker_request() -> Any:
    """Return a minimal Request-like object for instantiating PlatformService in Celery workers."""
    return SimpleNamespace(headers={}, state=SimpleNamespace())


async def _update_deploy_state(
    engine: Any,
    data_platform_id: int,
    mutator: Any,
) -> dict[str, Any] | None:
    """Update DataPlatform.deploy_state atomically under a row lock."""
    async with AsyncSession(engine) as session:
        stmt = (
            select(DataPlatform)
            .where(DataPlatform.id == data_platform_id)
            .with_for_update()
        )
        suite = (await session.exec(stmt)).first()
        if not suite:
            return None
        state = dict(suite.deploy_state or {})
        mutator(state)
        state["updated_at"] = ts_now().isoformat()
        suite.deploy_state = state
        flag_modified(suite, "deploy_state")
        session.add(suite)
        await session.commit()
        return state


async def _wait_for_services_online(
    engine: Any,
    data_platform_id: int,
    step_key: str,
    entries: list[dict[str, Any]],
    poll_interval: float,
    wait_timeout: float,
    *,
    step_status: str = "waiting_ready",
    error_prefix: str = "Dependency",
) -> tuple[bool, str | None]:
    """Poll target services until all are online or timeout/error occurs."""
    if not entries:
        return True, None

    deadline = asyncio.get_running_loop().time() + wait_timeout
    req = _make_worker_request()
    consecutive_errors: dict[str, int] = {}
    max_consecutive_errors = 6

    while True:
        all_ready = True
        waiting_labels: list[str] = []

        async with AsyncSession(engine) as session:
            for dep in entries:
                dep_key = dep.get("service_key", "")
                dep_id = dep.get("id") or dep.get("service_id")
                dep_label = dep.get("label") or dep.get("name") or dep_key
                svc_cls = _PLATFORM_SERVICE_MAP.get(dep_key)
                if not svc_cls or dep_id is None:
                    continue

                svc = svc_cls(req, session)
                model = await svc.get(dep_id)
                if not model:
                    return False, f"{error_prefix} {dep_label} no longer exists"

                try:
                    await svc.poll_status(model)
                except Exception as poll_exc:
                    logger.warning(f"Transient poll error for {error_prefix.lower()} {dep_label}: {poll_exc}")
                state = await svc.platform_state(model)
                dep_status = state.status if state else None
                dep_active = bool(getattr(state, "active", False)) if state else False
                dep_msg = state.message if state else None
                await session.commit()

                if dep_status == "error":
                    # Treat initial ArgoCD Missing/Unknown states or brief startup errors as transient
                    is_reconciling = bool(
                        dep_msg and ("Health: Missing" in dep_msg or "Health: Unknown" in dep_msg)
                    )
                    err_count = consecutive_errors.get(dep_label, 0) + 1
                    consecutive_errors[dep_label] = err_count
                    if not is_reconciling and err_count >= max_consecutive_errors:
                        return False, f"{error_prefix} {dep_label} entered error state: {dep_msg or 'unknown error'}"
                    all_ready = False
                    waiting_labels.append(dep_label)
                    continue

                consecutive_errors.pop(dep_label, None)
                if step_status == "provisioning" and dep_status == "offline" and not dep_active:
                    return False, f"{error_prefix} {dep_label} was decommissioned"
                if dep_status != "online" or not dep_active:
                    all_ready = False
                    waiting_labels.append(dep_label)

        if all_ready:
            return True, None

        waiting_msg = f"Waiting for {', '.join(waiting_labels)} to become online..."
        await _update_deploy_state(
            engine,
            data_platform_id,
            lambda st, msg=waiting_msg, sk=step_key, st_status=step_status: (
                st.__setitem__("message", msg),
                st.get("steps", {}).get(sk, {}).__setitem__("status", st_status),
                st.get("steps", {}).get(sk, {}).__setitem__("message", msg),
                st.get("steps", {}).get(sk, {}).__setitem__("updated_at", ts_now().isoformat()),
            ),
        )

        if asyncio.get_running_loop().time() >= deadline:
            return False, f"Timed out waiting for {', '.join(waiting_labels)} to become online"

        await asyncio.sleep(poll_interval)


async def _run_deploy_data_platform(
    data_platform_id: int,
    poll_interval: float = 5.0,
    wait_timeout: float = 600.0,
) -> None:
    """Execute dependency-ordered deployment for a DataPlatform with resiliency locking."""
    lock = _lock_key(data_platform_id)
    if not await acquire_task_lock(lock):
        logger.info(f"DataPlatform {data_platform_id} deploy already locked; skipping")
        return

    engine = get_engine()

    async def _execute() -> None:
        suite = None
        for attempt in range(10):
            async with AsyncSession(engine) as session:
                suite = await session.get(DataPlatform, data_platform_id)
                if suite:
                    services = list(suite.services or [])
                    blueprint_id = suite.blueprint_id
                    existing_state = dict(suite.deploy_state or {})
                    break
            if attempt < 9:
                await asyncio.sleep(0.5)

        if not suite:
            logger.warning(
                f"DataPlatform {data_platform_id} not found after waiting for commit; skipping deploy"
            )
            return

        if existing_state.get("status") == "completed":
            return

        if not existing_state.get("steps"):
            await _update_deploy_state(
                engine,
                data_platform_id,
                lambda st: st.update(build_initial_deploy_state(services)),
            )

        services_by_step = {
            (e.get("step_key") or e.get("name")): e for e in services
        }
        req = _make_worker_request()

        for entry in services:
            step_key = entry.get("step_key") or entry.get("name")
            svc_key = entry.get("service_key", "")
            svc_id = entry.get("id") or entry.get("service_id")
            label = entry.get("label") or entry.get("title") or step_key

            # Re-read state for idempotent step skipping
            async with AsyncSession(engine) as session:
                suite_cur = await session.get(DataPlatform, data_platform_id)
                if not suite_cur:
                    return
                step_state = (suite_cur.deploy_state or {}).get("steps", {}).get(step_key, {})
                if step_state.get("status") == "completed":
                    continue

            await _update_deploy_state(
                engine,
                data_platform_id,
                lambda st, sk=step_key, lbl=label: (
                    st.__setitem__("current_step", sk),
                    st.__setitem__("message", f"Preparing {lbl}..."),
                ),
            )

            # 1. Wait for upstream dependencies if any
            dep_keys = _upstream_step_keys(blueprint_id, step_key)
            upstream_entries = [
                services_by_step[k] for k in dep_keys if k in services_by_step
            ]
            ok, err_msg = await _wait_for_services_online(
                engine,
                data_platform_id,
                step_key,
                upstream_entries,
                poll_interval=poll_interval,
                wait_timeout=wait_timeout,
                step_status="waiting_ready",
                error_prefix="Dependency",
            )
            if not ok:
                await _update_deploy_state(
                    engine,
                    data_platform_id,
                    lambda st, sk=step_key, msg=err_msg: (
                        st.__setitem__("status", "error"),
                        st.__setitem__("message", msg),
                        st.get("steps", {}).get(sk, {}).__setitem__("status", "failed"),
                        st.get("steps", {}).get(sk, {}).__setitem__("message", msg),
                        st.get("steps", {}).get(sk, {}).__setitem__("updated_at", ts_now().isoformat()),
                    ),
                )
                return

            # 2. Deploy this service
            svc_cls = _PLATFORM_SERVICE_MAP.get(svc_key)
            if not svc_cls or svc_id is None:
                continue

            await _update_deploy_state(
                engine,
                data_platform_id,
                lambda st, sk=step_key, lbl=label: (
                    st.__setitem__("message", f"Creating {lbl} resources..."),
                    st.get("steps", {}).get(sk, {}).__setitem__("status", "creating"),
                    st.get("steps", {}).get(sk, {}).__setitem__(
                        "attempts",
                        int(st.get("steps", {}).get(sk, {}).get("attempts", 0)) + 1,
                    ),
                    st.get("steps", {}).get(sk, {}).__setitem__(
                        "message", f"Creating {lbl} resources..."
                    ),
                    st.get("steps", {}).get(sk, {}).__setitem__("updated_at", ts_now().isoformat()),
                ),
            )

            try:
                async with AsyncSession(engine) as session:
                    svc = svc_cls(req, session)
                    model = await svc.get(svc_id)
                    if model:
                        await svc.deploy(model)
                    await session.commit()
            except Exception as exc:
                logger.exception(f"Failed deploying {label} for DataPlatform {data_platform_id}")
                err = str(exc)
                await _update_deploy_state(
                    engine,
                    data_platform_id,
                    lambda st, sk=step_key, msg=err: (
                        st.__setitem__("status", "error"),
                        st.__setitem__("message", f"Failed deploying {sk}: {msg}"),
                        st.get("steps", {}).get(sk, {}).__setitem__("status", "failed"),
                        st.get("steps", {}).get(sk, {}).__setitem__("message", msg),
                        st.get("steps", {}).get(sk, {}).__setitem__("updated_at", ts_now().isoformat()),
                    ),
                )
                return

            await _update_deploy_state(
                engine,
                data_platform_id,
                lambda st, sk=step_key, lbl=label: (
                    st.__setitem__("message", f"Provisioning {lbl}..."),
                    st.get("steps", {}).get(sk, {}).__setitem__("status", "provisioning"),
                    st.get("steps", {}).get(sk, {}).__setitem__(
                        "message", f"Provisioning {lbl}..."
                    ),
                    st.get("steps", {}).get(sk, {}).__setitem__("updated_at", ts_now().isoformat()),
                ),
            )

            # 3. Wait until this service itself is online before marking completed
            ok_self, self_err = await _wait_for_services_online(
                engine,
                data_platform_id,
                step_key,
                [entry],
                poll_interval=poll_interval,
                wait_timeout=wait_timeout,
                step_status="provisioning",
                error_prefix="Service",
            )
            if not ok_self:
                await _update_deploy_state(
                    engine,
                    data_platform_id,
                    lambda st, sk=step_key, msg=self_err: (
                        st.__setitem__("status", "error"),
                        st.__setitem__("message", msg),
                        st.get("steps", {}).get(sk, {}).__setitem__("status", "failed"),
                        st.get("steps", {}).get(sk, {}).__setitem__("message", msg),
                        st.get("steps", {}).get(sk, {}).__setitem__("updated_at", ts_now().isoformat()),
                    ),
                )
                return

            await _update_deploy_state(
                engine,
                data_platform_id,
                lambda st, sk=step_key, lbl=label: (
                    st.get("steps", {}).get(sk, {}).__setitem__("status", "completed"),
                    st.get("steps", {}).get(sk, {}).__setitem__("message", f"{lbl} is online"),
                    st.get("steps", {}).get(sk, {}).__setitem__("updated_at", ts_now().isoformat()),
                ),
            )

        await _update_deploy_state(
            engine,
            data_platform_id,
            lambda st: (
                st.__setitem__("status", "completed"),
                st.__setitem__("current_step", None),
                st.__setitem__("completed_at", ts_now().isoformat()),
                st.__setitem__("message", "All services online"),
            ),
        )

    try:
        await run_with_lock_heartbeat(lock, _execute)
    finally:
        await release_task_lock(lock)


@app.task(acks_late=True, reject_on_worker_lost=True)
def deploy_data_platform_task(data_platform_id: int) -> None:
    """Celery task to deploy a DataPlatform's services sequentially in dependency order."""
    run_async(_run_deploy_data_platform(data_platform_id))


async def _recover_stuck_data_platform_deploy_tasks(stale_seconds: int = 60) -> int:
    """Re-dispatch or reconcile any DataPlatform deployments stuck in_progress."""
    engine = get_engine()
    dispatched = 0
    now = datetime.now(timezone.utc)

    async with AsyncSession(engine) as session:
        suites = list((await session.exec(select(DataPlatform))).all())
        for suite in suites:
            state = dict(suite.deploy_state or {})
            if state.get("status") != "in_progress":
                continue

            steps = state.get("steps") or {}
            if steps and all(
                s.get("status") in {"completed", "failed"} for s in steps.values()
            ):
                has_failed = any(s.get("status") == "failed" for s in steps.values())
                state["status"] = "error" if has_failed else "completed"
                state["completed_at"] = ts_now().isoformat()
                suite.deploy_state = state
                flag_modified(suite, "deploy_state")
                session.add(suite)
                await session.commit()
                continue

            if await is_task_locked(_lock_key(suite.id)):
                continue

            updated_raw = state.get("updated_at")
            if stale_seconds > 0 and updated_raw:
                try:
                    updated_dt = datetime.fromisoformat(updated_raw)
                    if (now - updated_dt).total_seconds() < stale_seconds:
                        continue
                except ValueError:
                    pass

            suite_id = suite.id
            state["updated_at"] = ts_now().isoformat()
            suite.deploy_state = state
            flag_modified(suite, "deploy_state")
            session.add(suite)
            await session.commit()

            deploy_data_platform_task.delay(suite_id)
            dispatched += 1

    return dispatched


@app.task(acks_late=True, reject_on_worker_lost=True)
def recover_stuck_data_platform_deploy_tasks(stale_seconds: int = 60) -> int:
    """Celery task to recover stuck DataPlatform deployment workflows."""
    return run_async(_recover_stuck_data_platform_deploy_tasks(stale_seconds=stale_seconds))
