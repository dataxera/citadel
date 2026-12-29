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


def test_nifi_platform_hides_and_redacts_sensitive_props_key():
    """sensitive_props_key is internal-only: hidden from forms and redacted in API responses."""
    from citadel.platform_service.nifi.service import NifiPlatformService

    assert "sensitive_props_key" in NifiPlatformService.hidden_fields()
    assert "sensitive_props_key" in NifiPlatformService.redacted_fields()


def test_nifi_platform_create_generates_encrypted_sensitive_props_key():
    """New NiFi clusters auto-generate a unique Fernet-encrypted sensitive_props_key."""
    from unittest.mock import patch
    from citadel.platform_service.nifi.model import NifiPlatform
    from citadel.platform_service.nifi.service import NifiPlatformService

    svc = NifiPlatformService(MagicMock(), MagicMock())
    m1 = NifiPlatform(name="nifi-a", title="NiFi A", project_id=1)
    m2 = NifiPlatform(name="nifi-b", title="NiFi B", project_id=1)

    with patch(
        "citadel.platform_service.nifi.service.PlatformService.create",
        new=AsyncMock(side_effect=lambda x: x),
    ), patch(
        "citadel.platform_service.nifi.service.encrypt_password",
        side_effect=lambda raw: f"enc:{raw}",
    ):
        c1 = asyncio.run(svc.create(m1))
        c2 = asyncio.run(svc.create(m2))

    assert c1.sensitive_props_key and c1.sensitive_props_key.startswith("enc:")
    assert c2.sensitive_props_key and c2.sensitive_props_key.startswith("enc:")
    assert c1.sensitive_props_key != c2.sensitive_props_key
