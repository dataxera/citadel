# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import logging
from typing import Any, Optional

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from citadel.backup_service.doris.service import DorisBackupService
from citadel.fw.model import ts_now
from citadel.platform_service.doris.model import DorisPlatform
from citadel.platform_service.pgsql.model import PgSqlPlatform
from citadel.platform_service.pgsql.service import PgSqlPlatformService
from citadel.platform_service.trino.model import TrinoPlatform
from citadel.platform_service.trino.service import TrinoPlatformService

from .model import DbMetadataSyncState, DbObjectMetadata

logger = logging.getLogger(__name__)

VALID_OBJECT_TYPES = ("catalog", "database", "schema", "table")


def build_full_path(
    catalog: Optional[str] = None,
    database: Optional[str] = None,
    schema: Optional[str] = None,
    table: Optional[str] = None,
) -> str:
    """Build a dot-joined searchable path from non-empty hierarchy segments."""
    return ".".join(p for p in (catalog, database, schema, table) if p)


async def get_sync_status(
    session: AsyncSession, source_type: str, source_id: int
) -> dict[str, Any]:
    """Return snapshot sync status, timestamp, and indexed row count for a source."""
    stmt = select(DbMetadataSyncState).where(
        DbMetadataSyncState.source_type == source_type,
        DbMetadataSyncState.source_id == source_id,
    )
    state = (await session.exec(stmt)).scalar_one_or_none()
    if not state:
        return {
            "source_type": source_type,
            "source_id": source_id,
            "status": "never_synced",
            "row_count": 0,
            "last_synced_at": None,
            "last_error": None,
        }
    return {
        "source_type": source_type,
        "source_id": source_id,
        "status": state.status,
        "row_count": state.row_count,
        "last_synced_at": state.last_synced_at.isoformat() if state.last_synced_at else None,
        "last_error": state.last_error,
    }


async def set_sync_state(
    session: AsyncSession,
    source_type: str,
    source_id: int,
    *,
    status: str,
    row_count: Optional[int] = None,
    last_error: Optional[str] = None,
    mark_synced: bool = False,
) -> DbMetadataSyncState:
    """Create or update the DbMetadataSyncState row for a source."""
    stmt = select(DbMetadataSyncState).where(
        DbMetadataSyncState.source_type == source_type,
        DbMetadataSyncState.source_id == source_id,
    )
    state = (await session.exec(stmt)).scalar_one_or_none()
    if not state:
        state = DbMetadataSyncState(source_type=source_type, source_id=source_id)
        session.add(state)
    state.status = status
    if row_count is not None:
        state.row_count = row_count
    state.last_error = last_error
    if mark_synced:
        state.last_synced_at = ts_now()
    await session.flush()
    return state


async def replace_source_snapshot(
    session: AsyncSession,
    source_type: str,
    source_id: int,
    rows: list[dict[str, Any]],
) -> int:
    """Atomically replace all snapshot rows for a given (source_type, source_id)."""
    now = ts_now()
    await session.exec(
        delete(DbObjectMetadata).where(
            DbObjectMetadata.source_type == source_type,
            DbObjectMetadata.source_id == source_id,
        )
    )
    objs = [
        DbObjectMetadata(
            source_type=source_type,
            source_id=source_id,
            object_type=r["object_type"],
            catalog=r.get("catalog"),
            database=r.get("database"),
            schema_name=r.get("schema"),
            table_name=r.get("table"),
            name=r["name"],
            table_type=r.get("table_type"),
            full_path=r.get("full_path")
            or build_full_path(
                r.get("catalog"), r.get("database"), r.get("schema"), r.get("table")
            ),
            synced_at=now,
        )
        for r in rows
    ]
    if objs:
        session.add_all(objs)
    await set_sync_state(
        session,
        source_type,
        source_id,
        status="idle",
        row_count=len(objs),
        last_error=None,
        mark_synced=True,
    )
    await session.flush()
    return len(objs)


