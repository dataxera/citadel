# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from fastapi import Depends, HTTPException

from citadel.fw.permission import require
from .service import DorisPlatformService


@DorisPlatformService.model_view(
    "GET",
    "/_databases",
    dependencies=[require(DorisPlatformService.get_permission("view"))],
)
async def list_doris_databases(
    id: int,
    svc: DorisPlatformService = Depends(DorisPlatformService.get_service),
):
    """List non-system user databases present in the coupled Doris cluster."""
    model = await svc.get(id)
    try:
        dbs = await svc.list_databases(model)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": dbs}
