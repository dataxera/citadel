# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from pydantic import ValidationError

from citadel.backup_service.doris.backup_helpers import list_all_repo_s3_manifests
from citadel.backup_service.doris.model import (
    DorisBackupRecord,
    DorisBackupRepository,
    DorisBackupSchedule,
    validate_database_list,
    validate_retention_policy,
)
from citadel.backup_service.doris.service import (
    DorisBackupService,
    _normalize_manifest_status,
    _schedule_resource_names,
)


def test_validate_database_list():
    """Database allowlist deduplicates valid names and rejects system DBs or invalid identifiers."""
    assert validate_database_list("sales, analytics, Sales") == "sales,analytics"
    assert validate_database_list("   ") is None
    with pytest.raises(ValueError):
        validate_database_list("information_schema,sales")
    with pytest.raises(ValueError):
        validate_database_list("bad-name!")
    with pytest.raises(ValueError):
        validate_database_list("sales,,analytics")


def test_doris_backup_repo_and_schedule_validation():
    """Doris backup repository and schedule enforce duration-based retention and cron format."""
    repo = DorisBackupRepository.model_validate(
        {
            "name": "doris-repo-1",
            "title": "Doris Repo 1",
            "s3_storage_id": 1,
            "backup_destination": "s3://doris-backups/prod/",
            "retention_policy": "14d",
        }
    )
    assert repo.backup_destination == "s3://doris-backups/prod"
    assert repo.retention_policy == "14d"

    assert validate_retention_policy("7D") == "7d"
    assert validate_retention_policy("24h") == "24h"
    assert validate_retention_policy("4w") == "4w"
    with pytest.raises(ValueError):
        validate_retention_policy("0d")
    with pytest.raises(ValueError):
        validate_retention_policy("30m")

    with pytest.raises(ValidationError):
        DorisBackupRepository.model_validate(
            {
                "name": "doris-bad-ret",
                "title": "Doris Bad Ret",
                "s3_storage_id": 1,
                "backup_destination": "s3://doris-backups/prod",
                "retention_policy": "0d",
            }
        )

    sched = DorisBackupSchedule(
        repository_id=1,
        platform_id=5,
        name="nightly",
        schedule="0 2 * * *",
        retention_policy="7d",
    )
    assert sched.enabled is True
    assert sched.retention_policy == "7d"
    assert _schedule_resource_names(9) == (
        "doris-bkp-sched-9",
        "doris-bkp-sched-9-secret",
        "doris-bkp-sched-9-scripts",
    )


def test_normalize_manifest_status():
    """Doris manifest statuses normalize to BackupRecordBase status literals."""
    assert _normalize_manifest_status("finished") == "completed"
    assert _normalize_manifest_status("completed") == "completed"
    assert _normalize_manifest_status("skipped_empty") == "completed"
    assert _normalize_manifest_status("in_progress") == "running"
    assert _normalize_manifest_status("failed") == "failed"
    assert _normalize_manifest_status(None) == "pending"


def test_list_all_repo_s3_manifests_multi_cluster():
    """list_all_repo_s3_manifests scans manifests across multiple cluster prefixes."""

    class _FakeBody:
        def __init__(self, payload: bytes):
            self._payload = payload

        def read(self) -> bytes:
            return self._payload

    class _FakePaginator:
        def paginate(self, Bucket: str, Prefix: str):
            assert Bucket == "bucket-1"
            assert Prefix == "base/_citadel_doris_backups/"
            yield {
                "Contents": [
                    {"Key": "base/_citadel_doris_backups/cluster-a/bkp-1.json"},
                    {"Key": "base/_citadel_doris_backups/cluster-b/bkp-2.json"},
                    {"Key": "base/_citadel_doris_backups/cluster-b/ignore.txt"},
                ]
            }

    class _FakeS3:
        def get_paginator(self, name: str):
            assert name == "list_objects_v2"
            return _FakePaginator()

        def get_object(self, Bucket: str, Key: str):
            if "cluster-a" in Key:
                return {
                    "Body": _FakeBody(
                        b'{"backup_id":"bkp-1","created_at":"2026-12-22T01:00:00Z","status":"finished"}'
                    )
                }
            return {
                "Body": _FakeBody(
                    b'{"backup_id":"bkp-2","cluster_name":"cluster-b","created_at":"2026-12-23T01:00:00Z","status":"finished"}'
                )
            }

    manifests = list_all_repo_s3_manifests(_FakeS3(), "bucket-1", "base")
    assert len(manifests) == 2
    assert manifests[0]["backup_id"] == "bkp-2"
    assert manifests[1]["backup_id"] == "bkp-1"
    assert manifests[1]["cluster_name"] == "cluster-a"


def test_doris_backup_record_defaults():
    """DorisBackupRecord stores database snapshot metadata as a list."""
    rec = DorisBackupRecord(
        repository_id=1,
        backup_identifier="manual-1",
        source_cluster_name="doris-a",
    )
    assert rec.databases == []
    assert rec.status == "pending"


def test_doris_backup_service_widgets_use_s3_location():
    """DorisBackupService must expose the composite s3-location widget for backup_destination."""
    widgets = DorisBackupService.widgets()
    dest = widgets["backup_destination"]
    assert dest["type"] == "s3-location"
    assert dest["scheme"] == "s3"
    assert dest["storage_field"] == "s3_storage_id"
    assert dest["merged_fields"] == ["s3_storage_id"]
    assert dest["column_span"] == 2
    assert dest["fieldset"] == "storage"
