# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from citadel.fw.permission import require
from .service import DorisDisaggregatedPlatformService


class SwitchFDBPayload(BaseModel):
    """Request body for switching a Doris (Disaggregated) cluster to another FoundationDB cluster."""

    target_fdb_id: int
    force: bool = False


@DorisDisaggregatedPlatformService.model_view(
    "POST",
    "/_switch-fdb",
    dependencies=[require(DorisDisaggregatedPlatformService.get_permission("execute"))],
)
async def switch_doris_disaggregated_fdb(
    id: int,
    payload: SwitchFDBPayload,
    svc: DorisDisaggregatedPlatformService = Depends(
        DorisDisaggregatedPlatformService.get_service
    ),
):
    """Re-point an existing Doris (Disaggregated) cluster to a healthy, unlocked FoundationDB cluster."""
    model = await svc.get(id)
    try:
        result = await svc.switch_fdb(
            model,
            payload.target_fdb_id,
            force=payload.force,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": await svc.post_process_model(model), "switch": result}
