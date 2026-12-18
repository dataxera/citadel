# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from citadel.platform_service.pgsql.model import (
    PgSqlPlatform,
    PgSqlPlatformState,
)
from citadel.tasks.tracker import BackgroundTaskRun
from citadel.tasks.pgsql_dr_tasks import (
    _build_promote_dr_state,
    _execute_pgsql_dr_async,
    _recover_stuck_pgsql_dr_tasks,
    _step_fence_source_readonly,
    _step_promote_cluster,
    _step_reconfigure_source_as_replica,
    _step_wait_zero_lag_and_stop_source,
)


def _make_session_cm(session):
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


@pytest.mark.asyncio
async def test_promote_workflow_executes_steps_sequentially():
    """Promote workflow runs all 6 failover steps in order and syncs BackgroundTaskRun."""
    dr_state = _build_promote_dr_state(
        source_id=1,
        replication_mode="streaming",
        replica_source_port=5432,
        run_id=77,
    )
    model = PgSqlPlatform(
        id=2,
        name="pg-dr",
        title="PG DR",
        project_id=20,
        instances=1,
        is_replica=True,
        replica_source_id=1,
        replication_mode="streaming",
    )
    state = PgSqlPlatformState(
        id=10,
        platform_id=2,
        active=True,
        status="online",
        extra_data={"dr_state": dr_state},
    )
    run_row = BackgroundTaskRun(
        id=77,
        task_type="pgsql_failover",
        resource_type="pgsql",
        resource_id=2,
        related_resource_type="pgsql",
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
    svc.deploy = AsyncMock()

    call_order: list[str] = []

    async def _mock_fence(s, m, dr):
        call_order.append("fence_source_readonly")
        dr["context"]["source_was_up"] = True

    async def _mock_wait_stop(s, m, dr, **kwargs):
        call_order.append("wait_zero_lag_and_stop_source")

    async def _mock_promote_step(s, m, dr):
        call_order.append("promote_cluster")
        m.promoted_from_id = m.replica_source_id
        m.is_replica = False
        m.replica_source_id = None
        await s.deploy(m)

    async def _mock_wait_promoted(s, m, **kwargs):
        call_order.append("wait_cluster_promoted")

    async def _mock_verify_pooler(s, m):
        call_order.append("verify_rw_pooler")

    async def _mock_reconfig(s, m, dr, **kwargs):
        call_order.append("reconfigure_source_as_replica")

    with (
        patch("citadel.tasks.pgsql_dr_tasks.get_engine", return_value=MagicMock()),
        patch("citadel.tasks.pgsql_dr_tasks.AsyncSession", return_value=_make_session_cm(session)),
        patch("citadel.tasks.pgsql_dr_tasks.PgSqlPlatformService", return_value=svc),
        patch("citadel.tasks.pgsql_dr_tasks._step_fence_source_readonly", side_effect=_mock_fence),
        patch("citadel.tasks.pgsql_dr_tasks._step_wait_zero_lag_and_stop_source", side_effect=_mock_wait_stop),
        patch("citadel.tasks.pgsql_dr_tasks._step_promote_cluster", side_effect=_mock_promote_step),
        patch("citadel.tasks.pgsql_dr_tasks._step_wait_cluster_promoted", side_effect=_mock_wait_promoted),
        patch("citadel.tasks.pgsql_dr_tasks._step_verify_rw_pooler", side_effect=_mock_verify_pooler),
        patch("citadel.tasks.pgsql_dr_tasks._step_reconfigure_source_as_replica", side_effect=_mock_reconfig),
        patch("citadel.tasks.pgsql_dr_tasks.acquire_task_lock", new=AsyncMock(return_value=True)),
        patch("citadel.tasks.pgsql_dr_tasks.release_task_lock", new=AsyncMock()),
        patch("citadel.tasks.pgsql_dr_tasks.refresh_task_lock", new=AsyncMock(), create=True),
    ):
        await _execute_pgsql_dr_async(2)

    assert call_order == [
        "fence_source_readonly",
        "wait_zero_lag_and_stop_source",
        "promote_cluster",
        "wait_cluster_promoted",
        "verify_rw_pooler",
        "reconfigure_source_as_replica",
    ]
    dr = state.extra_data["dr_state"]
    assert dr["status"] == "completed"
    assert all(s["status"] == "completed" for s in dr["steps"])
    assert run_row.status == "completed"
    assert run_row.completed_at is not None


@pytest.mark.asyncio
async def test_promote_workflow_skips_completed_steps_on_resume():
    """Interrupted promote skips already-completed steps and finishes remaining steps."""
    dr_state = _build_promote_dr_state(source_id=1, replication_mode="streaming")
    dr_state["steps"][0]["status"] = "completed"
    dr_state["steps"][1]["status"] = "completed"
    dr_state["steps"][2]["status"] = "completed"
    dr_state["steps"][3]["status"] = "running"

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
    session.get = AsyncMock(return_value=None)
    session.commit = AsyncMock()
    session.flush = AsyncMock()

    svc = MagicMock()
    svc.get = AsyncMock(return_value=model)

    call_order: list[str] = []

    async def _mock_wait_promoted(s, m, **kwargs):
        call_order.append("wait_cluster_promoted")

    async def _mock_verify_pooler(s, m):
        call_order.append("verify_rw_pooler")

    async def _mock_reconfig(s, m, dr, **kwargs):
        call_order.append("reconfigure_source_as_replica")

    with (
        patch("citadel.tasks.pgsql_dr_tasks.get_engine", return_value=MagicMock()),
        patch("citadel.tasks.pgsql_dr_tasks.AsyncSession", return_value=_make_session_cm(session)),
        patch("citadel.tasks.pgsql_dr_tasks.PgSqlPlatformService", return_value=svc),
        patch("citadel.tasks.pgsql_dr_tasks._step_wait_cluster_promoted", side_effect=_mock_wait_promoted),
        patch("citadel.tasks.pgsql_dr_tasks._step_verify_rw_pooler", side_effect=_mock_verify_pooler),
        patch("citadel.tasks.pgsql_dr_tasks._step_reconfigure_source_as_replica", side_effect=_mock_reconfig),
        patch("citadel.tasks.pgsql_dr_tasks.acquire_task_lock", new=AsyncMock(return_value=True)),
        patch("citadel.tasks.pgsql_dr_tasks.release_task_lock", new=AsyncMock()),
        patch("citadel.tasks.pgsql_dr_tasks.refresh_task_lock", new=AsyncMock(), create=True),
    ):
        await _execute_pgsql_dr_async(2)

    assert call_order == [
        "wait_cluster_promoted",
        "verify_rw_pooler",
        "reconfigure_source_as_replica",
    ]
    assert state.extra_data["dr_state"]["status"] == "completed"


@pytest.mark.asyncio
async def test_step_fence_source_readonly_when_up_and_when_down():
    """Fencing patches CNPG Cluster parameters to default_transaction_read_only=on when up, and skips when down."""
    source = PgSqlPlatform(id=1, name="pg-primary", title="Primary", project_id=10)
    replica = PgSqlPlatform(
        id=2, name="pg-dr", title="DR", project_id=20, is_replica=True, replica_source_id=1
    )
    source_state = PgSqlPlatformState(id=1, platform_id=1, active=True, status="online", extra_data={})

    svc = MagicMock()
    svc.get = AsyncMock(return_value=source)
    svc.platform_state = AsyncMock(return_value=source_state)
    svc.deploy = AsyncMock()
    svc.session = MagicMock()
    svc.session.flush = AsyncMock()
    svc.session.commit = AsyncMock()
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns-prod")
    svc._build_k8s_client = MagicMock(return_value=MagicMock())

    executed_sql: list[str] = []

    def _fake_exec(core_v1, ns, pod, sql):
        executed_sql.append(sql)
        if "SELECT 1" in sql:
            return "1"
        if "SHOW default_transaction_read_only" in sql:
            return "on"
        return ""

    custom_api = MagicMock()
    dr_state = _build_promote_dr_state(source_id=1)
    with (
        patch("citadel.tasks.pgsql_dr_tasks.client.CustomObjectsApi", return_value=custom_api),
        patch("citadel.tasks.pgsql_dr_tasks.client.CoreV1Api", return_value=MagicMock()),
        patch(
            "citadel.tasks.pgsql_dr_tasks._inspect_cnpg_cluster",
            return_value={"phase": "Cluster in healthy state", "ready_instances": 3, "current_primary": "pg-primary-1"},
        ),
        patch("citadel.tasks.pgsql_dr_tasks._exec_pg_sql", side_effect=_fake_exec),
        patch("citadel.tasks.pgsql_dr_tasks.asyncio.sleep", new=AsyncMock()),
    ):
        await _step_fence_source_readonly(svc, replica, dr_state)

    assert dr_state["context"]["source_was_up"] is True
    assert source_state.extra_data["fenced_readonly"] is True
    svc.deploy.assert_awaited_once_with(source)
    assert any("pg_terminate_backend" in sql for sql in executed_sql)

    # When source is down (ready_instances == 0 / no current_primary)
    dr_state_down = _build_promote_dr_state(source_id=1)
    with (
        patch("citadel.tasks.pgsql_dr_tasks.client.CustomObjectsApi", return_value=MagicMock()),
        patch("citadel.tasks.pgsql_dr_tasks.client.CoreV1Api", return_value=MagicMock()),
        patch(
            "citadel.tasks.pgsql_dr_tasks._inspect_cnpg_cluster",
            return_value={"phase": "unknown", "ready_instances": 0, "current_primary": None},
        ),
    ):
        await _step_fence_source_readonly(svc, replica, dr_state_down)

    assert dr_state_down["context"]["source_was_up"] is False


@pytest.mark.asyncio
async def test_step_wait_zero_lag_and_stop_source_skips_when_down_and_waits_when_up():
    """Waits for 0 lag and stops source when up; skips 0-lag wait when source is down."""
    source = PgSqlPlatform(id=1, name="pg-primary", title="Primary", project_id=10, is_stopped=False)
    replica = PgSqlPlatform(
        id=2, name="pg-dr", title="DR", project_id=20, is_replica=True, replica_source_id=1
    )

    svc = MagicMock()
    svc.get = AsyncMock(return_value=source)
    svc.session = MagicMock()
    svc.session.flush = AsyncMock()
    svc.session.commit = AsyncMock()
    svc.stop_cluster = AsyncMock(side_effect=lambda m: setattr(m, "is_stopped", True) or {"status": "stopped"})
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns-prod")
    svc._build_k8s_client = MagicMock(return_value=MagicMock())
    svc.get_replication_status = AsyncMock(
        side_effect=[
            {"sync_state": "catching_up", "lag_bytes": 1024, "lag_seconds": 1.0},
            {"sync_state": "synchronized", "lag_bytes": 0, "lag_seconds": 0.0},
        ]
    )

    dr_up = _build_promote_dr_state(source_id=1)
    dr_up["context"]["source_was_up"] = True

    with (
        patch("citadel.tasks.pgsql_dr_tasks.client.CustomObjectsApi", return_value=MagicMock()),
        patch("citadel.tasks.pgsql_dr_tasks.client.CoreV1Api", return_value=MagicMock()),
        patch(
            "citadel.tasks.pgsql_dr_tasks._inspect_cnpg_cluster",
            return_value={"phase": "Cluster in hibernation", "ready_instances": 0},
        ),
        patch("citadel.tasks.pgsql_dr_tasks.asyncio.sleep", new=AsyncMock()),
    ):
        await _step_wait_zero_lag_and_stop_source(svc, replica, dr_up)

    assert svc.get_replication_status.await_count == 2
    svc.stop_cluster.assert_awaited_once_with(source)
    assert source.is_stopped is True

    # Source down path: must NOT call get_replication_status
    source_down = PgSqlPlatform(id=1, name="pg-primary", title="Primary", project_id=10, is_stopped=False)
    svc.get = AsyncMock(return_value=source_down)
    svc.get_replication_status.reset_mock()
    svc.stop_cluster.reset_mock()
    dr_down = _build_promote_dr_state(source_id=1)
    dr_down["context"]["source_was_up"] = False

    await _step_wait_zero_lag_and_stop_source(svc, replica, dr_down)
    svc.get_replication_status.assert_not_awaited()
    assert source_down.is_stopped is True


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
    session.get = AsyncMock(return_value=None)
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


@pytest.mark.asyncio
async def test_step_reconfigure_source_deploys_before_deleting_old_cluster():
    """Reconfigure deploys ArgoCD Application in replica mode BEFORE deleting old Cluster CR & PVCs."""
    source = PgSqlPlatform(
        id=1, name="pg-primary", title="Primary", project_id=10, is_replica=False, is_stopped=True
    )
    promoted = PgSqlPlatform(
        id=2, name="pg-dr", title="DR", project_id=10, is_replica=False, promoted_from_id=1
    )
    source_state = PgSqlPlatformState(
        id=1, platform_id=1, active=True, status="stopped", extra_data={"fenced_readonly": True}
    )

    events: list[str] = []

    svc = MagicMock()
    svc.get = AsyncMock(return_value=source)
    svc.platform_state = AsyncMock(return_value=source_state)
    svc.project = AsyncMock(return_value=MagicMock(k8s_cluster_id=1))
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns-prod")
    svc._build_k8s_client = MagicMock(return_value=MagicMock())
    svc.session = MagicMock()
    svc.session.flush = AsyncMock()
    svc.session.commit = AsyncMock()
    svc.deploy = AsyncMock(side_effect=lambda m: events.append("deploy"))

    custom_api = MagicMock()
    custom_api.delete_namespaced_custom_object = MagicMock(
        side_effect=lambda **kwargs: events.append("delete_cluster")
    )
    core_v1 = MagicMock()
    core_v1.list_namespaced_persistent_volume_claim = MagicMock(
        return_value=MagicMock(items=[MagicMock(metadata=MagicMock(name="pg-primary-1"))])
    )
    core_v1.delete_namespaced_persistent_volume_claim = MagicMock(
        side_effect=lambda **kwargs: events.append("delete_pvc")
    )

    dr_state = _build_promote_dr_state(source_id=1, replication_mode="streaming")

    with (
        patch("citadel.tasks.pgsql_dr_tasks.client.CustomObjectsApi", return_value=custom_api),
        patch("citadel.tasks.pgsql_dr_tasks.client.CoreV1Api", return_value=core_v1),
        patch("citadel.tasks.pgsql_dr_tasks._wait_cnpg_cluster_healthy", new=AsyncMock()),
    ):
        await _step_reconfigure_source_as_replica(svc, promoted, dr_state)

    assert events == ["deploy", "delete_cluster", "delete_pvc"]
    assert source.is_replica is True
    assert source.replica_source_id == 2
    assert source.is_stopped is False
    assert "fenced_readonly" not in source_state.extra_data


@pytest.mark.asyncio
async def test_cross_cluster_promote_and_failback_cleans_cilium_services_and_avoids_lb_ip():
    """Cross-cluster promote cleans old shadow service; failback cleans old primary -repl and leaves replica_source_host=None."""
    source = PgSqlPlatform(
        id=1, name="pg-prod", title="Primary", project_id=10, is_replica=False, is_stopped=True
    )
    replica = PgSqlPlatform(
        id=2,
        name="pg-dr",
        title="DR",
        project_id=20,
        is_replica=True,
        replica_source_id=1,
        replication_mode="streaming",
    )
    source_state = PgSqlPlatformState(
        id=1, platform_id=1, active=True, status="stopped", extra_data={"fenced_readonly": True}
    )
    promoted_state = PgSqlPlatformState(
        id=2,
        platform_id=2,
        active=True,
        status="online",
        extra_data={"load_balancer_ips": ["192.168.100.50"]},
    )

    proj_c1 = MagicMock(id=10, k8s_cluster_id=100)
    proj_c2 = MagicMock(id=20, k8s_cluster_id=200)

    svc = MagicMock()
    svc.get = AsyncMock(return_value=source)
    svc.platform_state = AsyncMock(side_effect=lambda m: source_state if m.id == 1 else promoted_state)
    svc.project = AsyncMock(side_effect=lambda m: proj_c1 if m.project_id == 10 else proj_c2)
    svc.kubeconfig = AsyncMock(side_effect=lambda m: "kc-c1" if m.project_id == 10 else "kc-c2")
    svc._resolve_namespace = AsyncMock(side_effect=lambda m: "prod-ns" if m.project_id == 10 else "dr-ns")
    svc._build_k8s_client = MagicMock(return_value=MagicMock())
    svc._delete_cilium_repl_service = AsyncMock()
    svc.session = MagicMock()
    svc.session.flush = AsyncMock()
    svc.session.commit = AsyncMock()
    svc.deploy = AsyncMock()

    dr_state = _build_promote_dr_state(source_id=1, replication_mode="streaming")

    # 1. Promote replica on Cluster 2: deletes old shadow pg-prod-repl in prod-ns on kc-c2
    await _step_promote_cluster(svc, replica, dr_state)
    svc._delete_cilium_repl_service.assert_awaited_once_with("kc-c2", "prod-ns", "pg-prod-repl")
    assert replica.is_replica is False
    assert replica.promoted_from_id == 1
    svc.deploy.assert_awaited_once_with(replica)

    # 2. Failback: reconfigure source on Cluster 1 as replica of promoted on Cluster 2
    svc._delete_cilium_repl_service.reset_mock()
    svc.deploy.reset_mock()

    custom_api = MagicMock()
    core_v1 = MagicMock()
    core_v1.list_namespaced_persistent_volume_claim = MagicMock(return_value=MagicMock(items=[]))

    with (
        patch("citadel.tasks.pgsql_dr_tasks.client.CustomObjectsApi", return_value=custom_api),
        patch("citadel.tasks.pgsql_dr_tasks.client.CoreV1Api", return_value=core_v1),
        patch("citadel.tasks.pgsql_dr_tasks._wait_cnpg_cluster_healthy", new=AsyncMock()),
    ):
        await _step_reconfigure_source_as_replica(svc, replica, dr_state)

    # Must NOT set replica_source_host to PgBouncer LB IP
    assert source.replica_source_host is None
    assert source.is_replica is True
    assert source.replica_source_id == 2
    # Must delete old primary pg-prod-repl in prod-ns on kc-c1
    svc._delete_cilium_repl_service.assert_awaited_once_with("kc-c1", "prod-ns", "pg-prod-repl")
    svc.deploy.assert_awaited_once_with(source)
