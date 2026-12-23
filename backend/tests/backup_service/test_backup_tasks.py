# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from citadel.tasks.backup_tasks import _sync_doris_repo, _sync_pgsql_repo


@pytest.mark.asyncio
async def test_sync_pgsql_repo_uses_async_lock_correctly():
    """_sync_pgsql_repo awaits acquire_task_lock(ttl=300) and release_task_lock(lock_key)."""
    mock_session = AsyncMock()
    mock_repo = MagicMock(id=7)
    mock_session.get = AsyncMock(return_value=mock_repo)
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)

    mock_svc = MagicMock()
    mock_svc.sync_backups = AsyncMock(return_value={"status": "synced", "created": 1, "updated": 0})

    with (
        patch("citadel.tasks.backup_tasks.acquire_task_lock", new=AsyncMock(return_value=True)) as mock_acq,
        patch("citadel.tasks.backup_tasks.release_task_lock", new=AsyncMock()) as mock_rel,
        patch("citadel.tasks.backup_tasks.AsyncSession", return_value=mock_session),
        patch("citadel.tasks.backup_tasks.get_engine", return_value=MagicMock()),
        patch("citadel.tasks.backup_tasks.PgSqlBackupService", return_value=mock_svc),
    ):
        res = await _sync_pgsql_repo(7)

    assert res == {"status": "synced", "created": 1, "updated": 0}
    mock_acq.assert_awaited_once_with("backup_sync:pgsql:7", ttl=300)
    mock_rel.assert_awaited_once_with("backup_sync:pgsql:7")
    mock_session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_doris_repo_skips_when_locked():
    """_sync_doris_repo returns skipped when lock cannot be acquired."""
    with (
        patch("citadel.tasks.backup_tasks.acquire_task_lock", new=AsyncMock(return_value=False)) as mock_acq,
        patch("citadel.tasks.backup_tasks.release_task_lock", new=AsyncMock()) as mock_rel,
    ):
        res = await _sync_doris_repo(3)

    assert res == {"status": "skipped", "reason": "locked"}
    mock_acq.assert_awaited_once_with("backup_sync:doris:3", ttl=300)
    mock_rel.assert_not_awaited()
