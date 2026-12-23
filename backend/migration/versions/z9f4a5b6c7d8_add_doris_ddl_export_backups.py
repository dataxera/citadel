# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add doris table_scope, ddl metadata backup tables, and data export tables

Revision ID: z9f4a5b6c7d8
Revises: z9e3f4a5b6c7
Create Date: 2026-12-23 17:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "z9f4a5b6c7d8"
down_revision: Union[str, None] = "z9e3f4a5b6c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(conn: sa.Connection, table_name: str) -> bool:
    """Return True if the specified table exists."""
    return table_name in sa.inspect(conn).get_table_names()


def _has_column(conn: sa.Connection, table_name: str, column_name: str) -> bool:
    """Return True if the specified column exists on the given table."""
    return column_name in {c["name"] for c in sa.inspect(conn).get_columns(table_name)}


def upgrade() -> None:
    """Add table_scope columns to snapshot tables and create DDL/export backup tables."""
    conn = op.get_bind()

    for table in ("dxc_doris_backup_schedule", "dxc_doris_backup_record"):
        if _has_table(conn, table) and not _has_column(conn, table, "table_scope"):
            op.add_column(
                table,
                sa.Column("table_scope", sa.JSON(), nullable=True, server_default="{}"),
            )

    if not _has_table(conn, "dxc_doris_ddl_backup_schedule"):
        op.create_table(
            "dxc_doris_ddl_backup_schedule",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("uuid", sa.String(), nullable=False, unique=True),
            sa.Column("created", sa.DateTime(timezone=True), nullable=True),
            sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
            sa.Column("name", sa.String(), nullable=False, index=True),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("schedule", sa.String(), nullable=False, server_default="0 2 * * *"),
            sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_status", sa.String(), nullable=True),
            sa.Column(
                "repository_id",
                sa.Integer(),
                sa.ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
                nullable=False,
                index=True,
            ),
            sa.Column(
                "platform_id",
                sa.Integer(),
                sa.ForeignKey("dxc_doris_platform.id", ondelete="SET NULL"),
                nullable=True,
                index=True,
            ),
            sa.Column("preset", sa.String(), nullable=False, server_default="full_metadata"),
            sa.Column("databases", sa.String(), nullable=True),
            sa.Column("include_objects", sa.JSON(), nullable=True, server_default="{}"),
            sa.Column("retention_count", sa.Integer(), nullable=False, server_default="7"),
        )

    if not _has_table(conn, "dxc_doris_ddl_backup_record"):
        op.create_table(
            "dxc_doris_ddl_backup_record",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("uuid", sa.String(), nullable=False, unique=True),
            sa.Column("created", sa.DateTime(timezone=True), nullable=True),
            sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
            sa.Column("backup_identifier", sa.String(), nullable=False, index=True),
            sa.Column("source_platform_id", sa.Integer(), nullable=True, index=True),
            sa.Column("source_cluster_name", sa.String(), nullable=False, index=True),
            sa.Column("source_project_name", sa.String(), nullable=True),
            sa.Column("trigger_type", sa.String(), nullable=False, server_default="manual"),
            sa.Column("status", sa.String(), nullable=False, server_default="pending", index=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("metadata_json", sa.JSON(), nullable=True, server_default="{}"),
            sa.Column(
                "repository_id",
                sa.Integer(),
                sa.ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
                nullable=False,
                index=True,
            ),
            sa.Column("job_name", sa.String(), nullable=True),
            sa.Column("preset", sa.String(), nullable=False, server_default="full_metadata"),
            sa.Column("databases", sa.JSON(), nullable=True, server_default="[]"),
            sa.Column("include_objects", sa.JSON(), nullable=True, server_default="{}"),
            sa.Column("object_counts", sa.JSON(), nullable=True, server_default="{}"),
            sa.Column("s3_prefix", sa.String(), nullable=True),
        )

    if not _has_table(conn, "dxc_doris_export_schedule"):
        op.create_table(
            "dxc_doris_export_schedule",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("uuid", sa.String(), nullable=False, unique=True),
            sa.Column("created", sa.DateTime(timezone=True), nullable=True),
            sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
            sa.Column("name", sa.String(), nullable=False, index=True),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("schedule", sa.String(), nullable=False, server_default="0 2 * * *"),
            sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_status", sa.String(), nullable=True),
            sa.Column(
                "repository_id",
                sa.Integer(),
                sa.ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
                nullable=False,
                index=True,
            ),
            sa.Column(
                "platform_id",
                sa.Integer(),
                sa.ForeignKey("dxc_doris_platform.id", ondelete="SET NULL"),
                nullable=True,
                index=True,
            ),
            sa.Column("table_scope", sa.JSON(), nullable=True, server_default="{}"),
            sa.Column("file_format", sa.String(), nullable=False, server_default="parquet"),
            sa.Column("parallelism", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("retention_count", sa.Integer(), nullable=False, server_default="7"),
        )

    if not _has_table(conn, "dxc_doris_export_record"):
        op.create_table(
            "dxc_doris_export_record",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("uuid", sa.String(), nullable=False, unique=True),
            sa.Column("created", sa.DateTime(timezone=True), nullable=True),
            sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
            sa.Column("backup_identifier", sa.String(), nullable=False, index=True),
            sa.Column("source_platform_id", sa.Integer(), nullable=True, index=True),
            sa.Column("source_cluster_name", sa.String(), nullable=False, index=True),
            sa.Column("source_project_name", sa.String(), nullable=True),
            sa.Column("trigger_type", sa.String(), nullable=False, server_default="manual"),
            sa.Column("status", sa.String(), nullable=False, server_default="pending", index=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("metadata_json", sa.JSON(), nullable=True, server_default="{}"),
            sa.Column(
                "repository_id",
                sa.Integer(),
                sa.ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
                nullable=False,
                index=True,
            ),
            sa.Column("job_name", sa.String(), nullable=True),
            sa.Column("file_format", sa.String(), nullable=False, server_default="parquet"),
            sa.Column("tables", sa.JSON(), nullable=True, server_default="[]"),
            sa.Column("s3_prefix", sa.String(), nullable=True),
        )


def downgrade() -> None:
    """Drop DDL/export backup tables and remove table_scope columns."""
    conn = op.get_bind()
    for table in (
        "dxc_doris_export_record",
        "dxc_doris_export_schedule",
        "dxc_doris_ddl_backup_record",
        "dxc_doris_ddl_backup_schedule",
    ):
        if _has_table(conn, table):
            op.drop_table(table)

    for table in ("dxc_doris_backup_record", "dxc_doris_backup_schedule"):
        if _has_table(conn, table) and _has_column(conn, table, "table_scope"):
            op.drop_column(table, "table_scope")