async def replace_container_snapshot(
    session: AsyncSession,
    source_type: str,
    source_id: int,
    *,
    child_level: str,
    rows: list[dict[str, Any]],
    catalog: Optional[str] = None,
    database: Optional[str] = None,
    schema: Optional[str] = None,
) -> int:
    """Replace cached rows for a single parent container and its immediate children."""
    now = ts_now()
    del_stmt = delete(DbObjectMetadata).where(
        DbObjectMetadata.source_type == source_type,
        DbObjectMetadata.source_id == source_id,
        DbObjectMetadata.object_type == child_level,
    )
    if catalog is not None:
        del_stmt = del_stmt.where(DbObjectMetadata.catalog == catalog)
    if database is not None:
        del_stmt = del_stmt.where(DbObjectMetadata.database == database)
    if schema is not None:
        del_stmt = del_stmt.where(DbObjectMetadata.schema_name == schema)

    await session.exec(del_stmt)
    objs = [
        DbObjectMetadata(
            source_type=source_type,
            source_id=source_id,
            object_type=child_level,
            catalog=r.get("catalog", catalog),
            database=r.get("database", database),
            schema_name=r.get("schema", schema),
            table_name=r.get("table"),
            name=r["name"],
            table_type=r.get("table_type"),
            full_path=r.get("full_path")
            or build_full_path(
                r.get("catalog", catalog),
                r.get("database", database),
                r.get("schema", schema),
                r.get("table"),
            ),
            synced_at=now,
        )
        for r in rows
    ]
    if objs:
        session.add_all(objs)

    total_stmt = select(func.count(DbObjectMetadata.id)).where(
        DbObjectMetadata.source_type == source_type,
        DbObjectMetadata.source_id == source_id,
    )
    total = (await session.exec(total_stmt)).scalar() or 0
    await set_sync_state(
        session,
        source_type,
        source_id,
        status="idle",
        row_count=int(total),
        last_error=None,
        mark_synced=True,
    )
    await session.flush()
    return len(objs)


