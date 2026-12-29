# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest

from citadel.backup_service.doris.backup_helpers import (
    build_backup_snapshot_sql,
    build_export_table_sql,
    build_restore_snapshot_sql,
    build_s3_tvf_insert_sql,
    ddl_backup_prefix,
    delete_s3_prefix_safely,
    export_backup_prefix,
    list_all_repo_ddl_manifests,
    list_all_repo_export_manifests,
    sanitize_log_text,
)
from citadel.backup_service.doris.model import (
    DorisDdlBackupRecord,
    DorisDdlBackupSchedule,
    DorisExportRecord,
    DorisExportSchedule,
    validate_ddl_objects,
    validate_table_scope,
)


def test_validate_table_scope_modes():
    """validate_table_scope accepts all/include/exclude modes and rejects invalid entries."""
    assert validate_table_scope(None) == {}
    assert validate_table_scope({}) == {}
    assert validate_table_scope({"mode": "all"}) == {"mode": "all", "entries": []}

    parsed = validate_table_scope(
        {
            "mode": "include",
            "entries": [
                {"database": "sales", "table": "orders", "partitions": ["p1", "p2", "p1"]},
                {"database": "sales", "table": "customers"},
            ],
        }
    )
    assert parsed["mode"] == "include"
    assert len(parsed["entries"]) == 2
    assert parsed["entries"][0]["partitions"] == ["p1", "p2"]
    assert parsed["entries"][1]["partitions"] == []

    # Negative cases
    with pytest.raises(ValueError, match="mode"):
        validate_table_scope({"mode": "bogus", "entries": []})
    with pytest.raises(ValueError, match="entries"):
        validate_table_scope({"mode": "include", "entries": []})
    with pytest.raises(ValueError, match="System database"):
        validate_table_scope(
            {"mode": "include", "entries": [{"database": "mysql", "table": "user"}]}
        )
    with pytest.raises(ValueError, match="Invalid Doris"):
        validate_table_scope(
            {"mode": "exclude", "entries": [{"database": "sales", "table": "bad-table!"}]}
        )


def test_validate_ddl_objects_presets():
    """validate_ddl_objects normalizes booleans and handles schema_only/full_metadata presets."""
    full = validate_ddl_objects(None, preset="full_metadata")
    assert full["databases"] is True
    assert full["tables"] is True
    assert full["views"] is True
    assert full["materialized_views"] is True
    assert full["catalogs"] is True
    assert full["roles"] is True
    assert full["users"] is True
    assert full["grants"] is True

    schema_only = validate_ddl_objects(None, preset="schema_only")
    assert schema_only["databases"] is True
    assert schema_only["tables"] is True
    assert schema_only["views"] is True
    assert schema_only["materialized_views"] is True
    assert schema_only["catalogs"] is False
    assert schema_only["roles"] is False
    assert schema_only["users"] is False
    assert schema_only["grants"] is False

    custom = validate_ddl_objects({"databases": True, "tables": True, "unknown": True}, preset="custom")
    assert custom["databases"] is True
    assert custom["tables"] is True
    assert custom["users"] is False
    assert "unknown" not in custom


def test_prefix_builders_and_traversal_rejection():
    """DDL and export S3 prefix builders normalize slashes and reject traversal."""
    assert (
        ddl_backup_prefix("base/path/", "doris-prod", "ddl-20261223")
        == "base/path/_citadel_doris_ddl_backups/doris-prod/ddl-20261223/"
    )
    assert (
        ddl_backup_prefix("", "doris-prod", "ddl-1")
        == "_citadel_doris_ddl_backups/doris-prod/ddl-1/"
    )
    assert (
        export_backup_prefix("base", "doris-prod", "exp-1")
        == "base/_citadel_doris_exports/doris-prod/exp-1/"
    )
    with pytest.raises(ValueError, match="traversal"):
        ddl_backup_prefix("base", "doris-prod", "../escape")
    with pytest.raises(ValueError, match="traversal"):
        export_backup_prefix("base", "doris-prod", "a/b")


