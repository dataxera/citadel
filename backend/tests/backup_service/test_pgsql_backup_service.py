# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from pydantic import ValidationError

from citadel.backup_service.base import parse_s3_uri, validate_cron_expression
from citadel.backup_service.pgsql.model import (
    PgSqlBackupRecord,
    PgSqlBackupRepository,
    PgSqlBackupSchedule,
)
from citadel.backup_service.pgsql.service import (
    PgSqlBackupService,
    _normalize_cnpg_phase,
    parse_cnpg_wal_s3_key,
    scheduled_backup_cr_name,
)


def test_parse_s3_uri_valid():
    """Valid S3 URIs parse into normalized (bucket, prefix)."""
    assert parse_s3_uri("s3://my-bucket/pgsql/backups/") == (
        "my-bucket",
        "pgsql/backups",
    )
    assert parse_s3_uri("s3://my-bucket") == ("my-bucket", "")


@pytest.mark.parametrize(
    "bad_uri",
    [
        "",
        "http://my-bucket/prefix",
        "s3://",
        "s3://bucket/../escape",
    ],
)
def test_parse_s3_uri_invalid(bad_uri):
    """Invalid S3 URIs and path traversal segments raise ValueError."""
    with pytest.raises(ValueError):
        parse_s3_uri(bad_uri)


def test_validate_cron_expression():
    """Valid 5-field cron passes and invalid expressions raise ValueError."""
    assert validate_cron_expression("0 2 * * *") == "0 2 * * *"
    with pytest.raises(ValueError):
        validate_cron_expression("not a cron")
    with pytest.raises(ValueError):
        validate_cron_expression("0 0 2 * * *")


def test_pgsql_backup_repo_validation():
    """PgSqlBackupRepository validates encryption and destination URI."""
    repo = PgSqlBackupRepository.model_validate(
        {
            "name": "pg-repo-1",
            "title": "PG Repo 1",
            "s3_storage_id": 1,
            "backup_destination": "s3://backups/pg/",
            "retention_policy": "14d",
            "encryption": "AES256",
        }
    )
    assert repo.backup_destination == "s3://backups/pg"
    assert repo.encryption == "AES256"

    with pytest.raises(ValidationError):
        PgSqlBackupRepository.model_validate(
            {
                "name": "pg-repo-bad",
                "title": "PG Repo Bad",
                "s3_storage_id": 1,
                "backup_destination": "s3://backups/pg",
                "encryption": "INVALID",
            }
        )


def test_pgsql_schedule_model_and_cr_name():
    """PgSqlBackupSchedule validates cron & owner ref and builds DNS-safe CR names."""
    sched = PgSqlBackupSchedule(
        repository_id=1,
        platform_id=2,
        name="daily",
        schedule="0 3 * * *",
        backup_owner_reference="self",
    )
    assert sched.enabled is True
    assert scheduled_backup_cr_name("My_Cluster", 7) == "my-cluster-sched-7"
    long_name = scheduled_backup_cr_name("a" * 80, 123)
    assert len(long_name) <= 63
    assert long_name.endswith("-sched-123")

    with pytest.raises(ValidationError):
        PgSqlBackupSchedule.model_validate(
            {
                "repository_id": 1,
                "name": "bad-owner",
                "schedule": "0 3 * * *",
                "backup_owner_reference": "invalid",
            }
        )


def test_normalize_cnpg_phase():
    """CNPG Backup CR phases map consistently to BackupRecordBase status literals."""
    assert _normalize_cnpg_phase("completed") == "completed"
    assert _normalize_cnpg_phase("running") == "running"
    assert _normalize_cnpg_phase("started") == "running"
    assert _normalize_cnpg_phase("failed") == "failed"
    assert _normalize_cnpg_phase("walArchivingFailing") == "failed"
    assert _normalize_cnpg_phase(None) == "pending"


def test_pgsql_backup_record_defaults():
    """PgSqlBackupRecord supports deleted source clusters with nullable source_platform_id."""
    rec = PgSqlBackupRecord(
        repository_id=1,
        backup_identifier="backup-20261223",
        source_platform_id=None,
        source_cluster_name="old-primary",
    )
    assert rec.status == "pending"
    assert rec.trigger_type == "manual"
    assert rec.metadata_json == {}


def test_parse_cnpg_wal_s3_key():
    """UUID-scoped CNPG Barman S3 WAL keys parse cluster_s3_key, name, timeline, and filename."""
    parsed = parse_cnpg_wal_s3_key(
        "pgsql/pg-main-11111111-2222-3333-4444-555555555555/pg-main/wals/0000000100000000/00000001000000000000000A.gz",
        "pgsql",
    )
    assert parsed == {
        "cluster_s3_key": "pg-main-11111111-2222-3333-4444-555555555555",
        "source_cluster_name": "pg-main",
        "timeline": "0000000100000000",
        "wal_file": "00000001000000000000000A.gz",
        "key": "pgsql/pg-main-11111111-2222-3333-4444-555555555555/pg-main/wals/0000000100000000/00000001000000000000000A.gz",
    }
    flat = parse_cnpg_wal_s3_key(
        "pg-main-aaaa-bbbb/pg-main/wals/00000001000000000000000B.gz",
        "",
    )
    assert flat["cluster_s3_key"] == "pg-main-aaaa-bbbb"
    assert flat["source_cluster_name"] == "pg-main"
    assert flat["timeline"] == "00000001"
    assert flat["wal_file"] == "00000001000000000000000B.gz"
    assert parse_cnpg_wal_s3_key("pgsql/pg-main-uuid/pg-main/base/backup-1/data.tar.gz", "pgsql") is None
    assert parse_cnpg_wal_s3_key("other/pg-main-uuid/pg-main/wals/001/file.gz", "pgsql") is None


def test_pgsql_backup_service_widgets_use_s3_location():
    """PgSqlBackupService must expose the composite s3-location widget for backup_destination."""
    widgets = PgSqlBackupService.widgets()
    dest = widgets["backup_destination"]
    assert dest["type"] == "s3-location"
    assert dest["scheme"] == "s3"
    assert dest["storage_field"] == "s3_storage_id"
    assert dest["merged_fields"] == ["s3_storage_id"]
    assert dest["column_span"] == 2
    assert dest["fieldset"] == "storage"
