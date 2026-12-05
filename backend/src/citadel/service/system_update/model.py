# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, String, Text
from sqlmodel import Field

from citadel.config import settings
from citadel.fw.model import Base, ts_now


class SystemUpdateConfig(Base, table=True):
    """Singleton configuration for system update checks and release channel."""

    __tablename__ = "dxc_system_update_config"

    channel: str = Field(
        default=settings.update_channel,
        sa_type=String(length=32),
    )
    check_interval_seconds: int = Field(
        default=settings.update_check_interval_seconds
    )


class SystemUpdateRecord(Base, table=True):
    """Audit record for manual Citadel Helm upgrade jobs."""

    __tablename__ = "dxc_system_update_record"

    from_version: str = Field(sa_type=String(length=128))
    target_version: str = Field(sa_type=String(length=128))
    status: str = Field(default="pending", sa_type=String(length=32))
    job_name: Optional[str] = Field(default=None, sa_type=String(length=255))
    namespace: Optional[str] = Field(default=None, sa_type=String(length=255))
    triggered_by: str = Field(sa_type=String(length=128))
    message: Optional[str] = Field(default=None, sa_type=Text())
    started_at: datetime = Field(
        default_factory=ts_now,
        sa_type=DateTime(timezone=True),
    )
    completed_at: Optional[datetime] = Field(
        default=None,
        sa_type=DateTime(timezone=True),
    )
