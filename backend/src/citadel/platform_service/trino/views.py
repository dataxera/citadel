# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from fastapi import Depends, HTTPException

from citadel.fw.permission import require
from .service import TrinoPlatformService


@TrinoPlatformService.model_view(
    "GET",
    "/_metadata/catalogs",
    dependencies=[require(TrinoPlatformService.get_permission("view"))],
)
async def discover_trino_catalogs(
    id: int,
    svc: TrinoPlatformService = Depends(TrinoPlatformService.get_service),
):
    """Discover catalogs on an online Trino cluster."""
    model = await svc.get(id)
    try:
        return {"data": await svc.list_catalogs(model)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@TrinoPlatformService.model_view(
    "GET",
    "/_metadata/databases",
    dependencies=[require(TrinoPlatformService.get_permission("view"))],
)
async def discover_trino_databases(
    id: int,
    svc: TrinoPlatformService = Depends(TrinoPlatformService.get_service),
):
    """Alias for Trino catalogs to match DbObjectSelectionWidget conventions."""
    model = await svc.get(id)
    try:
        return {"data": await svc.list_catalogs(model)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@TrinoPlatformService.model_view(
    "GET",
    "/_metadata/catalogs/{catalog}/schemas",
    dependencies=[require(TrinoPlatformService.get_permission("view"))],
)
async def discover_trino_schemas(
    id: int,
    catalog: str,
    svc: TrinoPlatformService = Depends(TrinoPlatformService.get_service),
):
    """Discover schemas inside a Trino catalog."""
    model = await svc.get(id)
    try:
        return {"data": await svc.list_schemas(model, catalog)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@TrinoPlatformService.model_view(
    "GET",
    "/_metadata/catalogs/{catalog}/schemas/{schema}/tables",
    dependencies=[require(TrinoPlatformService.get_permission("view"))],
)
async def discover_trino_tables(
    id: int,
    catalog: str,
    schema: str,
    svc: TrinoPlatformService = Depends(TrinoPlatformService.get_service),
):
    """Discover tables inside a Trino schema."""
    model = await svc.get(id)
    try:
        return {"data": await svc.list_tables(model, catalog, schema)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@TrinoPlatformService.model_view(
    "GET",
    "/_metadata/catalogs/{catalog}/schemas/{schema}/tables/{table}/columns",
    dependencies=[require(TrinoPlatformService.get_permission("view"))],
)
async def discover_trino_columns(
    id: int,
    catalog: str,
    schema: str,
    table: str,
    svc: TrinoPlatformService = Depends(TrinoPlatformService.get_service),
):
    """Discover columns for a Trino table."""
    model = await svc.get(id)
    try:
        return {"data": await svc.list_columns(model, catalog, schema, table)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