def test_build_backup_snapshot_sql_with_scope_no_properties():
    """BACKUP SNAPSHOT supports ON/EXCLUDE + PARTITION and omits PROPERTIES for Doris 4.1.5."""
    plain = build_backup_snapshot_sql("sales", "snap_1", "citadel_bkp_prod")
    assert plain == "BACKUP SNAPSHOT `sales`.`snap_1` TO `citadel_bkp_prod`;"
    assert "PROPERTIES" not in plain

    inc = build_backup_snapshot_sql(
        "sales",
        "snap_2",
        "citadel_bkp_prod",
        scope_mode="include",
        table_entries=[
            {"table": "orders", "partitions": ["p202601", "p202602"]},
            {"table": "customers"},
        ],
    )
    assert (
        inc
        == "BACKUP SNAPSHOT `sales`.`snap_2` TO `citadel_bkp_prod` "
        "ON (`orders` PARTITION (`p202601`, `p202602`), `customers`);"
    )
    assert "PROPERTIES" not in inc

    exc = build_backup_snapshot_sql(
        "sales",
        "snap_3",
        "citadel_bkp_prod",
        scope_mode="exclude",
        table_entries=[{"table": "tmp_events", "partitions": ["p0"]}],
    )
    assert (
        exc
        == "BACKUP SNAPSHOT `sales`.`snap_3` TO `citadel_bkp_prod` "
        "EXCLUDE (`tmp_events` PARTITION (`p0`));"
    )

    with pytest.raises(ValueError, match="scope_mode"):
        build_backup_snapshot_sql(
            "sales",
            "snap_4",
            "citadel_bkp_prod",
            scope_mode="invalid",
            table_entries=[{"table": "t"}],
        )


def test_build_restore_snapshot_sql_with_alias_partitions_and_reserve_replica():
    """RESTORE SNAPSHOT supports ON/EXCLUDE, PARTITION, AS alias, and reserve_replica."""
    sql = build_restore_snapshot_sql(
        "sales",
        "snap_1",
        "citadel_bkp_prod",
        "2026-12-23-02-00-00",
        scope_mode="include",
        table_entries=[
            {"table": "orders", "partitions": ["p1", "p2"], "alias": "orders_restored"},
            {"table": "customers"},
        ],
        reserve_replica=True,
    )
    assert sql == (
        "RESTORE SNAPSHOT `sales`.`snap_1` FROM `citadel_bkp_prod` "
        "ON (`orders` PARTITION (`p1`, `p2`) AS `orders_restored`, `customers`) "
        'PROPERTIES ("backup_timestamp" = "2026-12-23-02-00-00", "reserve_replica" = "true");'
    )

    exc_sql = build_restore_snapshot_sql(
        "sales",
        "snap_1",
        "citadel_bkp_prod",
        "2026-12-23-02-00-00",
        scope_mode="exclude",
        table_entries=[{"table": "audit_log"}],
        replication_num=1,
    )
    assert exc_sql == (
        "RESTORE SNAPSHOT `sales`.`snap_1` FROM `citadel_bkp_prod` "
        "EXCLUDE (`audit_log`) "
        'PROPERTIES ("backup_timestamp" = "2026-12-23-02-00-00", "replication_num" = "1");'
    )


def test_build_export_and_s3_tvf_insert_sql_and_redaction():
    """EXPORT TABLE and S3 TVF INSERT build valid Parquet SQL and redact secrets cleanly."""
    export_sql = build_export_table_sql(
        db_name="sales",
        table_name="orders",
        destination_uri="s3://bkt/base/_citadel_doris_exports/c1/exp-1/sales/orders/",
        endpoint="https://s3.example.com",
        region="us-east-1",
        access_key="AKIASECRETKEY",
        secret_key="SUPERSECRETVALUE",
        partitions=["p1", "p2"],
        label="citadel_exp_1",
        parallelism=4,
        file_format="parquet",
        use_path_style=True,
    )
    assert "EXPORT TABLE `sales`.`orders` PARTITION (`p1`, `p2`)" in export_sql
    assert '"format" = "parquet"' in export_sql
    assert '"parallelism" = "4"' in export_sql
    assert '"label" = "citadel_exp_1"' in export_sql
    assert '"use_path_style" = "true"' in export_sql

    redacted = sanitize_log_text(export_sql, ["AKIASECRETKEY", "SUPERSECRETVALUE"])
    assert "SUPERSECRETVALUE" not in redacted
    assert "AKIASECRETKEY" not in redacted

    insert_sql = build_s3_tvf_insert_sql(
        target_db="sales",
        target_table="orders_copy",
        s3_uri="s3://bkt/base/_citadel_doris_exports/c1/exp-1/sales/orders/*.parquet",
        endpoint="https://s3.example.com",
        region="us-east-1",
        access_key="AKIASECRETKEY",
        secret_key="SUPERSECRETVALUE",
        file_format="parquet",
        use_path_style=True,
    )
    assert insert_sql.startswith("INSERT INTO `sales`.`orders_copy` SELECT * FROM S3(")
    assert '"format" = "parquet"' in insert_sql
    assert '"s3.endpoint" = "https://s3.example.com"' in insert_sql

    with pytest.raises(ValueError, match="parquet"):
        build_export_table_sql(
            db_name="sales",
            table_name="orders",
            destination_uri="s3://bkt/out",
            endpoint="https://s3.example.com",
            region="us-east-1",
            access_key="ak",
            secret_key="sk",
            file_format="orc",
        )


