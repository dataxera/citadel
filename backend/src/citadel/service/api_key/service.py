# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import secrets
from datetime import timezone
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from citadel.fw.auth.api_key import (
    API_KEY_PREFIX,
    UserApiKey,
    authenticate_api_key,
    hash_api_key,
)
from citadel.fw.auth.model import User
from citadel.fw.model import AsyncSession, ts_now

from .model import (
    ApiKeyCreateRequest,
    ApiKeyCreateResponse,
    ApiKeyResponse,
    ApiKeyUpdateRequest,
)


def generate_api_key() -> tuple[str, str, str]:
    """
    Generate a new Citadel API key.

    Returns:
        Tuple of (raw_key, key_prefix, key_hash).
    """
    tag = secrets.token_hex(4)
    secret_part = secrets.token_urlsafe(24)
    raw_key = f"{API_KEY_PREFIX}{tag}_{secret_part}"
    key_prefix = raw_key[:12]
    key_hash = hash_api_key(raw_key)
    return raw_key, key_prefix, key_hash


def _to_response(record: UserApiKey) -> ApiKeyResponse:
    """Convert a UserApiKey ORM model to ApiKeyResponse."""
    return ApiKeyResponse(
        id=record.id,
        uuid=record.uuid,
        user_id=record.user_id,
        name=record.name,
        key_prefix=record.key_prefix,
        read_only=record.read_only,
        is_active=record.is_active,
        expires_at=record.expires_at,
        last_used_at=record.last_used_at,
        created=record.created,
        modified=record.modified,
    )


async def create_api_key(
    session: AsyncSession,
    user: User,
    payload: ApiKeyCreateRequest,
) -> ApiKeyCreateResponse:
    """Create a new API key owned by the given user and return the one-time plaintext key."""
    raw_key, key_prefix, key_hash = generate_api_key()
    expires_at = payload.expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    record = UserApiKey(
        user_id=user.id,
        name=payload.name,
        key_prefix=key_prefix,
        key_hash=key_hash,
        read_only=payload.read_only,
        is_active=True,
        expires_at=expires_at,
    )
    session.add(record)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"An API key named '{payload.name}' already exists for this user.",
        ) from exc

    await session.refresh(record)
    base = _to_response(record)
    return ApiKeyCreateResponse(**base.model_dump(), api_key=raw_key)


async def list_api_keys(
    session: AsyncSession,
    current_user: User,
    all_users: bool = False,
    user_id: Optional[int] = None,
) -> list[ApiKeyResponse]:
    """List API keys for the current user, or across users if superadmin."""
    stmt = select(UserApiKey).order_by(UserApiKey.id.desc())
    if current_user.is_superadmin and user_id is not None:
        stmt = stmt.where(UserApiKey.user_id == user_id)
    elif current_user.is_superadmin and all_users:
        pass
    else:
        stmt = stmt.where(UserApiKey.user_id == current_user.id)

    rows = (await session.exec(stmt)).all()
    return [_to_response(row) for row in rows]


async def _get_owned_or_admin_key(
    session: AsyncSession,
    current_user: User,
    key_id: int,
) -> UserApiKey:
    """Fetch an API key and verify ownership or superadmin privilege."""
    record = await session.get(UserApiKey, key_id)
    if not record:
        raise HTTPException(status_code=404, detail="API key not found")
    if not current_user.is_superadmin and record.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to access this API key")
    return record


async def update_api_key(
    session: AsyncSession,
    current_user: User,
    key_id: int,
    payload: ApiKeyUpdateRequest,
) -> ApiKeyResponse:
    """Update mutable metadata (name, read_only, is_active) on an API key."""
    record = await _get_owned_or_admin_key(session, current_user, key_id)
    if payload.name is not None:
        record.name = payload.name
    if payload.read_only is not None:
        record.read_only = payload.read_only
    if payload.is_active is not None:
        record.is_active = payload.is_active
    record.modified = ts_now()

    session.add(record)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"An API key named '{payload.name}' already exists for this user.",
        ) from exc

    await session.refresh(record)
    return _to_response(record)


async def delete_api_key(
    session: AsyncSession,
    current_user: User,
    key_id: int,
) -> None:
    """Permanently delete an API key."""
    record = await _get_owned_or_admin_key(session, current_user, key_id)
    await session.delete(record)
    await session.flush()
