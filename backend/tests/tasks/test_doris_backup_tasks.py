# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Unit tests for crash-resilient coupled Apache Doris restore Celery workflows."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from citadel.celery_app import app as celery_app
from citadel.platform_service.doris.model import DorisPlatform, DorisPlatformState
from citadel.platform_service.doris.service import (
    DorisPlatformService,
    build_doris_restore_state,
)
from citadel.tasks.doris_backup_tasks import (
    _execute_doris_restore_async,
    _recover_stuck_doris_restore_tasks,
    _run_restore_workflow,
    _step_configure_repository,
    _step_restore_databases,
    _step_verify_and_cleanup,
)
from citadel.tasks.tracker import BackgroundTaskRun


def _mock_session_context(session):
    """Build an async context manager wrapper yielding a mocked AsyncSession."""
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


def _make_state_and_model(target_mode: str = "same_cluster"):
    """Build sample DorisPlatform and DorisPlatformState with an initial restore_state."""
    model = DorisPlatform(
        id=12,
        name="doris-target",
        title="Doris Target",
        project_id=1,
        fe_replicas=1,
        be_replicas=2,
    )
    rs = build_doris_restore_state(
        source_id=1,
        source_name="doris-src",
        target_id=12,
        target_name="doris-target",
        target_mode=target_mode,
        backup_id="bkp-1",
        repo_name="citadel_bkp_doris_src",
        backup_destination="s3://bkt/doris",
        s3_storage_id=10,
        databases=[
            {
                "database": "sales",
                "snapshot_name": "citadel_1",
                "backup_timestamp": "2026-12-21-02-00-00",
                "status": "finished",
            }
        ],
        replication_num=2,
        cleanup_repo=(target_mode != "same_cluster"),
        run_id=55,
    )
    state = DorisPlatformState(
        platform_id=12,
        active=True,
        status="online",
        extra_data={"restore_state": rs},
    )
    return model, state, rs


@pytest.mark.asyncio
async def test_doris_restore_partial_progress_resumes_incomplete_steps():
    """Completed steps are skipped; only pending/running steps execute."""
    model, state, rs = _make_state_and_model("new_cluster")
    rs["steps"][0]["status"] = "completed"
    rs["steps"][1]["status"] = "completed"
    state.extra_data["restore_state"] = rs

    session = MagicMock()
    session.get = AsyncMock(return_value=model)
    exec_res = MagicMock()
    exec_res.first.return_value = state
    session.exec = AsyncMock(return_value=exec_res)
    session.commit = AsyncMock()

    step_deploy = AsyncMock()
    step_repo = AsyncMock()
    step_restore = AsyncMock()
    step_verify = AsyncMock()

    with (
        patch("citadel.tasks.doris_backup_tasks.get_engine", return_value=MagicMock()),
        patch(
            "citadel.tasks.doris_backup_tasks.AsyncSession",
            side_effect=lambda *args, **kwargs: _mock_session_context(session),
        ),
        patch("citadel.tasks.doris_backup_tasks.sync_task_run", new=AsyncMock()),
        patch("citadel.tasks.doris_backup_tasks._step_deploy_and_wait_target", step_deploy),
        patch("citadel.tasks.doris_backup_tasks._step_configure_repository", step_repo),
        patch("citadel.tasks.doris_backup_tasks._step_restore_databases", step_restore),
        patch("citadel.tasks.doris_backup_tasks._step_verify_and_cleanup", step_verify),
    ):
        await _run_restore_workflow(12)

    step_deploy.assert_not_awaited()
    step_repo.assert_not_awaited()
    step_restore.assert_awaited_once()
    step_verify.assert_awaited_once()
    assert state.extra_data["restore_state"]["status"] == "completed"


