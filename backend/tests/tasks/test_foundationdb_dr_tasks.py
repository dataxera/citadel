# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from citadel.platform_service.doris_disaggregated.model import (
    DorisDisaggregatedPlatform,
    DorisDisaggregatedPlatformState,
)
from citadel.platform_service.foundationdb.model import (
    FoundationDBPlatform,
    FoundationDBPlatformState,
)
from citadel.tasks.foundationdb_dr_tasks import (
    _build_promote_dr_state,
    _execute_foundationdb_dr_async,
    _recover_stuck_foundationdb_dr_tasks,
    _run_dr_workflow,
    _step_check_source_and_prepare_switch,
    _step_promote_cluster,
    _step_reconfigure_source_as_replica,
    _step_repoint_dependent_doris,
    _step_wait_sync_and_failover,
)
from citadel.tasks.tracker import BackgroundTaskRun


def _make_session_cm(session):
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


@pytest.mark.asyncio
async def test_fdb_promote_workflow_executes_steps_sequentially():
    """Promote workflow executes all 6 FoundationDB DR steps in order and finalizes BackgroundTaskRun."""
    dr_state = _build_promote_dr_state(
        source_id=1,
        dr_tag="default",
        dr_agent_count=2,
        run_id=88,
    )
    model = FoundationDBPlatform(
        id=2,
        name="fdb-dr",
        title="FDB DR",
        project_id=20,
        is_replica=True,
        replica_source_id=1,
    )
    state = FoundationDBPlatformState(
        id=10,
        platform_id=2,
        active=True,
        status="online",
        extra_data={"dr_state": dr_state},
    )
    run_row = BackgroundTaskRun(
        id=88,
        task_type="foundationdb_failover",
        resource_type="foundationdb",
        resource_id=2,
        related_resource_type="foundationdb",
        related_resource_id=1,
        operation="promote",
        status="in_progress",
        steps=dr_state["steps"],
        context=dr_state["context"],
    )

    session = MagicMock()
    exec_result = MagicMock()
    exec_result.first = MagicMock(return_value=state)
    session.exec = AsyncMock(return_value=exec_result)
    session.get = AsyncMock(return_value=run_row)
    session.commit = AsyncMock()
    session.flush = AsyncMock()

    svc = MagicMock()
    svc.get = AsyncMock(return_value=model)

    step1 = AsyncMock()
    step2 = AsyncMock()
    step3 = AsyncMock()
    step4 = AsyncMock()
    step5 = AsyncMock()
    step6 = AsyncMock()

    with (
        patch("citadel.tasks.foundationdb_dr_tasks.get_engine", return_value=MagicMock()),
        patch("citadel.tasks.foundationdb_dr_tasks.AsyncSession", return_value=_make_session_cm(session)),
        patch("citadel.tasks.foundationdb_dr_tasks.FoundationDBPlatformService", return_value=svc),
        patch("citadel.tasks.foundationdb_dr_tasks._step_check_source_and_prepare_switch", step1),
        patch("citadel.tasks.foundationdb_dr_tasks._step_wait_sync_and_failover", step2),
        patch("citadel.tasks.foundationdb_dr_tasks._step_promote_cluster", step3),
        patch("citadel.tasks.foundationdb_dr_tasks._step_wait_cluster_promoted", step4),
        patch("citadel.tasks.foundationdb_dr_tasks._step_repoint_dependent_doris", step5),
        patch("citadel.tasks.foundationdb_dr_tasks._step_reconfigure_source_as_replica", step6),
    ):
        await _run_dr_workflow(2)

    step1.assert_awaited_once()
    step2.assert_awaited_once()
    step3.assert_awaited_once()
    step4.assert_awaited_once()
    step5.assert_awaited_once()
    step6.assert_awaited_once()
    assert state.extra_data["dr_state"]["status"] == "completed"
    assert state.extra_data["dr_state"]["completed_at"] is not None
    assert run_row.status == "completed"