def test_delete_s3_prefix_safely_blocks_escape():
    """delete_s3_prefix_safely refuses prefixes outside expected_root."""

    class _DummyS3:
        def get_paginator(self, name):
            raise AssertionError("Should not paginate on invalid prefix")

    with pytest.raises(ValueError, match="outside allowed root"):
        delete_s3_prefix_safely(
            _DummyS3(),
            "bucket",
            "base/_citadel_doris_backups/c1/",
            "base/_citadel_doris_ddl_backups/c1/",
        )


def test_list_ddl_and_export_manifests():
    """DDL and Export manifest scanners read manifest.json files newest first."""

    class _Body:
        def __init__(self, data: bytes):
            self._data = data

        def read(self) -> bytes:
            return self._data

    class _Pag:
        def __init__(self, items):
            self._items = items

        def paginate(self, Bucket: str, Prefix: str):
            yield {"Contents": self._items}

    class _S3:
        def __init__(self, keys_map):
            self._keys_map = keys_map

        def get_paginator(self, name: str):
            return _Pag([{"Key": k} for k in self._keys_map])

        def get_object(self, Bucket: str, Key: str):
            return {"Body": _Body(self._keys_map[Key])}

    ddl_s3 = _S3(
        {
            "base/_citadel_doris_ddl_backups/c1/ddl-1/manifest.json": b'{"backup_id":"ddl-1","created_at":"2026-12-22T01:00:00Z","status":"completed"}',
            "base/_citadel_doris_ddl_backups/c1/ddl-1/schema.sql": b"CREATE DATABASE `a`;",
            "base/_citadel_doris_ddl_backups/c2/ddl-2/manifest.json": b'{"backup_id":"ddl-2","cluster_name":"c2","created_at":"2026-12-23T01:00:00Z","status":"completed"}',
        }
    )
    ddl_list = list_all_repo_ddl_manifests(ddl_s3, "bkt", "base")
    assert [m["backup_id"] for m in ddl_list] == ["ddl-2", "ddl-1"]
    assert ddl_list[1]["cluster_name"] == "c1"

    exp_s3 = _S3(
        {
            "base/_citadel_doris_exports/c1/exp-1/manifest.json": b'{"backup_id":"exp-1","created_at":"2026-12-23T02:00:00Z","status":"completed"}',
        }
    )
    exp_list = list_all_repo_export_manifests(exp_s3, "bkt", "base")
    assert len(exp_list) == 1
    assert exp_list[0]["backup_id"] == "exp-1"
    assert exp_list[0]["cluster_name"] == "c1"


def test_new_schedule_and_record_models():
    """New DDL and Export schedule/record models validate retention, cron, and parallelism."""
    ddl_sched = DorisDdlBackupSchedule(
        repository_id=1,
        platform_id=2,
        name="nightly-ddl",
        schedule="0 3 * * *",
        preset="schema_only",
        retention_policy="10d",
    )
    assert ddl_sched.preset == "schema_only"
    assert ddl_sched.retention_policy == "10d"

    ddl_rec = DorisDdlBackupRecord(
        repository_id=1,
        backup_identifier="ddl-1",
        source_cluster_name="doris-a",
        preset="full_metadata",
    )
    assert ddl_rec.object_counts == {}

    exp_sched = DorisExportSchedule(
        repository_id=1,
        platform_id=2,
        name="weekly-export",
        schedule="0 4 * * 0",
        file_format="parquet",
        parallelism=4,
        retention_policy="4w",
    )
    assert exp_sched.parallelism == 4
    assert exp_sched.retention_policy == "4w"

    with pytest.raises(ValueError, match="parallelism"):
        DorisExportSchedule.model_validate(
            {
                "repository_id": 1,
                "name": "bad-par",
                "schedule": "0 4 * * 0",
                "parallelism": 0,
            }
        )

    exp_rec = DorisExportRecord(
        repository_id=1,
        backup_identifier="exp-1",
        source_cluster_name="doris-a",
        file_format="parquet",
    )
    assert exp_rec.tables == []
