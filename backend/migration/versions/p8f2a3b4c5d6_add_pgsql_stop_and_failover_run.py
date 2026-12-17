# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add pgsql is_stopped and background task run tracker

Revision ID: p8f2a3b4c5d6
Revises: o7e1f2a3b4c5
Create Date: 2026-12-17 19:46:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "p8f2a3b4c5d6"
down_revision: Union[str, Sequence[str], None] = "o7e1f2a3b4c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add is_stopped to dxc_pgsql_platform and create dxc_background_task_run table."""
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column(
            "is_stopped",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.create_table(
        "dxc_background_task_run",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.Integer(), nullable=False),
        sa.Column("related_resource_type", sa.String(length=64), nullable=True),
        sa.Column("related_resource_id", sa.Integer(), nullable=True),
        sa.Column("resource_name", sa.String(length=255), nullable=True),
        sa.Column(
            "operation",
            sa.String(length=64),
            nullable=False,
            server_default="run",
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="in_progress",
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("context", sa.JSON(), nullable=False),
        sa.Column("triggered_by", sa.String(length=255), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_dxc_background_task_run_task_type",
        "dxc_background_task_run",
        ["task_type"],
    )
    op.create_index(
        "ix_dxc_background_task_run_resource_type",
        "dxc_background_task_run",
        ["resource_type"],
    )
    op.create_index(
        "ix_dxc_background_task_run_resource_id",
        "dxc_background_task_run",
        ["resource_id"],
    )
    op.create_index(
        "ix_dxc_background_task_run_related_resource_type",
        "dxc_background_task_run",
        ["related_resource_type"],
    )
    op.create_index(
        "ix_dxc_background_task_run_related_resource_id",
        "dxc_background_task_run",
        ["related_resource_id"],
    )
    op.create_index(
        "ix_dxc_background_task_run_status",
        "dxc_background_task_run",
        ["status"],
    )


def downgrade() -> None:
    """Drop dxc_background_task_run table and remove is_stopped from dxc_pgsql_platform."""
    op.drop_index(
        "ix_dxc_background_task_run_status", table_name="dxc_background_task_run"
    )
    op.drop_index(
        "ix_dxc_background_task_run_related_resource_id",
        table_name="dxc_background_task_run",
    )
    op.drop_index(
        "ix_dxc_background_task_run_related_resource_type",
        table_name="dxc_background_task_run",
    )
    op.drop_index(
        "ix_dxc_background_task_run_resource_id", table_name="dxc_background_task_run"
    )
    op.drop_index(
        "ix_dxc_background_task_run_resource_type",
        table_name="dxc_background_task_run",
    )
    op.drop_index(
        "ix_dxc_background_task_run_task_type", table_name="dxc_background_task_run"
    )
    op.drop_table("dxc_background_task_run")
    op.drop_column("dxc_pgsql_platform", "is_stopped")
