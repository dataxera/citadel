# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.fw.model import get_session
from .blueprint_service import (
    BlueprintProvisionRequest,
    list_blueprints,
    provision_blueprint,
)
from .service import collect_fleet_overview

router = APIRouter(prefix="/fleet", tags=["fleet"])


@router.get("/_blueprints")
async def get_blueprints():
    """Return the catalog of starter data platform blueprints."""
    return {"data": list_blueprints()}


@router.post("/_provision-blueprint")
async def post_provision_blueprint(
    request: Request,
    payload: BlueprintProvisionRequest,
    session: AsyncSession = Depends(get_session),
):
    """Provision and optionally deploy all services in a starter blueprint."""
    data = await provision_blueprint(request, session, payload)
    return {"data": data}


@router.get("/_overview")
async def get_fleet_overview(
    request: Request,
    project_id: Optional[int] = Query(default=None),
    refresh: bool = Query(default=False),
    session: AsyncSession = Depends(get_session),
):
    """Return aggregated cluster, node, alert, sync, and platform service health overview."""
    data = await collect_fleet_overview(
        request,
        session,
        project_id=project_id,
        refresh=refresh,
    )
    return {"data": data}
