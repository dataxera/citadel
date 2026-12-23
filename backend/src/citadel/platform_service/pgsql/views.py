# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from citadel.fw.permission import require
from .service import PgSqlPlatformService


class CreateReplicaPayload(BaseModel):
    """Request body for creating a PostgreSQL DR replica cluster."""

    target_name: str
    target_title: Optional[str] = None
    target_project_id: Optional[int] = None
    replication_mode: str = "streaming"
    replica_source_host: Optional[str] = None
    replica_source_port: int = 5432
    instances: Optional[int] = None
    storage_size: Optional[str] = None
    deploy: bool = True


@PgSqlPlatformService.model_view(
    "POST",
    "/_create-replica",
    dependencies=[require(PgSqlPlatformService.get_permission("create"))],
)
async def create_pgsql_replica(
    id: int,
    payload: CreateReplicaPayload,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Provision a new PostgreSQL DR replica tracking this primary cluster."""
    source_model = await svc.get(id)
    try:
        created = await svc.create_replica(
            source_model,
            target_name=payload.target_name,
            target_title=payload.target_title,
            target_project_id=payload.target_project_id,
            replication_mode=payload.replication_mode,
            replica_source_host=payload.replica_source_host,
            replica_source_port=payload.replica_source_port,
            instances=payload.instances,
            storage_size=payload.storage_size,
            deploy=payload.deploy,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(created)}


@PgSqlPlatformService.model_view(
    "POST",
    "/_promote",
    dependencies=[require(PgSqlPlatformService.get_permission("execute"))],
)
async def promote_pgsql_replica(
    id: int,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Enqueue multi-step background promotion of a PostgreSQL DR replica."""
    model = await svc.get(id)
    try:
        dr_state = await svc.start_promote(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(model), "dr_state": dr_state}


@PgSqlPlatformService.model_view(
    "POST",
    "/_dr-resume",
    dependencies=[require(PgSqlPlatformService.get_permission("execute"))],
)
async def resume_pgsql_dr_workflow(
    id: int,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Resume an interrupted or failed PostgreSQL DR promote/failback workflow."""
    model = await svc.get(id)
    try:
        dr_state = await svc.resume_dr(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(model), "dr_state": dr_state}


@PgSqlPlatformService.model_view(
    "GET",
    "/_replication-status",
    dependencies=[require(PgSqlPlatformService.get_permission("view"))],
)
async def get_pgsql_replication_status(
    id: int,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Get live DR replication synchronization status for a PostgreSQL replica cluster."""
    model = await svc.get(id)
    try:
        data = await svc.get_replication_status(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}


# ------------------------------------------------------------------
# Live Metadata Discovery Endpoints (DbObjectSelectionWidget)
# ------------------------------------------------------------------


@PgSqlPlatformService.model_view(
    "GET",
    "/_metadata/databases",
    dependencies=[require(PgSqlPlatformService.get_permission("view"))],
)
async def discover_pgsql_databases(
    id: int,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Discover databases on an online PostgreSQL cluster."""
    model = await svc.get(id)
    try:
        return {"data": await svc.list_databases(model)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@PgSqlPlatformService.model_view(
    "GET",
    "/_metadata/databases/{database}/schemas",
    dependencies=[require(PgSqlPlatformService.get_permission("view"))],
)
async def discover_pgsql_schemas(
    id: int,
    database: str,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Discover schemas inside a PostgreSQL database."""
    model = await svc.get(id)
    try:
        return {"data": await svc.list_schemas(model, database)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@PgSqlPlatformService.model_view(
    "GET",
    "/_metadata/databases/{database}/schemas/{schema}/tables",
    dependencies=[require(PgSqlPlatformService.get_permission("view"))],
)
async def discover_pgsql_tables(
    id: int,
    database: str,
    schema: str,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Discover tables and views inside a PostgreSQL schema."""
    model = await svc.get(id)
    try:
        return {"data": await svc.list_tables(model, database, schema)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@PgSqlPlatformService.model_view(
    "GET",
    "/_metadata/databases/{database}/schemas/{schema}/tables/{table}/columns",
    dependencies=[require(PgSqlPlatformService.get_permission("view"))],
)
async def discover_pgsql_columns(
    id: int,
    database: str,
    schema: str,
    table: str,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Discover columns for a PostgreSQL table."""
    model = await svc.get(id)
    try:
        return {"data": await svc.list_columns(model, database, schema, table)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@PgSqlPlatformService.model_view(
    "GET",
    "/_metadata/databases/{database}/schemas/{schema}/tables/{table}/partitions",
    dependencies=[require(PgSqlPlatformService.get_permission("view"))],
)
async def discover_pgsql_partitions(
    id: int,
    database: str,
    schema: str,
    table: str,
    svc: PgSqlPlatformService = Depends(PgSqlPlatformService.get_service),
):
    """Discover partitions for a PostgreSQL table."""
    model = await svc.get(id)
    try:
        return {"data": await svc.list_partitions(model, database, schema, table)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