async def search_objects(
    session: AsyncSession,
    source_type: str,
    source_id: int,
    query: str,
    *,
    levels: Optional[list[str]] = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Perform fast case-insensitive substring search against db_object_metadata."""
    clean_q = (query or "").strip()
    safe_limit = max(1, min(int(limit or 50), 100))

    stmt = select(DbObjectMetadata).where(
        DbObjectMetadata.source_type == source_type,
        DbObjectMetadata.source_id == source_id,
    )
    if levels:
        valid = [lvl for lvl in levels if lvl in VALID_OBJECT_TYPES]
        if valid:
            stmt = stmt.where(DbObjectMetadata.object_type.in_(valid))
    if clean_q:
        pattern = f"%{clean_q}%"
        stmt = stmt.where(
            or_(
                DbObjectMetadata.name.ilike(pattern),
                DbObjectMetadata.full_path.ilike(pattern),
            )
        )
    stmt = stmt.order_by(DbObjectMetadata.full_path.asc()).limit(safe_limit + 1)
    records = (await session.exec(stmt)).scalars().all()
    has_more = len(records) > safe_limit
    records = records[:safe_limit]

    return {
        "data": [
            {
                "object_type": rec.object_type,
                "catalog": rec.catalog,
                "database": rec.database,
                "schema": rec.schema_name,
                "table": rec.table_name,
                "name": rec.name,
                "table_type": rec.table_type,
                "full_path": rec.full_path,
            }
            for rec in records
        ],
        "has_more": has_more,
    }


async def list_children_from_snapshot(
    session: AsyncSession,
    source_type: str,
    source_id: int,
    *,
    level: str,
    catalog: Optional[str] = None,
    database: Optional[str] = None,
    schema: Optional[str] = None,
) -> Optional[list[dict[str, Any]]]:
    """Return cached children for a level from snapshot, or None if never synced."""
    state_stmt = select(DbMetadataSyncState).where(
        DbMetadataSyncState.source_type == source_type,
        DbMetadataSyncState.source_id == source_id,
    )
    state = (await session.exec(state_stmt)).scalar_one_or_none()
    if not state or state.last_synced_at is None:
        return None

    stmt = select(DbObjectMetadata).where(
        DbObjectMetadata.source_type == source_type,
        DbObjectMetadata.source_id == source_id,
        DbObjectMetadata.object_type == level,
    )
    if catalog is not None:
        stmt = stmt.where(DbObjectMetadata.catalog == catalog)
    if database is not None:
        stmt = stmt.where(DbObjectMetadata.database == database)
    if schema is not None:
        stmt = stmt.where(DbObjectMetadata.schema_name == schema)
    stmt = stmt.order_by(DbObjectMetadata.name.asc())
    records = (await session.exec(stmt)).scalars().all()
    return [
        {
            "name": rec.name,
            "table_type": rec.table_type,
            "full_path": rec.full_path,
        }
        for rec in records
    ]


async def sync_source_metadata(
    session: AsyncSession,
    source_type: str,
    source_id: int,
    *,
    catalog: Optional[str] = None,
    database: Optional[str] = None,
    schema: Optional[str] = None,
) -> dict[str, Any]:
    """Sync metadata from a live Doris/PgSQL/Trino cluster into db_object_metadata."""
    rows: list[dict[str, Any]] = []

    if source_type == "doris":
        svc = DorisBackupService(None, session)
        if database:
            tables = await svc.list_cluster_tables(source_id, database)
            rows = [
                {
                    "object_type": "table",
                    "database": database,
                    "table": t["name"],
                    "name": t["name"],
                    "table_type": t.get("table_type"),
                }
                for t in tables
            ]
            count = await replace_container_snapshot(
                session,
                source_type,
                source_id,
                child_level="table",
                database=database,
                rows=rows,
            )
            return {"synced_count": count, "scope": "container"}

        dbs = await svc.list_cluster_databases(source_id)
        for db in dbs:
            rows.append({"object_type": "database", "database": db, "name": db})
            try:
                tables = await svc.list_cluster_tables(source_id, db)
            except Exception as exc:
                logger.warning(f"Skipping tables for Doris {source_id}/{db}: {exc}")
                continue
            for t in tables:
                rows.append(
                    {
                        "object_type": "table",
                        "database": db,
                        "table": t["name"],
                        "name": t["name"],
                        "table_type": t.get("table_type"),
                    }
                )
        count = await replace_source_snapshot(session, source_type, source_id, rows)
        return {"synced_count": count, "scope": "full"}

    if source_type == "pgsql":
        model = await session.get(PgSqlPlatform, source_id)
        if not model:
            raise ValueError(f"PostgreSQL cluster {source_id} not found")
        svc = PgSqlPlatformService(None, session)
        if database and schema:
            tables = await svc.list_tables(model, database, schema)
            rows = [
                {
                    "object_type": "table",
                    "database": database,
                    "schema": schema,
                    "table": t["name"],
                    "name": t["name"],
                    "table_type": t.get("table_type"),
                }
                for t in tables
            ]
            count = await replace_container_snapshot(
                session,
                source_type,
                source_id,
                child_level="table",
                database=database,
                schema=schema,
                rows=rows,
            )
            return {"synced_count": count, "scope": "container"}
        if database:
            schemas = await svc.list_schemas(model, database)
            rows = [
                {
                    "object_type": "schema",
                    "database": database,
                    "schema": sch,
                    "name": sch,
                }
                for sch in schemas
            ]
            count = await replace_container_snapshot(
                session,
                source_type,
                source_id,
                child_level="schema",
                database=database,
                rows=rows,
            )
            return {"synced_count": count, "scope": "container"}

        dbs = await svc.list_databases(model)
        for db in dbs:
            rows.append({"object_type": "database", "database": db, "name": db})
            try:
                schemas = await svc.list_schemas(model, db)
            except Exception as exc:
                logger.warning(f"Skipping schemas for PgSQL {source_id}/{db}: {exc}")
                continue
            for sch in schemas:
                rows.append(
                    {"object_type": "schema", "database": db, "schema": sch, "name": sch}
                )
                try:
                    tables = await svc.list_tables(model, db, sch)
                except Exception as exc:
                    logger.warning(
                        f"Skipping tables for PgSQL {source_id}/{db}.{sch}: {exc}"
                    )
                    continue
                for t in tables:
                    rows.append(
                        {
                            "object_type": "table",
                            "database": db,
                            "schema": sch,
                            "table": t["name"],
                            "name": t["name"],
                            "table_type": t.get("table_type"),
                        }
                    )
        count = await replace_source_snapshot(session, source_type, source_id, rows)
        return {"synced_count": count, "scope": "full"}

    if source_type == "trino":
        model = await session.get(TrinoPlatform, source_id)
        if not model:
            raise ValueError(f"Trino cluster {source_id} not found")
        svc = TrinoPlatformService(None, session)
        if catalog and schema:
            tables = await svc.list_tables(model, catalog, schema)
            rows = [
                {
                    "object_type": "table",
                    "catalog": catalog,
                    "schema": schema,
                    "table": t["name"],
                    "name": t["name"],
                    "table_type": t.get("table_type"),
                }
                for t in tables
            ]
            count = await replace_container_snapshot(
                session,
                source_type,
                source_id,
                child_level="table",
                catalog=catalog,
                schema=schema,
                rows=rows,
            )
            return {"synced_count": count, "scope": "container"}
        if catalog:
            schemas = await svc.list_schemas(model, catalog)
            rows = [
                {
                    "object_type": "schema",
                    "catalog": catalog,
                    "schema": sch,
                    "name": sch,
                }
                for sch in schemas
            ]
            count = await replace_container_snapshot(
                session,
                source_type,
                source_id,
                child_level="schema",
                catalog=catalog,
                rows=rows,
            )
            return {"synced_count": count, "scope": "container"}

        cats = await svc.list_catalogs(model)
        for cat in cats:
            rows.append({"object_type": "catalog", "catalog": cat, "name": cat})
            try:
                schemas = await svc.list_schemas(model, cat)
            except Exception as exc:
                logger.warning(f"Skipping schemas for Trino {source_id}/{cat}: {exc}")
                continue
            for sch in schemas:
                rows.append(
                    {"object_type": "schema", "catalog": cat, "schema": sch, "name": sch}
                )
                try:
                    tables = await svc.list_tables(model, cat, sch)
                except Exception as exc:
                    logger.warning(
                        f"Skipping tables for Trino {source_id}/{cat}.{sch}: {exc}"
                    )
                    continue
                for t in tables:
                    rows.append(
                        {
                            "object_type": "table",
                            "catalog": cat,
                            "schema": sch,
                            "table": t["name"],
                            "name": t["name"],
                            "table_type": t.get("table_type"),
                        }
                    )
        count = await replace_source_snapshot(session, source_type, source_id, rows)
        return {"synced_count": count, "scope": "full"}

    raise ValueError(f"Unsupported metadata source_type: {source_type!r}")


async def list_active_sync_targets(session: AsyncSession) -> list[tuple[str, int]]:
    """Return active (source_type, source_id) tuples for periodic metadata sync."""
    targets: list[tuple[str, int]] = []
    for stype, model_cls in (
        ("doris", DorisPlatform),
        ("pgsql", PgSqlPlatform),
        ("trino", TrinoPlatform),
    ):
        ids = (await session.exec(select(model_cls.id))).scalars().all()
        for mid in ids:
            targets.append((stype, int(mid)))
    return targets
