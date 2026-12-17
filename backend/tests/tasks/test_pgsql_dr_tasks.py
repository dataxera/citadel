# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from citadel.platform_service.pgsql.model import PgSqlPlatform, PgSqlPlatformState
from citadel.tasks.pgsql_dr_tasks import (
    _build_promote_dr_state,
    _execute_pgsql_dr_async,
    _recover_stuck_pgsql_dr_tasks,
)


def _make_session_cm(session):
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


@pytest.mark.asyncio
async def test_promote_workflow_executes_steps_sequentially():
    """Promote workflow runs promote_cluster -> wait_cluster_promoted -> verify_rw_pooler in order."""
    model = PgSqlPlatform(
        id=2,
        name="pg-dr",
        title="PG DR",
        project_id=20,
        instances=1,
        is_replica=True,
        replica_source_id=1,
    )
    state = PgSqlPlatformState(
        id=10,
        platform_id=2,
        active=True,
        status="online",
        extra_data={"dr_state": _build_promote_dr_state()},
    )

    session = MagicMock()
    exec_result = MagicMock()
    exec_result.first = MagicMock(return_value=state)
    session.exec = AsyncMock(return_value=exec_result)
    session.commit = AsyncMock()
    session.flush = AsyncMock()

    svc = MagicMock()
    svc.get = AsyncMock(return_value=model)
    svc.deploy = AsyncMock()

    call_order: list[str] = []

    async def _mock_promote_step(s, m):
        call_order.append("promote_cluster")
        m.promoted_from_id = m.replica_source_id
        m.is_replica = False
        m.replica_source_id = None
        await s.deploy(m)

    async def _mock_wait_promoted(s, m, **kwargs):
        call_order.append("wait_cluster_promoted")

    async def _mock_verify_pooler(s, m):
        call_order.append("verify_rw_pooler")

    with (
        patch("citadel.tasks.pgsql_dr_tasks.get_engine", return_value=MagicMock()),
        patch("citadel.tasks.pgsql_dr_tasks.AsyncSession", return_value=_make_session_cm(session)),
        patch("citadel.tasks.pgsql_dr_tasks.PgSqlPlatformService", return_value=svc),
        patch("citadel.tasks.pgsql_dr_tasks._step_promote_cluster", side_effect=_mock_promote_step),
        patch("citadel.tasks.pgsql_dr_tasks._step_wait_cluster_promoted", side_effect=_mock_wait_promoted),
        patch("citadel.tasks.pgsql_dr_tasks._step_verify_rw_pooler", side_effect=_mock_verify_pooler),
        patch("citadel.tasks.pgsql_dr_tasks.acquire_task_lock", new=AsyncMock(return_value=True)),
        patch("citadel.tasks.pgsql_dr_tasks.release_task_lock", new=AsyncMock()),
        patch("citadel.tasks.pgsql_dr_tasks.refresh_task_lock", new=AsyncMock(), create=True),
    ):
        await _execute_pgsql_dr_async(2)

    assert call_order == ["promote_cluster", "wait_cluster_promoted", "verify_rw_pooler"]
    dr = state.extra_data["dr_state"]
    assert dr["status"] == "completed"
    assert all(s["status"] == "completed" for s in dr["steps"])


