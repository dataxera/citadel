# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime
from typing import Optional

import sqlalchemy as sa
from sqlmodel import Field, SQLModel

from citadel.fw.model import ts_now


class DbObjectMetadata(SQLModel, table=True):
    """Generic cached database object snapshot row shared across RDBMS and lakehouse engines."""

    __tablename__ = "db_object_metadata"
    __table_args__ = (
        sa.Index("ix_db_obj_meta_source_type", "source_type", "source_id", "object_type"),
        sa.Index("ix_db_obj_meta_source_path", "source_type", "source_id", "full_path"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    source_type: str = Field(max_length=64, index=True)
    source_id: int = Field(index=True)
    object_type: str = Field(max_length=32, index=True)  # catalog | database | schema | table
    catalog: Optional[str] = Field(default=None, max_length=255)
    database: Optional[str] = Field(default=None, max_length=255)
    schema_name: Optional[str] = Field(default=None, max_length=255, sa_column_kwargs={"name": "schema"})
    table_name: Optional[str] = Field(default=None, max_length=255, sa_column_kwargs={"name": "table"})
    name: str = Field(max_length=255, index=True)
    table_type: Optional[str] = Field(default=None, max_length=64)
    full_path: str = Field(max_length=1024, index=True)
    synced_at: datetime = Field(
        default_factory=ts_now,
        sa_column=sa.Column(sa.DateTime(timezone=True), nullable=False),
    )


class DbMetadataSyncState(SQLModel, table=True):
    """Tracks snapshot sync status and timestamps per (source_type, source_id)."""

    __tablename__ = "db_metadata_sync_state"
    __table_args__ = (
        sa.UniqueConstraint("source_type", "source_id", name="uq_db_meta_sync_source"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    source_type: str = Field(max_length=64, index=True)
    source_id: int = Field(index=True)
    status: str = Field(default="idle", max_length=32)  # idle | syncing | failed
    row_count: int = Field(default=0)
    last_error: Optional[str] = Field(default=None, max_length=1024)
    last_synced_at: Optional[datetime] = Field(
        default=None,
        sa_column=sa.Column(sa.DateTime(timezone=True), nullable=True),
    )
