# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.celery_app import build_beat_schedule
from citadel.config import Settings
from citadel.tasks.k8s_cluster_status import poll_all_k8s_clusters, poll_k8s_cluster_status
from citadel.tasks.platform_status import poll_all_platforms, poll_platform_status


def test_background_poller_enabled_by_default():
    """Background polling beat tasks are enabled every 30s by default."""
    cfg = Settings()
    assert cfg.enable_background_poller is True
    assert cfg.background_poller_interval == 30

    schedule = build_beat_schedule(cfg)
    assert schedule["background-poll-all-platforms"] == {
        "task": "citadel.tasks.platform_status.poll_all_platforms",
        "schedule": 30.0,
        "options": {"expires": 60, "retry": False},
    }
    assert schedule["background-poll-all-k8s-clusters"] == {
        "task": "citadel.tasks.k8s_cluster_status.poll_all_k8s_clusters",
        "schedule": 30.0,
        "options": {"expires": 60, "retry": False},
    }


def test_background_poller_can_be_disabled():
    """Setting enable_background_poller=False omits background polling beat tasks."""
    cfg = Settings(enable_background_poller=False)
    schedule = build_beat_schedule(cfg)

    assert "background-poll-all-platforms" not in schedule
    assert "background-poll-all-k8s-clusters" not in schedule


def test_background_poller_custom_interval():
    """background_poller_interval overrides the default 30-second schedule."""
    cfg = Settings(enable_background_poller=True, background_poller_interval=15)
    schedule = build_beat_schedule(cfg)

    assert schedule["background-poll-all-platforms"]["schedule"] == 15.0
    assert schedule["background-poll-all-k8s-clusters"]["schedule"] == 15.0


def test_poller_tasks_do_not_retry_or_requeue():
    """Poller tasks must not retry on failure or requeue if a worker is lost."""
    for task in (
        poll_all_platforms,
        poll_platform_status,
        poll_all_k8s_clusters,
        poll_k8s_cluster_status,
    ):
        assert task.max_retries == 0
        assert task.acks_late is False
        assert task.reject_on_worker_lost is False
        assert task.ignore_result is True