@pytest.mark.asyncio
async def test_fdb_planned_switchover_vs_unplanned_failover():
    """Planned switchover uses fdbdr switch and reconfigures source; unplanned failover uses fdbdr abort --dstonly."""
    source = FoundationDBPlatform(
        id=1,
        name="fdb-src",
        title="FDB Src",
        project_id=10,
        enable_backup=True,
        backup_destination="s3://bkp/fdb",
        s3_storage_id=5,
        backup_snapshot_period_seconds=3600,
        backup_agent_count=2,
    )
    replica = FoundationDBPlatform(
        id=2,
        name="fdb-dr",
        title="FDB DR",
        project_id=20,
        is_replica=True,
        replica_source_id=1,
        dr_tag="dr-a",
        dr_agent_count=2,
    )
    svc = MagicMock()
    svc.session = MagicMock(commit=AsyncMock())
    svc.get = AsyncMock(return_value=source)
    svc.platform_state = AsyncMock(
        return_value=FoundationDBPlatformState(platform_id=1, active=True, status="online")
    )
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns-a")
    svc._build_k8s_client = MagicMock(return_value=MagicMock())
    svc.upsert_dr_resources_for_reverse_switch = AsyncMock()
    svc.delete_dr_resources = AsyncMock()
    svc.deploy = AsyncMock()
    svc.get_replication_status = AsyncMock(
        return_value={"sync_state": "synchronized", "lag_seconds": 0.5}
    )

    # Planned switchover path (source healthy)
    dr_state = _build_promote_dr_state(source_id=1, dr_tag="dr-a", dr_agent_count=2)
    with (
        patch("citadel.tasks.foundationdb_dr_tasks.client.CustomObjectsApi"),
        patch("citadel.tasks.foundationdb_dr_tasks.client.CoreV1Api"),
        patch("citadel.tasks.foundationdb_dr_tasks._inspect_fdb_cluster_cr", return_value={"healthy": True}),
        patch("citadel.tasks.foundationdb_dr_tasks._wait_dr_agent_ready", new=AsyncMock()),
        patch("citadel.tasks.foundationdb_dr_tasks._exec_in_dr_agent_pod", return_value="Switch complete") as mock_exec,
    ):
        await _step_check_source_and_prepare_switch(svc, replica, dr_state)
        assert dr_state["context"]["source_was_up"] is True
        svc.upsert_dr_resources_for_reverse_switch.assert_awaited_once()

        await _step_wait_sync_and_failover(svc, replica, dr_state)
        assert mock_exec.call_args.args[3] == [
            "fdbdr",
            "switch",
            "-s",
            "/var/fdb-source/cluster-file",
            "-d",
            "/var/fdb-dest/cluster-file",
            "-t",
            "dr-a",
        ]
        assert dr_state["context"]["failover_executed"] is True

        await _step_promote_cluster(svc, replica, dr_state)
        assert replica.is_replica is False
        assert replica.promoted_from_id == 1
        assert replica.backup_destination == "s3://bkp/fdb"
        svc.delete_dr_resources.assert_awaited_once()
        svc.deploy.assert_awaited_once_with(replica)

        await _step_reconfigure_source_as_replica(svc, replica, dr_state)
        assert source.is_replica is True
        assert source.replica_source_id == 2
        assert source.enable_backup is False

    # Unplanned failover path (source down)
    replica2 = FoundationDBPlatform(
        id=3,
        name="fdb-dr2",
        title="FDB DR 2",
        project_id=20,
        is_replica=True,
        replica_source_id=1,
        dr_tag="dr-b",
    )
    dr_state2 = _build_promote_dr_state(source_id=1, dr_tag="dr-b", dr_agent_count=2)
    svc.platform_state = AsyncMock(
        return_value=FoundationDBPlatformState(platform_id=1, active=False, status="offline")
    )
    svc.deploy.reset_mock()
    with (
        patch("citadel.tasks.foundationdb_dr_tasks.client.CoreV1Api"),
        patch("citadel.tasks.foundationdb_dr_tasks._exec_in_dr_agent_pod", return_value="Aborted") as mock_exec2,
    ):
        await _step_check_source_and_prepare_switch(svc, replica2, dr_state2)
        assert dr_state2["context"]["source_was_up"] is False

        await _step_wait_sync_and_failover(svc, replica2, dr_state2)
        assert mock_exec2.call_args.args[3] == [
            "fdbdr",
            "abort",
            "-d",
            "/var/fdb-dest/cluster-file",
            "-t",
            "dr-b",
            "--dstonly",
        ]

        await _step_reconfigure_source_as_replica(svc, replica2, dr_state2)
        svc.deploy.assert_not_awaited()


