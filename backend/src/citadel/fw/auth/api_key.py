# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import hashlib
import hmac
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlmodel import Column, Field, select

from citadel.fw.model import AsyncSession, Base, ts_now

from .model import User

API_KEY_PREFIX = "ctd_"


class UserApiKey(Base, table=True):
    """Database model storing hashed user API keys."""

    __tablename__ = "dxc_user_api_key"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_dxc_user_api_key_user_name"),
    )

    user_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("dxc_user.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    name: str = Field(sa_type=String(length=64), nullable=False)
    key_prefix: str = Field(sa_type=String(length=16), nullable=False, index=True)
    key_hash: str = Field(
        sa_type=String(length=64), nullable=False, unique=True, index=True
    )
    read_only: bool = Field(default=False, nullable=False)
    is_active: bool = Field(default=True, nullable=False)
    expires_at: Optional[datetime] = Field(
        default=None, nullable=True, sa_type=DateTime(timezone=True)
    )
    last_used_at: Optional[datetime] = Field(
        default=None, nullable=True, sa_type=DateTime(timezone=True)
    )


def hash_api_key(raw_key: str) -> str:
    """Compute the SHA-256 hex digest for a raw API key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


async def authenticate_api_key(
    session: AsyncSession,
    raw_key: str,
) -> Optional[tuple[User, UserApiKey]]:
    """
    Validate a raw API key and return (User, UserApiKey) if valid, active, and unexpired.
    """
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None

    candidate_hash = hash_api_key(raw_key)
    stmt = select(UserApiKey).where(UserApiKey.key_hash == candidate_hash)
    record = (await session.exec(stmt)).first()
    if not record or not hmac.compare_digest(record.key_hash, candidate_hash):
        return None

    if not record.is_active:
        return None

    now = ts_now()
    if record.expires_at is not None:
        exp = (
            record.expires_at.replace(tzinfo=timezone.utc)
            if record.expires_at.tzinfo is None
            else record.expires_at
        )
        if exp <= now:
            return None

    user = await session.get(User, record.user_id)
    if not user or not user.is_active:
        return None

    # Throttle last_used_at updates to at most once every 5 minutes
    last_used = record.last_used_at
    if last_used is not None and last_used.tzinfo is None:
        last_used = last_used.replace(tzinfo=timezone.utc)
    if last_used is None or (now - last_used).total_seconds() >= 300:
        record.last_used_at = now
        session.add(record)
        await session.flush()

    return user, record