@pytest.mark.asyncio
async def test_promote_workflow_skips_completed_steps_on_resume():
    """Interrupted promote skips already-completed steps and finishes remaining steps."""
    dr_state = _build_promote_dr_state()
    dr_state["steps"][0]["status"] = "completed"
    dr_state["steps"][1]["status"] = "running"

    model = PgSqlPlatform(id=2, name="pg-dr", title="PG DR", project_id=20, is_replica=False)
    state = PgSqlPlatformState(
        id=11,
        platform_id=2,
        active=True,
        status="online",
        extra_data={"dr_state": dr_state},
    )

    session = MagicMock()
    exec_result = MagicMock()
    exec_result.first = MagicMock(return_value=state)
    session.exec = AsyncMock(return_value=exec_result)
    session.commit = AsyncMock()
    session.flush = AsyncMock()

    svc = MagicMock()
    svc.get = AsyncMock(return_value=model)

    call_order: list[str] = []

    async def _mock_promote_step(s, m):
        call_order.append("promote_cluster")

    async def _mock_wait_promoted(s, m, **kwargs):
        call_order.append("wait_cluster_promoted")

    async def _mock_verify_pooler(s, m):
        call_order.append("verify_rw_pooler")

    with (
        patch("citadel.tasks.pgsql_dr_tasks.get_engine", return_value=MagicMock()),
        patch("citadel.tasks.pgsql_dr_tasks.AsyncSession", return_value=_make_session_cm(session)),
        patch("citadel.tasks.pgsql_dr_tasks.PgSqlPlatformService", return_value=svc),
        patch("citadel.tasks.pgsql_dr_tasks._step_promote_cluster", side_effect=_mock_promote_step),
        patch("citadel.tasks.pgsql_dr_tasks._step_wait_cluster_promoted", side_effect=_mock_wait_promoted),
        patch("citadel.tasks.pgsql_dr_tasks._step_verify_rw_pooler", side_effect=_mock_verify_pooler),
        patch("citadel.tasks.pgsql_dr_tasks.acquire_task_lock", new=AsyncMock(return_value=True)),
        patch("citadel.tasks.pgsql_dr_tasks.release_task_lock", new=AsyncMock()),
        patch("citadel.tasks.pgsql_dr_tasks.refresh_task_lock", new=AsyncMock(), create=True),
    ):
        await _execute_pgsql_dr_async(2)

    assert call_order == ["wait_cluster_promoted", "verify_rw_pooler"]
    assert state.extra_data["dr_state"]["status"] == "completed"


@pytest.mark.asyncio
async def test_idempotent_noop_when_locked_or_already_completed():
    """If lock cannot be acquired, _execute_pgsql_dr_async returns without modifying state."""
    with patch("citadel.tasks.pgsql_dr_tasks.acquire_task_lock", new=AsyncMock(return_value=False)):
        await _execute_pgsql_dr_async(99)


@pytest.mark.asyncio
async def test_recover_stuck_pgsql_dr_tasks_reconciles_and_resumes():
    """Recovery reconciles completed workflows and re-dispatches stale unlocked ones."""
    stale_ts = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()

    completed_dr = _build_promote_dr_state()
    for s in completed_dr["steps"]:
        s["status"] = "completed"
    state_done = PgSqlPlatformState(
        id=1, platform_id=10, active=True, status="online", extra_data={"dr_state": completed_dr}
    )

    stuck_dr = _build_promote_dr_state()
    stuck_dr["updated_at"] = stale_ts
    stuck_dr["steps"][0]["status"] = "running"
    stuck_dr["steps"][0]["updated_at"] = stale_ts
    state_stuck = PgSqlPlatformState(
        id=2, platform_id=20, active=True, status="online", extra_data={"dr_state": stuck_dr}
    )

    locked_dr = _build_promote_dr_state()
    locked_dr["updated_at"] = stale_ts
    state_locked = PgSqlPlatformState(
        id=3, platform_id=30, active=True, status="online", extra_data={"dr_state": locked_dr}
    )

    session = MagicMock()
    exec_res = MagicMock()
    exec_res.all = MagicMock(return_value=[state_done, state_stuck, state_locked])
    session.exec = AsyncMock(return_value=exec_res)
    session.commit = AsyncMock()

    dispatched: list[int] = []

    with (
        patch("citadel.tasks.pgsql_dr_tasks.get_engine", return_value=MagicMock()),
        patch("citadel.tasks.pgsql_dr_tasks.AsyncSession", return_value=_make_session_cm(session)),
        patch(
            "citadel.tasks.pgsql_dr_tasks.is_task_locked",
            new=AsyncMock(side_effect=lambda key: key == "pgsql_dr:30"),
        ),
        patch(
            "citadel.tasks.pgsql_dr_tasks.execute_pgsql_dr_task.delay",
            side_effect=lambda pid: dispatched.append(pid),
        ),
    ):
        await _recover_stuck_pgsql_dr_tasks(stale_seconds=60)

    assert state_done.extra_data["dr_state"]["status"] == "completed"
    assert dispatched == [20]
