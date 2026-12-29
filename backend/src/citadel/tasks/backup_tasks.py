# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Celery background tasks for syncing backup repository records."""

from datetime import datetime, timezone
import logging

from croniter import croniter
from sqlmodel import select
from starlette.requests import Request

from citadel.backup_service.doris.model import DorisBackupRepository
from citadel.backup_service.doris.service import DorisBackupService
from citadel.backup_service.nifi.model import NifiBackupRepository, NifiBackupSchedule
from citadel.backup_service.nifi.service import NifiBackupService
from citadel.backup_service.pgsql.model import PgSqlBackupRepository
from citadel.backup_service.pgsql.service import PgSqlBackupService
from citadel.celery_app import app
from citadel.fw.model import AsyncSession, get_engine, ts_now
from citadel.tasks.base import run_async
from citadel.tasks.resiliency import acquire_task_lock, release_task_lock

logger = logging.getLogger(__name__)


def _make_bg_request() -> Request:
    """Create a minimal Starlette Request for instantiating services inside Celery."""
    return Request({"type": "http", "headers": []})


async def _sync_pgsql_repo(repo_id: int) -> dict:
    """Sync CNPG Backup CRs for a single PostgreSQL backup repository."""
    lock_key = f"backup_sync:pgsql:{repo_id}"
    acquired = await acquire_task_lock(lock_key, ttl=300)
    if not acquired:
        return {"status": "skipped", "reason": "locked"}
    try:
        async with AsyncSession(get_engine()) as session:
            svc = PgSqlBackupService(_make_bg_request(), session)
            repo = await session.get(PgSqlBackupRepository, repo_id)
            if not repo:
                return {"status": "missing"}
            result = await svc.sync_backups(repo)
            await session.commit()
            return result
    finally:
        await release_task_lock(lock_key)


async def _sync_doris_repo(repo_id: int) -> dict:
    """Sync S3 manifests for a single Apache Doris backup repository."""
    lock_key = f"backup_sync:doris:{repo_id}"
    acquired = await acquire_task_lock(lock_key, ttl=300)
    if not acquired:
        return {"status": "skipped", "reason": "locked"}
    try:
        async with AsyncSession(get_engine()) as session:
            svc = DorisBackupService(_make_bg_request(), session)
            repo = await session.get(DorisBackupRepository, repo_id)
            if not repo:
                return {"status": "missing"}
            result = await svc.sync_backups(repo)
            await session.commit()
            return result
    finally:
        await release_task_lock(lock_key)


async def _sync_nifi_repo(repo_id: int) -> dict:
    """Sync S3 manifests for a single Apache NiFi backup repository."""
    lock_key = f"backup_sync:nifi:{repo_id}"
    acquired = await acquire_task_lock(lock_key, ttl=300)
    if not acquired:
        return {"status": "skipped", "reason": "locked"}
    try:
        async with AsyncSession(get_engine()) as session:
            svc = NifiBackupService(_make_bg_request(), session)
            repo = await session.get(NifiBackupRepository, repo_id)
            if not repo:
                return {"status": "missing"}
            result = await svc.sync_backups(repo)
            await session.commit()
            return result
    finally:
        await release_task_lock(lock_key)


async def _sync_all_repositories() -> dict:
    """Iterate through all PostgreSQL, Doris, and NiFi backup repositories and sync records."""
    pgsql_results = {}
    doris_results = {}
    nifi_results = {}
    async with AsyncSession(get_engine()) as session:
        pg_ids = list((await session.exec(select(PgSqlBackupRepository.id))).all())
        dr_ids = list((await session.exec(select(DorisBackupRepository.id))).all())
        nf_ids = list((await session.exec(select(NifiBackupRepository.id))).all())

    for repo_id in pg_ids:
        try:
            pgsql_results[repo_id] = await _sync_pgsql_repo(repo_id)
        except Exception as exc:
            logger.warning("Failed to sync PgSQL backup repo %s: %s", repo_id, exc)
            pgsql_results[repo_id] = {"status": "error", "error": str(exc)}

    for repo_id in dr_ids:
        try:
            doris_results[repo_id] = await _sync_doris_repo(repo_id)
        except Exception as exc:
            logger.warning("Failed to sync Doris backup repo %s: %s", repo_id, exc)
            doris_results[repo_id] = {"status": "error", "error": str(exc)}

    for repo_id in nf_ids:
        try:
            nifi_results[repo_id] = await _sync_nifi_repo(repo_id)
        except Exception as exc:
            logger.warning("Failed to sync NiFi backup repo %s: %s", repo_id, exc)
            nifi_results[repo_id] = {"status": "error", "error": str(exc)}

    return {"pgsql": pgsql_results, "doris": doris_results, "nifi": nifi_results}


@app.task(name="citadel.tasks.backup_tasks.sync_nifi_backup_repository_task")
def sync_nifi_backup_repository_task(repo_id: int) -> dict:
    """Celery task to sync a single Apache NiFi backup repository."""
    return run_async(_sync_nifi_repo(repo_id))


