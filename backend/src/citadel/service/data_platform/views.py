# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from fastapi import Depends
from citadel.fw.permission import require
from .permission import Execute, View
from .service import DataPlatformService


@DataPlatformService.model_view("GET", "/_status", dependencies=[require(View)])
async def get_data_platform_status(
    id: int,
    svc: DataPlatformService = Depends(DataPlatformService.get_service),
):
    """Return aggregated live status and quick-access endpoints for a deployed DataPlatform."""
    data = await svc.get_status(id)
    return {"data": data}


@DataPlatformService.model_view("POST", "/_refresh", dependencies=[require(View)])
async def refresh_data_platform(
    id: int,
    svc: DataPlatformService = Depends(DataPlatformService.get_service),
):
    """Poll live status for all services linked to this DataPlatform and return updated _status."""
    data = await svc.refresh_all(id)
    return {"data": data}


@DataPlatformService.model_view("POST", "/_deploy", dependencies=[require(Execute)])
async def deploy_data_platform(
    id: int,
    svc: DataPlatformService = Depends(DataPlatformService.get_service),
):
    """Enqueue sequential background deployment for all services in the DataPlatform."""
    data = await svc.deploy_all(id)
    return {"data": data}


@DataPlatformService.model_view(
    "POST", "/_resume-deploy", dependencies=[require(Execute)]
)
async def resume_deploy_data_platform(
    id: int,
    svc: DataPlatformService = Depends(DataPlatformService.get_service),
):
    """Manually trigger recovery for a stuck DataPlatform background deployment."""
    data = await svc.resume_deploy(id)
    return {"data": data}


@DataPlatformService.model_view(
    "POST", "/_decommission", dependencies=[require(Execute)]
)
async def decommission_data_platform(
    id: int,
    force: bool = False,
    svc: DataPlatformService = Depends(DataPlatformService.get_service),
):
    """Decommission all services in the DataPlatform in reverse dependency order."""
    data = await svc.decommission_all(id, force=force)
    return {"data": data}