@pytest.mark.asyncio
async def test_doris_restore_recovery_respects_active_lock_and_reconciles():
    """Recovery skips locked workflows, reconciles terminal ones, and re-dispatches stale ones."""
    _, locked_state, locked_rs = _make_state_and_model("same_cluster")
    locked_state.platform_id = 1
    stale_dt = (datetime.now(tz=timezone.utc) - timedelta(seconds=120)).isoformat()
    locked_rs["steps"][0]["updated_at"] = stale_dt
    locked_state.extra_data["restore_state"] = locked_rs

    _, done_state, done_rs = _make_state_and_model("same_cluster")
    done_state.platform_id = 2
    for s in done_rs["steps"]:
        s["status"] = "completed"
    done_state.extra_data["restore_state"] = done_rs

    _, stale_state, stale_rs = _make_state_and_model("same_cluster")
    stale_state.platform_id = 3
    stale_rs["steps"][0]["updated_at"] = stale_dt
    stale_state.extra_data["restore_state"] = stale_rs

    session = MagicMock()
    exec_res = MagicMock()
    exec_res.all.return_value = [locked_state, done_state, stale_state]
    orphan_res = MagicMock()
    orphan_res.all.return_value = []
    session.exec = AsyncMock(side_effect=[exec_res, orphan_res])
    session.commit = AsyncMock()

    async def _is_locked(key: str) -> bool:
        return key == "doris_restore:1"

    with (
        patch("citadel.tasks.doris_backup_tasks.get_engine", return_value=MagicMock()),
        patch(
            "citadel.tasks.doris_backup_tasks.AsyncSession",
            side_effect=lambda *args, **kwargs: _mock_session_context(session),
        ),
        patch("citadel.tasks.doris_backup_tasks.is_task_locked", side_effect=_is_locked),
        patch("citadel.tasks.doris_backup_tasks.sync_task_run", new=AsyncMock()),
        patch("citadel.tasks.doris_backup_tasks.execute_doris_restore_task.delay") as mock_delay,
    ):
        dispatched = await _recover_stuck_doris_restore_tasks(stale_seconds=60)

    assert dispatched == 1
    mock_delay.assert_called_once_with(3)
    assert done_state.extra_data["restore_state"]["status"] == "completed"


@pytest.mark.asyncio
async def test_doris_restore_idempotent_duplicate_delivery():
    """Duplicate Celery delivery exits immediately when the Redis lock is already held."""
    with (
        patch("citadel.tasks.doris_backup_tasks.acquire_task_lock", new=AsyncMock(return_value=False)),
        patch("citadel.tasks.doris_backup_tasks._run_restore_workflow", new=AsyncMock()) as mock_run,
    ):
        await _execute_doris_restore_async(12)
    mock_run.assert_not_awaited()


@pytest.mark.asyncio
async def test_doris_restore_executes_with_lock_heartbeat_and_releases():
    """Acquired lock runs workflow under heartbeat renewal and releases lock afterward."""
    mock_run = AsyncMock()
    mock_release = AsyncMock()
    with (
        patch("citadel.tasks.doris_backup_tasks.acquire_task_lock", new=AsyncMock(return_value=True)) as mock_acquire,
        patch("citadel.tasks.doris_backup_tasks.release_task_lock", mock_release),
        patch("citadel.tasks.doris_backup_tasks._run_restore_workflow", mock_run),
    ):
        await _execute_doris_restore_async(12)

    mock_acquire.assert_awaited_once_with("doris_restore:12")
    mock_run.assert_awaited_once_with(12)
    mock_release.assert_awaited_once_with("doris_restore:12")


@pytest.mark.asyncio
async def test_doris_restore_releases_lock_when_workflow_raises():
    """Lock is still released and workflow marked error if an unexpected exception occurs."""
    mock_run = AsyncMock(side_effect=RuntimeError("boom"))
    mock_release = AsyncMock()
    mock_mark_err = AsyncMock()
    with (
        patch("citadel.tasks.doris_backup_tasks.acquire_task_lock", new=AsyncMock(return_value=True)),
        patch("citadel.tasks.doris_backup_tasks.release_task_lock", mock_release),
        patch("citadel.tasks.doris_backup_tasks._run_restore_workflow", mock_run),
        patch("citadel.tasks.doris_backup_tasks._mark_restore_workflow_error", mock_mark_err),
    ):
        with pytest.raises(RuntimeError, match="boom"):
            await _execute_doris_restore_async(12)

    mock_mark_err.assert_awaited_once()
    assert mock_mark_err.await_args.args[0] == 12
    assert isinstance(mock_mark_err.await_args.args[1], RuntimeError)
    mock_release.assert_awaited_once_with("doris_restore:12")