@pytest.mark.asyncio
async def test_fdb_partial_progress_resume_skips_completed_steps():
    """Resuming a workflow skips already-completed steps and runs remaining pending steps."""
    dr_state = _build_promote_dr_state(source_id=1, run_id=90)
    dr_state["steps"][0]["status"] = "completed"
    dr_state["steps"][1]["status"] = "completed"
    dr_state["steps"][2]["status"] = "running"

    model = FoundationDBPlatform(id=2, name="fdb-dr", title="FDB DR", project_id=20, is_replica=True, replica_source_id=1)
    state = FoundationDBPlatformState(id=10, platform_id=2, active=True, status="online", extra_data={"dr_state": dr_state})

    session = MagicMock()
    exec_result = MagicMock()
    exec_result.first = MagicMock(return_value=state)
    session.exec = AsyncMock(return_value=exec_result)
    session.get = AsyncMock(return_value=None)
    session.commit = AsyncMock()
    session.flush = AsyncMock()

    svc = MagicMock()
    svc.get = AsyncMock(return_value=model)

    step1 = AsyncMock()
    step2 = AsyncMock()
    step3 = AsyncMock()
    step4 = AsyncMock()
    step5 = AsyncMock()
    step6 = AsyncMock()

    with (
        patch("citadel.tasks.foundationdb_dr_tasks.get_engine", return_value=MagicMock()),
        patch("citadel.tasks.foundationdb_dr_tasks.AsyncSession", return_value=_make_session_cm(session)),
        patch("citadel.tasks.foundationdb_dr_tasks.FoundationDBPlatformService", return_value=svc),
        patch("citadel.tasks.foundationdb_dr_tasks._step_check_source_and_prepare_switch", step1),
        patch("citadel.tasks.foundationdb_dr_tasks._step_wait_sync_and_failover", step2),
        patch("citadel.tasks.foundationdb_dr_tasks._step_promote_cluster", step3),
        patch("citadel.tasks.foundationdb_dr_tasks._step_wait_cluster_promoted", step4),
        patch("citadel.tasks.foundationdb_dr_tasks._step_repoint_dependent_doris", step5),
        patch("citadel.tasks.foundationdb_dr_tasks._step_reconfigure_source_as_replica", step6),
    ):
        await _run_dr_workflow(2)

    step1.assert_not_awaited()
    step2.assert_not_awaited()
    step3.assert_awaited_once()
    step4.assert_awaited_once()
    step5.assert_awaited_once()
    step6.assert_awaited_once()
    assert state.extra_data["dr_state"]["status"] == "completed"


@pytest.mark.asyncio
async def test_fdb_dr_lock_prevents_duplicate_execution():
    """If distributed Redis lock is already held, task execution exits as a no-op."""
    run_mock = AsyncMock()
    with (
        patch("citadel.tasks.foundationdb_dr_tasks.acquire_task_lock", new=AsyncMock(return_value=False)),
        patch("citadel.tasks.foundationdb_dr_tasks._run_dr_workflow", run_mock),
    ):
        await _execute_foundationdb_dr_async(42)
    run_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_fdb_recovery_handles_reconcile_locked_and_stale():
    """Recovery finalizes all-completed rows, skips locked rows, and re-dispatches stale unlocked rows."""
    stale_ts = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()

    done_dr = _build_promote_dr_state(source_id=1)
    for s in done_dr["steps"]:
        s["status"] = "completed"
    done_state = FoundationDBPlatformState(id=1, platform_id=10, active=True, status="online", extra_data={"dr_state": done_dr})

    locked_dr = _build_promote_dr_state(source_id=1)
    locked_dr["updated_at"] = stale_ts
    locked_state = FoundationDBPlatformState(id=2, platform_id=20, active=True, status="online", extra_data={"dr_state": locked_dr})

    stale_dr = _build_promote_dr_state(source_id=1)
    stale_dr["updated_at"] = stale_ts
    stale_state = FoundationDBPlatformState(id=3, platform_id=30, active=True, status="online", extra_data={"dr_state": stale_dr})

    session = MagicMock()
    exec_result = MagicMock()
    exec_result.all = MagicMock(return_value=[done_state, locked_state, stale_state])
    session.exec = AsyncMock(return_value=exec_result)
    session.get = AsyncMock(return_value=None)
    session.commit = AsyncMock()

    async def _is_locked(key):
        return key == "foundationdb_dr:20"

    with (
        patch("citadel.tasks.foundationdb_dr_tasks.get_engine", return_value=MagicMock()),
        patch("citadel.tasks.foundationdb_dr_tasks.AsyncSession", return_value=_make_session_cm(session)),
        patch("citadel.tasks.foundationdb_dr_tasks.is_task_locked", side_effect=_is_locked),
        patch("citadel.tasks.foundationdb_dr_tasks.execute_foundationdb_dr_task.delay") as mock_delay,
    ):
        await _recover_stuck_foundationdb_dr_tasks(stale_seconds=60)

    assert done_state.extra_data["dr_state"]["status"] == "completed"
    mock_delay.assert_called_once_with(30)


