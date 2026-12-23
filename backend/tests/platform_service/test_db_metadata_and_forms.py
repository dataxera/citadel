# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, patch

import pytest

from citadel.backup_service.doris.service import DorisBackupService
from citadel.platform_service.pgsql.service import (
    PgSqlPlatformService,
    _validate_pg_identifier,
)
from citadel.platform_service.trino.service import (
    TrinoPlatformService,
    _validate_trino_identifier,
)


@pytest.mark.asyncio
async def test_doris_list_cluster_columns():
    """Verify Doris list_cluster_columns parses SHOW COLUMNS output."""
    svc = DorisBackupService.__new__(DorisBackupService)
    with patch.object(
        svc,
        "_run_cluster_sql",
        new=AsyncMock(
            return_value=[
                {"Field": "id", "Type": "INT"},
                {"Field": "name", "Type": "VARCHAR(64)"},
            ]
        ),
    ) as mock_sql:
        cols = await svc.list_cluster_columns(1, "mydb", "tbl1")

    assert cols == [
        {"name": "id", "type": "INT"},
        {"name": "name", "type": "VARCHAR(64)"},
    ]
    mock_sql.assert_awaited_once_with(1, "SHOW COLUMNS FROM `mydb`.`tbl1`;")


@pytest.mark.asyncio
async def test_doris_list_cluster_columns_rejects_bad_identifier():
    """Verify invalid identifiers are rejected before querying Doris."""
    svc = DorisBackupService.__new__(DorisBackupService)
    with pytest.raises(ValueError):
        await svc.list_cluster_columns(1, "mydb; DROP TABLE x", "tbl1")


def test_pg_identifier_validation():
    """Verify PostgreSQL identifier validator allows valid names and rejects injection."""
    assert _validate_pg_identifier("public", "schema") == "public"
    assert _validate_pg_identifier("orders_2026", "table") == "orders_2026"
    with pytest.raises(ValueError):
        _validate_pg_identifier("public; DROP TABLE users;--", "schema")
    with pytest.raises(ValueError):
        _validate_pg_identifier("", "schema")


def test_trino_identifier_validation():
    """Verify Trino identifier validator allows valid names and rejects injection."""
    assert _validate_trino_identifier("iceberg-prod", "catalog") == "iceberg-prod"
    assert _validate_trino_identifier("analytics", "schema") == "analytics"
    with pytest.raises(ValueError):
        _validate_trino_identifier('hive"; DROP TABLE x;--', "catalog")
    with pytest.raises(ValueError):
        _validate_trino_identifier("", "catalog")


@pytest.mark.asyncio
async def test_pgsql_metadata_methods():
    """Verify PgSQL metadata helpers parse pipe-delimited psql output."""
    svc = PgSqlPlatformService.__new__(PgSqlPlatformService)
    model = object()

    with patch.object(
        svc,
        "_run_metadata_sql",
        new=AsyncMock(side_effect=[
            ["appdb", "postgres"],
            ["public", "sales"],
            ["orders|BASE TABLE", "orders_v|VIEW"],
            ["id|integer", "amount|numeric"],
            ["orders_2026_01", "orders_2026_02"],
        ]),
    ):
        assert await svc.list_databases(model) == ["appdb", "postgres"]
        assert await svc.list_schemas(model, "appdb") == ["public", "sales"]
        assert await svc.list_tables(model, "appdb", "sales") == [
            {"name": "orders", "table_type": "BASE TABLE"},
            {"name": "orders_v", "table_type": "VIEW"},
        ]
        assert await svc.list_columns(model, "appdb", "sales", "orders") == [
            {"name": "id", "type": "integer"},
            {"name": "amount", "type": "numeric"},
        ]
        assert await svc.list_partitions(model, "appdb", "sales", "orders") == [
            "orders_2026_01",
            "orders_2026_02",
        ]


@pytest.mark.asyncio
async def test_trino_metadata_methods():
    """Verify Trino metadata helpers filter system schemas and parse DESCRIBE output."""
    svc = TrinoPlatformService.__new__(TrinoPlatformService)
    model = object()

    with patch.object(
        svc,
        "_run_metadata_sql",
        new=AsyncMock(side_effect=[
            ["system", "hive", "iceberg"],
            ["information_schema", "default", "sales"],
            ["orders", "customers"],
            ["id\tbigint\t\t", "customer_id\tvarchar\t\t"],
        ]),
    ):
        assert await svc.list_catalogs(model) == ["hive", "iceberg"]
        assert await svc.list_schemas(model, "iceberg") == ["default", "sales"]
        assert await svc.list_tables(model, "iceberg", "sales") == [
            {"name": "customers", "table_type": "BASE TABLE"},
            {"name": "orders", "table_type": "BASE TABLE"},
        ]
        assert await svc.list_columns(model, "iceberg", "sales", "orders") == [
            {"name": "id", "type": "bigint"},
            {"name": "customer_id", "type": "varchar"},
        ]