async def _run_due_nifi_schedules() -> dict:
    """Evaluate enabled NiFi file backup schedules and execute any that are due."""
    now_utc = datetime.now(tz=timezone.utc)
    executed: dict[int, str] = {}
    async with AsyncSession(get_engine()) as session:
        stmt = select(NifiBackupSchedule).where(NifiBackupSchedule.enabled == True)  # noqa: E712
        schedules = list((await session.exec(stmt)).all())
        due_ids: list[int] = []
        for sched in schedules:
            if not sched.platform_id:
                continue
            base_dt = sched.last_run_at or sched.created or now_utc
            if base_dt.tzinfo is None:
                base_dt = base_dt.replace(tzinfo=timezone.utc)
            try:
                next_run = croniter(sched.schedule, base_dt).get_next(datetime)
            except Exception:
                continue
            if next_run.tzinfo is None:
                next_run = next_run.replace(tzinfo=timezone.utc)
            if next_run <= now_utc:
                due_ids.append(sched.id)

    for sched_id in due_ids:
        lock_key = f"nifi_backup_sched:{sched_id}"
        acquired = await acquire_task_lock(lock_key, ttl=300)
        if not acquired:
            continue
        try:
            async with AsyncSession(get_engine()) as session:
                sched = await session.get(NifiBackupSchedule, sched_id)
                if not sched or not sched.enabled or not sched.platform_id:
                    continue
                repo = await session.get(NifiBackupRepository, sched.repository_id)
                if not repo:
                    continue
                svc = NifiBackupService(_make_bg_request(), session)
                rec = await svc.trigger_backup(
                    repo,
                    platform_id=sched.platform_id,
                    include_state=bool(sched.include_referenced_services),
                    trigger_type="scheduled",
                    retention_policy=sched.retention_policy or repo.retention_policy,
                )
                sched.last_run_at = ts_now()
                sched.last_status = rec.status
                session.add(sched)
                await session.commit()
                executed[sched_id] = rec.status
        except Exception as exc:
            logger.warning("Failed to run scheduled NiFi backup %s: %s", sched_id, exc)
            executed[sched_id] = f"error: {exc}"
        finally:
            await release_task_lock(lock_key)

    return {"executed": executed}


@app.task(name="citadel.tasks.backup_tasks.check_nifi_backup_schedules_task")
def check_nifi_backup_schedules_task() -> dict:
    """Periodic Celery task executing due NiFi file backup schedules."""
    return run_async(_run_due_nifi_schedules())


@app.task(name="citadel.tasks.backup_tasks.sync_pgsql_backup_repository_task")
def sync_pgsql_backup_repository_task(repo_id: int) -> dict:
    """Celery task to sync a single PostgreSQL backup repository."""
    return run_async(_sync_pgsql_repo(repo_id))


@app.task(name="citadel.tasks.backup_tasks.sync_doris_backup_repository_task")
def sync_doris_backup_repository_task(repo_id: int) -> dict:
    """Celery task to sync a single Apache Doris backup repository."""
    return run_async(_sync_doris_repo(repo_id))


async def _sync_doris_ddl_repo(repo_id: int) -> dict:
    """Sync S3 DDL & Metadata backup manifests for a single Doris backup repository."""
    lock_key = f"backup_sync:doris_ddl:{repo_id}"
    acquired = await acquire_task_lock(lock_key, ttl=300)
    if not acquired:
        return {"status": "skipped", "reason": "locked"}
    try:
        async with AsyncSession(get_engine()) as session:
            svc = DorisBackupService(_make_bg_request(), session)
            repo = await session.get(DorisBackupRepository, repo_id)
            if not repo:
                return {"status": "missing"}
            result = await svc.sync_ddl_backups(repo)
            await session.commit()
            return result
    finally:
        await release_task_lock(lock_key)


async def _sync_doris_export_repo(repo_id: int) -> dict:
    """Sync S3 Parquet Export manifests for a single Doris backup repository."""
    lock_key = f"backup_sync:doris_export:{repo_id}"
    acquired = await acquire_task_lock(lock_key, ttl=300)
    if not acquired:
        return {"status": "skipped", "reason": "locked"}
    try:
        async with AsyncSession(get_engine()) as session:
            svc = DorisBackupService(_make_bg_request(), session)
            repo = await session.get(DorisBackupRepository, repo_id)
            if not repo:
                return {"status": "missing"}
            result = await svc.sync_export_backups(repo)
            await session.commit()
            return result
    finally:
        await release_task_lock(lock_key)


@app.task(name="citadel.tasks.backup_tasks.sync_doris_ddl_repository_task")
def sync_doris_ddl_repository_task(repo_id: int) -> dict:
    """Celery task to sync DDL & Metadata backup records for a Doris repository."""
    return run_async(_sync_doris_ddl_repo(repo_id))


@app.task(name="citadel.tasks.backup_tasks.sync_doris_export_repository_task")
def sync_doris_export_repository_task(repo_id: int) -> dict:
    """Celery task to sync Parquet export records for a Doris repository."""
    return run_async(_sync_doris_export_repo(repo_id))


@app.task(name="citadel.tasks.backup_tasks.sync_all_backup_repositories_task")
def sync_all_backup_repositories_task() -> dict:
    """Periodic Celery task to synchronize all PostgreSQL and Doris backup repositories."""
    return run_async(_sync_all_repositories())
