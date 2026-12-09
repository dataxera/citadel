# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.celery_app import app
from citadel.tasks.system_update import check_for_updates_task


def test_celery_beat_schedule_no_always_on_polling():
    """Verify that always-on status polling tasks are not in beat_schedule."""
    schedule = app.conf.beat_schedule

    assert "poll-all-platforms-15s" not in schedule
    assert "poll-all-k8s-clusters-15s" not in schedule
    assert "scan-and-clean-names-daily" in schedule


def test_system_update_check_schedule_and_task_options():
    """Verify system update check runs hourly, expires after 30 minutes, and is not retriable."""
    schedule = app.conf.beat_schedule

    assert schedule["check-for-citadel-updates"] == {
        "task": "citadel.tasks.system_update.check_for_updates_task",
        "schedule": 3600.0,
        "options": {"expires": 1800, "retry": False},
    }
    assert check_for_updates_task.max_retries == 0
    assert check_for_updates_task.acks_late is False
    assert check_for_updates_task.reject_on_worker_lost is False
