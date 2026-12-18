# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, MagicMock
import pytest

from citadel.tasks.tracker import (
    BackgroundTaskRun,
    create_task_run,
    list_task_runs,
    normalize_tasks_dict_to_steps,
    sync_task_run,
)


def test_normalize_tasks_dict_to_steps():
    """Converts dict-keyed sync_state['tasks'] into a normalized list of step dicts."""
    tasks = {
        "argocd": {"status": "completed", "message": "Synced", "attempts": 1},
        "cert_manager": {"status": "failed", "error": "Timeout", "attempts": 2},
    }
    steps = normalize_tasks_dict_to_steps(tasks)
    assert len(steps) == 2
    assert steps[0]["key"] == "argocd"
    assert steps[0]["label"] == "Argocd"
    assert steps[0]["status"] == "completed"
    assert steps[0]["message"] == "Synced"
    assert steps[1]["key"] == "cert_manager"
    assert steps[1]["status"] == "failed"
    assert steps[1]["message"] == "Timeout"


@pytest.mark.asyncio
async def test_create_and_sync_task_run():
    """Verify create_task_run and sync_task_run persist and update BackgroundTaskRun."""
    session = MagicMock()
    session.add = MagicMock()
    session.flush = AsyncMock()

    run = await create_task_run(
        session,
        task_type="k8s_cluster_sync",
        resource_type="k8s_cluster",
        resource_id=5,
        resource_name="prod-k8s",
        operation="sync_core_integrations",
        tasks_dict={"argocd": {"status": "pending"}},
        triggered_by="admin@example.com",
    )
    run.id = 12
    session.add.assert_called_once()
    session.flush.assert_awaited_once()
    assert run.task_type == "k8s_cluster_sync"
    assert run.status == "in_progress"
    assert len(run.steps) == 1

    session.get = AsyncMock(return_value=run)
    await sync_task_run(
        session,
        12,
        status="completed",
        tasks_dict={"argocd": {"status": "completed", "message": "Done"}},
    )
    assert run.status == "completed"
    assert run.steps[0]["status"] == "completed"
    assert run.completed_at is not None


@pytest.mark.asyncio
async def test_list_task_runs_enriches_pgsql_failover_names():
    """Verify list_task_runs backfills source/target cluster, project, and k8s metadata."""
    run = BackgroundTaskRun(
        id=7,
        task_type="pgsql_failover",
        resource_type="pgsql",
        resource_id=2,
        related_resource_type="pgsql",
        related_resource_id=1,
        resource_name="pg-dr",
        operation="promote",
        status="completed",
        steps=[],
        context={"source_id": 1},
    )

    runs_result = MagicMock()
    runs_result.all.return_value = [run]
    pgsql_result = MagicMock()
    pgsql_result.all.return_value = [
        (1, "pg-primary", "Primary DB", 10),
        (2, "pg-dr", "DR Standby", 20),
    ]
    project_result = MagicMock()
    project_result.all.return_value = [
        (10, "prod", "Production", 100),
        (20, "dr", "Disaster Recovery", 200),
    ]
    k8s_result = MagicMock()
    k8s_result.all.return_value = [
        (100, "k8s-a", "Cluster A"),
        (200, "k8s-b", "Cluster B"),
    ]

    session = MagicMock()
    session.exec = AsyncMock(
        side_effect=[runs_result, pgsql_result, project_result, k8s_result]
    )

    items = await list_task_runs(
        session, task_type="pgsql_failover", resource_type="pgsql", resource_id=2
    )
    assert len(items) == 1
    ctx = items[0]["context"]
    assert ctx["source_name"] == "pg-primary"
    assert ctx["target_name"] == "pg-dr"
    assert ctx["source_cluster"] == {
        "id": 1,
        "name": "pg-primary",
        "title": "Primary DB",
        "project_id": 10,
        "project_name": "prod",
        "project_title": "Production",
        "k8s_cluster_id": 100,
        "k8s_cluster_name": "k8s-a",
        "k8s_cluster_title": "Cluster A",
    }
    assert ctx["target_cluster"] == {
        "id": 2,
        "name": "pg-dr",
        "title": "DR Standby",
        "project_id": 20,
        "project_name": "dr",
        "project_title": "Disaster Recovery",
        "k8s_cluster_id": 200,
        "k8s_cluster_name": "k8s-b",
        "k8s_cluster_title": "Cluster B",
    }