@pytest.mark.asyncio
async def test_doris_restore_recovery_reconciles_orphaned_task_runs():
    """Orphaned in_progress BackgroundTaskRun rows are marked error when owning state is missing."""
    orphan_run = BackgroundTaskRun(
        id=99,
        task_type="doris_restore",
        resource_type="doris",
        resource_id=999,
        related_resource_type="doris",
        related_resource_id=1,
        resource_name="deleted-target",
        operation="restore:new_cluster",
        status="in_progress",
        steps=[],
        context={},
    )

    state_res = MagicMock()
    state_res.all.return_value = []
    orphan_res = MagicMock()
    orphan_res.all.return_value = [orphan_run]

    session = MagicMock()
    session.exec = AsyncMock(side_effect=[state_res, orphan_res])
    session.commit = AsyncMock()

    mock_sync = AsyncMock()
    with (
        patch("citadel.tasks.doris_backup_tasks.get_engine", return_value=MagicMock()),
        patch(
            "citadel.tasks.doris_backup_tasks.AsyncSession",
            side_effect=lambda *args, **kwargs: _mock_session_context(session),
        ),
        patch("citadel.tasks.doris_backup_tasks.sync_task_run", mock_sync),
    ):
        dispatched = await _recover_stuck_doris_restore_tasks(stale_seconds=60)

    assert dispatched == 0
    mock_sync.assert_awaited_once()
    assert mock_sync.await_args.args[1] == 99
    assert mock_sync.await_args.kwargs["status"] == "error"


@pytest.mark.asyncio
async def test_doris_restore_steps_repo_mode_restore_and_cleanup():
    """Verify repository read_only flag, restore SQL execution, table verification, and repo cleanup."""
    model, _, rs_existing = _make_state_and_model("existing_cluster")
    svc = MagicMock(spec=DorisPlatformService)
    svc.ensure_backup_repository = AsyncMock()
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns1")
    svc._build_k8s_client = MagicMock(return_value=MagicMock())

    await _step_configure_repository(svc, model, rs_existing)
    svc.ensure_backup_repository.assert_awaited_once_with(
        model,
        s3_storage_id=10,
        backup_destination="s3://bkt/doris",
        repo_name="citadel_bkp_doris_src",
        read_only=True,
        force_recreate=True,
    )

    # Restore databases + verify & cleanup
    executed_sql: list[str] = []

    def _fake_exec(core_v1, ns, cname, pw, sql, **kwargs):
        executed_sql.append(sql)
        if sql.startswith("SHOW RESTORE"):
            return "JobId\tLabel\tState\n1\tcitadel_1\tFINISHED\n"
        if sql.startswith("SHOW TABLES"):
            return "Tables_in_sales\norders\ncustomers\n"
        return ""

    with patch("citadel.tasks.doris_backup_tasks.exec_doris_sql_in_fe_pod", side_effect=_fake_exec):
        await _step_restore_databases(svc, model, rs_existing)
        await _step_verify_and_cleanup(svc, model, rs_existing)

    assert rs_existing["context"]["completed_databases"] == ["sales"]
    assert rs_existing["context"]["verified_databases"] == {"sales": 2}
    assert any(s.startswith("DROP REPOSITORY `citadel_bkp_doris_src`;") for s in executed_sql)


@pytest.mark.asyncio
async def test_doris_resume_restore_and_celery_registration():
    """Verify resume_restore resets failed steps and Celery beat/include register doris_backup_tasks."""
    model, state, rs = _make_state_and_model("same_cluster")
    rs["status"] = "error"
    rs["steps"][0]["status"] = "failed"
    state.extra_data["restore_state"] = rs

    svc = DorisPlatformService(MagicMock(), MagicMock())
    svc.platform_state = AsyncMock(return_value=state)
    svc.session.add = MagicMock()
    svc.session.flush = AsyncMock()

    with (
        patch("citadel.platform_service.doris.service.sync_task_run", new=AsyncMock()),
        patch("citadel.platform_service.doris.service.celery_app.send_task") as mock_send,
    ):
        updated = await svc.resume_restore(model)

    assert updated["status"] == "in_progress"
    assert updated["steps"][0]["status"] == "pending"
    mock_send.assert_called_once()
    assert "citadel.tasks.doris_backup_tasks" in celery_app.conf.include
    assert "recover-stuck-doris-restore-tasks" in celery_app.conf.beat_schedule
