# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from celery import Celery
from citadel.config import settings

app = Celery(
    "citadel",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "citadel.tasks.platform_status",
        "citadel.tasks.k8s_cluster_status",
        "citadel.tasks.project_tasks",
        "citadel.tasks.name_tracker",
        "citadel.tasks.platform_version",
        "citadel.tasks.system_update",
        "citadel.tasks.data_platform_tasks",
        "citadel.tasks.pgsql_dr_tasks",
        "citadel.tasks.kafka_dr_tasks",
        "citadel.tasks.foundationdb_dr_tasks",
        "citadel.tasks.doris_backup_tasks",
        "citadel.tasks.backup_tasks",
        "citadel.tasks.db_metadata_tasks",
    ],
)

def build_beat_schedule(app_settings) -> dict:
    """Build the Celery Beat schedule, optionally including background status polling."""
    schedule = {
        "scan-and-clean-names-daily": {
            "task": "citadel.tasks.name_tracker.scan_and_clean_names_task",
            "schedule": 86400.0,
        },
        "prune-expired-platform-versions-daily": {
            "task": "citadel.tasks.platform_version.prune_expired_platform_versions_task",
            "schedule": 86400.0,
        },
        "recover-stuck-k8s-sync-tasks": {
            "task": "citadel.tasks.k8s_cluster_status.recover_stuck_sync_tasks",
            "schedule": 60.0,
        },
        "recover-stuck-project-sync-tasks": {
            "task": "citadel.tasks.project_tasks.recover_stuck_project_sync_tasks",
            "schedule": 60.0,
        },
        "recover-stuck-data-platform-deploy-tasks": {
            "task": "citadel.tasks.data_platform_tasks.recover_stuck_data_platform_deploy_tasks",
            "schedule": 60.0,
        },
        "recover-stuck-pgsql-dr-tasks": {
            "task": "citadel.tasks.pgsql_dr_tasks.recover_stuck_pgsql_dr_tasks",
            "schedule": 60.0,
        },
        "recover-stuck-kafka-dr-tasks": {
            "task": "citadel.tasks.kafka_dr_tasks.recover_stuck_kafka_dr_tasks",
            "schedule": 60.0,
        },
        "recover-stuck-foundationdb-dr-tasks": {
            "task": "citadel.tasks.foundationdb_dr_tasks.recover_stuck_foundationdb_dr_tasks",
            "schedule": 60.0,
        },
        "recover-stuck-doris-restore-tasks": {
            "task": "citadel.tasks.doris_backup_tasks.recover_stuck_doris_restore_tasks",
            "schedule": 60.0,
        },
        "sync-all-backup-repositories": {
            "task": "citadel.tasks.backup_tasks.sync_all_backup_repositories_task",
            "schedule": 300.0,
            "options": {"expires": 240, "retry": False},
        },
        "check-nifi-backup-schedules": {
            "task": "citadel.tasks.backup_tasks.check_nifi_backup_schedules_task",
            "schedule": 60.0,
            "options": {"expires": 55, "retry": False},
        },
        "sync-all-active-db-metadata-hourly": {
            "task": "citadel.tasks.db_metadata_tasks.sync_all_active_db_metadata_task",
            "schedule": 3600.0,
            "options": {"expires": 1800, "retry": False},
        },
        "check-for-citadel-updates": {
            "task": "citadel.tasks.system_update.check_for_updates_task",
            "schedule": 3600.0,
            "options": {"expires": 1800, "retry": False},
        },
    }
    if app_settings.enable_background_poller:
        interval = float(app_settings.background_poller_interval)
        poller_options = {"expires": 60, "retry": False}
        schedule["background-poll-all-platforms"] = {
            "task": "citadel.tasks.platform_status.poll_all_platforms",
            "schedule": interval,
            "options": poller_options,
        }
        schedule["background-poll-all-k8s-clusters"] = {
            "task": "citadel.tasks.k8s_cluster_status.poll_all_k8s_clusters",
            "schedule": interval,
            "options": poller_options,
        }
    return schedule


app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone=settings.timezone,
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    beat_schedule=build_beat_schedule(settings),
)

from celery.signals import celeryd_init, beat_init, worker_process_init, worker_ready
from citadel.crypto import _get_fernet_instance
from citadel.fw.model import clear_engine


@celeryd_init.connect
def check_fernet_on_worker_init(**kwargs):
    """Verify Fernet encryption key on worker initialization."""
    _get_fernet_instance()


@beat_init.connect
def check_fernet_on_beat_init(**kwargs):
    """Verify Fernet encryption key on beat scheduler initialization."""
    _get_fernet_instance()


@worker_process_init.connect
def clear_engine_on_worker_process_init(**kwargs):
    """Clear database async engine upon worker process fork to prevent shared connection pool corruption."""
    clear_engine()


@worker_ready.connect
def recover_stuck_tasks_on_worker_ready(**kwargs):
    """Trigger immediate recovery of interrupted background sync tasks when a worker boots."""
    try:
        app.send_task(
            "citadel.tasks.k8s_cluster_status.recover_stuck_sync_tasks",
            kwargs={"stale_seconds": 0},
        )
        app.send_task(
            "citadel.tasks.project_tasks.recover_stuck_project_sync_tasks",
            kwargs={"stale_seconds": 0},
        )
        app.send_task(
            "citadel.tasks.data_platform_tasks.recover_stuck_data_platform_deploy_tasks",
            kwargs={"stale_seconds": 0},
        )
        app.send_task(
            "citadel.tasks.pgsql_dr_tasks.recover_stuck_pgsql_dr_tasks",
            kwargs={"stale_seconds": 0},
        )
        app.send_task(
            "citadel.tasks.kafka_dr_tasks.recover_stuck_kafka_dr_tasks",
            kwargs={"stale_seconds": 0},
        )
        app.send_task(
            "citadel.tasks.foundationdb_dr_tasks.recover_stuck_foundationdb_dr_tasks",
            kwargs={"stale_seconds": 0},
        )
        app.send_task(
            "citadel.tasks.doris_backup_tasks.recover_stuck_doris_restore_tasks",
            kwargs={"stale_seconds": 0},
        )
    except Exception:
        pass


if __name__ == "__main__":
    app.start()