@pytest.mark.asyncio
async def test_fdb_step_repoint_dependent_doris():
    """Test repoint_dependent_doris respects flag, skips already-repointed clusters, and fails on missing instance."""
    promoted = FoundationDBPlatform(id=5, name="fdb-dr", title="FDB DR", project_id=1, is_replica=False)
    doris = DorisDisaggregatedPlatform(
        id=15,
        name="doris-main",
        title="Doris Main",
        project_id=1,
        platform_fdb_id=2,
        s3_storage_id=1,
        s3_location="s3://b/d",
        cloud_instance_id="1778483962",
    )
    doris_state = DorisDisaggregatedPlatformState(platform_id=15, active=True, status="online")

    svc = MagicMock()
    svc.request = MagicMock()
    svc.session = MagicMock()
    mock_exec = MagicMock()
    mock_exec.all.return_value = [(doris, doris_state)]
    svc.session.exec = AsyncMock(return_value=mock_exec)
    svc.session.commit = AsyncMock()

    mock_doris_svc = MagicMock()
    mock_doris_svc.switch_fdb = AsyncMock(return_value={"status": "success"})

    # 1. Disabled via repoint_dependents=False
    dr_disabled = _build_promote_dr_state(source_id=2, repoint_dependents=False)
    progress = AsyncMock()
    with patch("citadel.tasks.foundationdb_dr_tasks.DorisDisaggregatedPlatformService", return_value=mock_doris_svc):
        await _step_repoint_dependent_doris(svc, promoted, dr_disabled, on_progress=progress)
    mock_doris_svc.switch_fdb.assert_not_awaited()
    progress.assert_awaited_once()

    # 2. Missing cloud_instance_id in promoted FDB raises RuntimeError
    dr_enabled = _build_promote_dr_state(source_id=2, repoint_dependents=True)
    svc.check_doris_instance_exists = AsyncMock(
        return_value={"exists": False, "locked": False, "available": True, "instances": ["999"], "error": None}
    )
    with patch("citadel.tasks.foundationdb_dr_tasks.DorisDisaggregatedPlatformService", return_value=mock_doris_svc):
        with pytest.raises(RuntimeError, match="1778483962"):
            await _step_repoint_dependent_doris(svc, promoted, dr_enabled)
    mock_doris_svc.switch_fdb.assert_not_awaited()

    # 3. Happy path repoints and records in context
    svc.check_doris_instance_exists = AsyncMock(
        return_value={"exists": True, "locked": False, "available": True, "instances": ["1778483962"], "error": None}
    )
    with patch("citadel.tasks.foundationdb_dr_tasks.DorisDisaggregatedPlatformService", return_value=mock_doris_svc):
        await _step_repoint_dependent_doris(svc, promoted, dr_enabled)
    mock_doris_svc.switch_fdb.assert_awaited_once()
    assert len(dr_enabled["context"]["repointed_doris"]) == 1
    assert dr_enabled["context"]["repointed_doris"][0]["id"] == 15

    # 4. Retry skips already-repointed cluster (idempotent)
    mock_doris_svc.switch_fdb.reset_mock()
    with patch("citadel.tasks.foundationdb_dr_tasks.DorisDisaggregatedPlatformService", return_value=mock_doris_svc):
        await _step_repoint_dependent_doris(svc, promoted, dr_enabled)
    mock_doris_svc.switch_fdb.assert_not_awaited()
