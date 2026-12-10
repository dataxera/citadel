# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Optional

from fastapi import APIRouter, Depends, Query

from citadel.fw.auth.model import User
from citadel.fw.auth.service import get_current_user
from citadel.fw.model import AsyncSession

from .model import ApiKeyCreateRequest, ApiKeyUpdateRequest
from .service import create_api_key, delete_api_key, list_api_keys, update_api_key

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


@router.get("")
async def list_user_api_keys(
    session: AsyncSession,
    all: bool = Query(default=False),
    user_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
):
    """List API keys owned by the current user (or all users for superadmins)."""
    items = await list_api_keys(
        session=session,
        current_user=current_user,
        all_users=all,
        user_id=user_id,
    )
    return {"data": [item.model_dump(mode="json") for item in items]}


@router.post("")
async def create_user_api_key(
    payload: ApiKeyCreateRequest,
    session: AsyncSession,
    current_user: User = Depends(get_current_user),
):
    """Create a new API key for the current user and return the one-time plaintext secret."""
    created = await create_api_key(session=session, user=current_user, payload=payload)
    return {"data": created.model_dump(mode="json")}


@router.put("/{key_id}")
async def update_user_api_key(
    key_id: int,
    payload: ApiKeyUpdateRequest,
    session: AsyncSession,
    current_user: User = Depends(get_current_user),
):
    """Update an existing API key's name, read-only flag, or active status."""
    updated = await update_api_key(
        session=session,
        current_user=current_user,
        key_id=key_id,
        payload=payload,
    )
    return {"data": updated.model_dump(mode="json")}


@router.delete("/{key_id}")
async def delete_user_api_key(
    key_id: int,
    session: AsyncSession,
    current_user: User = Depends(get_current_user),
):
    """Delete an API key owned by the current user (or any key for superadmins)."""
    await delete_api_key(session=session, current_user=current_user, key_id=key_id)
    return {"data": {"deleted": True, "id": key_id}}
