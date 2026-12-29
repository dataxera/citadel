# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from unittest.mock import AsyncMock, MagicMock

from pydantic import ValidationError
import pytest

from citadel.backup_service.nifi.model import (
    NifiBackupRecord,
    NifiBackupRepository,
    NifiBackupSchedule,
)
from citadel.backup_service.nifi.service import (
    NifiBackupService,
    _normalize_manifest_status,
)


def test_nifi_backup_models_and_validation():
    """NiFi backup repository and schedule enforce S3 URI, retention duration, and cron format."""
    repo = NifiBackupRepository.model_validate(
        {
            "name": "nifi-repo-1",
            "title": "NiFi Repo 1",
            "s3_storage_id": 1,
            "backup_destination": "s3://nifi-backups/prod/",
            "retention_policy": "30d",
        }
    )
    assert repo.backup_destination == "s3://nifi-backups/prod"
    assert repo.retention_policy == "30d"

    with pytest.raises(ValidationError):
        NifiBackupRepository.model_validate(
            {
                "name": "bad-ret",
                "title": "Bad Retention",
                "s3_storage_id": 1,
                "backup_destination": "s3://nifi-backups/prod",
                "retention_policy": "0d",
            }
        )

    sched = NifiBackupSchedule(
        repository_id=1,
        platform_id=3,
        name="daily-flow",
        schedule="0 2 * * *",
        retention_policy="7d",
    )
    assert sched.enabled is True
    assert sched.retention_policy == "7d"

    with pytest.raises(ValidationError):
        NifiBackupSchedule.model_validate(
            {
                "repository_id": 1,
                "platform_id": 3,
                "name": "bad-cron",
                "schedule": "not a cron",
            }
        )


def test_normalize_manifest_status():
    """Manifest status mapping normalizes to BackupRecordBase status literals."""
    assert _normalize_manifest_status("completed") == "completed"
    assert _normalize_manifest_status("success") == "completed"
    assert _normalize_manifest_status("in_progress") == "running"
    assert _normalize_manifest_status("error") == "failed"
    assert _normalize_manifest_status(None) == "pending"


def test_nifi_backup_widgets_use_s3_location():
    """Repository widgets reuse s3-location with merged s3_storage_id and retention policy."""
    widgets = NifiBackupService.widgets()
    assert widgets["backup_destination"]["type"] == "s3-location"
    assert widgets["backup_destination"]["merged_fields"] == ["s3_storage_id"]
    assert "retention_policy" in widgets


def test_trigger_restore_rejects_non_completed_record():
    """trigger_restore refuses to restore records that are not in completed status."""
    repo = NifiBackupRepository(
        id=1, name="nifi-repo", s3_storage_id=1, backup_destination="s3://b/p"
    )
    rec = NifiBackupRecord(
        id=10,
        repository_id=1,
        backup_identifier="bkp-pending",
        source_cluster_name="nifi-a",
        status="pending",
    )
    session = MagicMock()
    session.get = AsyncMock(return_value=rec)
    svc = NifiBackupService(MagicMock(), session)

    with pytest.raises(ValueError, match="Only completed backup snapshots"):
        asyncio.run(svc.trigger_restore(repo, record_id=10, target_nifi_id=5))
