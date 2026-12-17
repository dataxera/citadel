# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, MagicMock
import pytest

from citadel.tasks.tracker import (
    BackgroundTaskRun,
    create_task_run,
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
