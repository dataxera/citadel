# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from sqlmodel import SQLModel, Field, Column
from sqlalchemy.orm import declared_attr
from sqlalchemy import UniqueConstraint
from typing import Any, Optional, Annotated, AsyncIterator, TypeVar
from pydantic import AfterValidator, ValidationError
from uuid import UUID
from uuid_extensions import uuid7
from datetime import datetime, timezone
from sqlalchemy_utils import UUIDType
from sqlalchemy import DateTime, String
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.ext.asyncio import AsyncEngine as SAAsyncEngine
from sqlalchemy.ext.asyncio import AsyncConnection as SAAsyncConnection
from sqlmodel.ext.asyncio.session import AsyncSession as SQLModelAsyncSession
from fastapi import Depends
import asyncio
import sys
import pendulum
import re
from ..config import settings


def ts_now():
    tz = pendulum.timezone(settings.timezone)
    return datetime.now(tz=tz)


def is_valid_name(name: str) -> str:
    if not name:
        raise ValueError("Name cannot be empty")
    if not re.match(r"^[a-z0-9\-#]+$", name):
        raise ValueError("Name can only contain lowercase letters, numbers, and dash")
    if len(name) > 32:
        raise ValueError("Name cannot be longer than 32 characters")
    return name


class Base(SQLModel):
    id: Optional[int] = Field(default=None, primary_key=True)
    uuid: UUID = Field(default_factory=uuid7, sa_type=UUIDType())
    created: datetime = Field(default_factory=ts_now, sa_type=DateTime(timezone=True))
    modified: datetime = Field(default_factory=ts_now, sa_type=DateTime(timezone=True))


class NamedBase(Base):
    name: Annotated[str, AfterValidator(is_valid_name)] = Field(
        sa_type=String(length=32)
    )
    title: str = Field(sa_type=String(length=500))

    @declared_attr
    def __table_args__(cls):
        return (UniqueConstraint("name"),)


_engine: Optional[SAAsyncEngine] = None


def get_engine() -> SAAsyncEngine:
    global _engine
    kwargs = {
        "pool_pre_ping": settings.db_pool_pre_ping,
        "pool_recycle": settings.db_pool_recycle,
    }
    if "sqlite" not in settings.db_async_uri:
        kwargs["pool_size"] = settings.db_pool_size
        kwargs["max_overflow"] = settings.db_max_overflow
        kwargs["pool_timeout"] = settings.db_pool_timeout

    if "pytest" in sys.modules:
        return create_async_engine(settings.db_async_uri, **kwargs)
    if _engine is None:
        _engine = create_async_engine(settings.db_async_uri, **kwargs)
    return _engine


def clear_engine():
    global _engine
    _engine = None


AsyncEngine = Annotated[SAAsyncEngine, Depends(get_engine)]


async def get_connection(
    engine: SAAsyncEngine = Depends(get_engine),
) -> AsyncIterator[SAAsyncConnection]:
    async with engine.connect() as conn:
        yield conn


AsyncConnection = Annotated[SAAsyncConnection, Depends(get_connection)]


async def get_session(
    engine: SAAsyncEngine = Depends(get_engine),
) -> AsyncIterator[SQLModelAsyncSession]:
    async with SQLModelAsyncSession(engine) as session:
        yield session
        await session.commit()


AsyncSession = Annotated[
    SQLModelAsyncSession, Depends(get_session, scope="function")
]


_ModelT = TypeVar("_ModelT", bound=SQLModel)


def copy_model_with_updates(model: _ModelT, updates: dict[str, Any]) -> _ModelT:
    """Return a copy of the model with updated fields, falling back to model_copy on ValidationError."""
    model_dict = model.model_dump()
    for field, value in updates.items():
        if field in model_dict:
            model_dict[field] = value
    try:
        return model.__class__.model_validate(model_dict)
    except ValidationError:
        return model.model_copy(update=updates)
