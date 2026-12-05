# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add dxc_data_platform table for deployed blueprint suites

Revision ID: p1a3c5e79b02
Revises: n9f2c6d07e18
Create Date: 2026-12-05 22:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils


# revision identifiers, used by Alembic.
revision: str = "p1a3c5e79b02"
down_revision: Union[str, Sequence[str], None] = "n9f2c6d07e18"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create dxc_data_platform table."""
    op.create_table(
        "dxc_data_platform",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=True),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("blueprint_id", sa.String(), nullable=False),
        sa.Column("size_preset", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=False),
        sa.Column("services", sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index(
        op.f("ix_dxc_data_platform_project_id"),
        "dxc_data_platform",
        ["project_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop dxc_data_platform table."""
    op.drop_index(op.f("ix_dxc_data_platform_project_id"), table_name="dxc_data_platform")
    op.drop_table("dxc_data_platform")
