# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, patch

import pytest

from citadel.app import app
from citadel.backup_service.doris.service import DorisBackupService
from citadel.fw.auth import get_current_user
from citadel.fw.model import AsyncSession, get_engine
from citadel.service.db_metadata.service import (
    build_full_path,
    get_sync_status,
    list_children_from_snapshot,
    replace_container_snapshot,
    replace_source_snapshot,
    search_objects,
    sync_source_metadata,
)


def test_build_full_path():
    """Verify build_full_path joins non-empty hierarchy segments with dots."""
    assert build_full_path(database="mydb", table="tbl1") == "mydb.tbl1"
    assert build_full_path(catalog="iceberg", schema="sales", table="orders") == "iceberg.sales.orders"
    assert build_full_path(database="appdb", schema="public", table="users") == "appdb.public.users"


@pytest.mark.asyncio
async def test_snapshot_never_synced_returns_none(client):
    """Verify list_children_from_snapshot returns None before initial sync."""
    async with AsyncSession(get_engine()) as session:
        assert await get_sync_status(session, "doris", 9991) == {
            "source_type": "doris",
            "source_id": 9991,
            "status": "never_synced",
            "row_count": 0,
            "last_synced_at": None,
            "last_error": None,
        }
        res = await list_children_from_snapshot(session, "doris", 9991, level="database")
        assert res is None


@pytest.mark.asyncio
async def test_replace_and_search_snapshot(client):
    """Verify full snapshot replace, case-insensitive search, and scoped container refresh."""
    async with AsyncSession(get_engine()) as session:
        rows = [
            {"object_type": "database", "database": "mydb", "name": "mydb"},
            {"object_type": "table", "database": "mydb", "table": "tbl1", "name": "tbl1", "table_type": "OLAP TABLE"},
            {"object_type": "table", "database": "mydb", "table": "orders", "name": "orders", "table_type": "OLAP TABLE"},
            {"object_type": "database", "database": "otherdb", "name": "otherdb"},
            {"object_type": "table", "database": "otherdb", "table": "tbl2", "name": "tbl2", "table_type": "OLAP TABLE"},
        ]
        count = await replace_source_snapshot(session, "doris", 9992, rows)
        assert count == 5

        status = await get_sync_status(session, "doris", 9992)
        assert status["status"] == "idle"
        assert status["row_count"] == 5
        assert status["last_synced_at"] is not None

        # Searching 'tbl1' finds mydb.tbl1 even without parent search
        found = await search_objects(session, "doris", 9992, "TBL1")
        assert found["has_more"] is False
        assert [r["full_path"] for r in found["data"]] == ["mydb.tbl1"]

        # Searching 'tbl' with limit=1 returns has_more=True
        limited = await search_objects(session, "doris", 9992, "tbl", limit=1)
        assert len(limited["data"]) == 1
        assert limited["has_more"] is True

        # Scoped container refresh on mydb leaves otherdb untouched
        updated = await replace_container_snapshot(
            session,
            "doris",
            9992,
            child_level="table",
            database="mydb",
            rows=[
                {"object_type": "table", "database": "mydb", "table": "tbl1_new", "name": "tbl1_new"},
            ],
        )
        assert updated == 1

        mydb_tables = await list_children_from_snapshot(session, "doris", 9992, level="table", database="mydb")
        assert [t["name"] for t in mydb_tables] == ["tbl1_new"]
        other_tables = await list_children_from_snapshot(session, "doris", 9992, level="table", database="otherdb")
        assert [t["name"] for t in other_tables] == ["tbl2"]
        await session.commit()

    # Negative test: unauthenticated request rejected
    unauth = client.get("/api/v1/db-metadata/doris/9992/search?q=tbl1_new")
    assert unauth.status_code == 401

    # Verify authenticated HTTP search & sync-status endpoints
    app.dependency_overrides[get_current_user] = lambda: {"sub": "tester", "is_superadmin": True}
    try:
        resp = client.get("/api/v1/db-metadata/doris/9992/search?q=tbl1_new")
        assert resp.status_code == 200
        body = resp.json()
        assert [r["full_path"] for r in body["data"]] == ["mydb.tbl1_new"]
        assert body["has_more"] is False
        assert body["sync_status"]["last_synced_at"] is not None
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_sync_source_metadata_instantiates_doris_service(client):
    """Verify sync_source_metadata constructs DorisBackupService with (request, session)."""
    async with AsyncSession(get_engine()) as session:
        with (
            patch(
                "citadel.backup_service.doris.service.DorisBackupService.list_cluster_databases",
                new=AsyncMock(return_value=["mydb"]),
            ),
            patch(
                "citadel.backup_service.doris.service.DorisBackupService.list_cluster_tables",
                new=AsyncMock(return_value=[{"name": "tbl1", "table_type": "OLAP TABLE"}]),
            ),
        ):
            result = await sync_source_metadata(session, "doris", 9993)

        assert result == {"synced_count": 2, "scope": "full"}
        found = await search_objects(session, "doris", 9993, "tbl1")
        assert [r["full_path"] for r in found["data"]] == ["mydb.tbl1"]


@pytest.mark.asyncio
async def test_service_get_project_id_without_request(client):
    """Verify Service.get_project_id returns None when request is None (Celery/sync context)."""
    async with AsyncSession(get_engine()) as session:
        svc = DorisBackupService(None, session)
        assert svc.get_project_id() is None
