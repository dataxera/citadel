# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add db_object_metadata and db_metadata_sync_state tables

Revision ID: z9g5a6b7c8d9
Revises: z9f4a5b6c7d8
Create Date: 2026-12-23 22:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "z9g5a6b7c8d9"
down_revision: Union[str, None] = "z9f4a5b6c7d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(conn: sa.Connection, table_name: str) -> bool:
    """Return True if the specified table exists."""
    return table_name in sa.inspect(conn).get_table_names()


def upgrade() -> None:
    """Create generic DB object metadata snapshot and sync state tables."""
    conn = op.get_bind()

    if not _has_table(conn, "db_object_metadata"):
        op.create_table(
            "db_object_metadata",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("source_type", sa.String(length=64), nullable=False),
            sa.Column("source_id", sa.Integer(), nullable=False),
            sa.Column("object_type", sa.String(length=32), nullable=False),
            sa.Column("catalog", sa.String(length=255), nullable=True),
            sa.Column("database", sa.String(length=255), nullable=True),
            sa.Column("schema", sa.String(length=255), nullable=True),
            sa.Column("table", sa.String(length=255), nullable=True),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("table_type", sa.String(length=64), nullable=True),
            sa.Column("full_path", sa.String(length=1024), nullable=False),
            sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_db_object_metadata_source_type", "db_object_metadata", ["source_type"])
        op.create_index("ix_db_object_metadata_source_id", "db_object_metadata", ["source_id"])
        op.create_index("ix_db_object_metadata_object_type", "db_object_metadata", ["object_type"])
        op.create_index("ix_db_object_metadata_name", "db_object_metadata", ["name"])
        op.create_index("ix_db_object_metadata_full_path", "db_object_metadata", ["full_path"])
        op.create_index(
            "ix_db_obj_meta_source_type",
            "db_object_metadata",
            ["source_type", "source_id", "object_type"],
        )
        op.create_index(
            "ix_db_obj_meta_source_path",
            "db_object_metadata",
            ["source_type", "source_id", "full_path"],
        )

    if not _has_table(conn, "db_metadata_sync_state"):
        op.create_table(
            "db_metadata_sync_state",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("source_type", sa.String(length=64), nullable=False),
            sa.Column("source_id", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="idle"),
            sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_error", sa.String(length=1024), nullable=True),
            sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("source_type", "source_id", name="uq_db_meta_sync_source"),
        )
        op.create_index("ix_db_metadata_sync_state_source_type", "db_metadata_sync_state", ["source_type"])
        op.create_index("ix_db_metadata_sync_state_source_id", "db_metadata_sync_state", ["source_id"])


def downgrade() -> None:
    """Drop DB object metadata snapshot and sync state tables."""
    conn = op.get_bind()
    if _has_table(conn, "db_metadata_sync_state"):
        op.drop_table("db_metadata_sync_state")
    if _has_table(conn, "db_object_metadata"):
        op.drop_table("db_object_metadata")
