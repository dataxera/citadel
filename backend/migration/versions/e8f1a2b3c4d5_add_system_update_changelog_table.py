# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add system update changelog cache table

Revision ID: e8f1a2b3c4d5
Revises: a7c9e2f4b810
Create Date: 2026-12-31 23:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils


# revision identifiers, used by Alembic.
revision: str = "e8f1a2b3c4d5"
down_revision: Union[str, Sequence[str], None] = "a7c9e2f4b810"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create dxc_system_update_changelog table for caching GitHub release notes."""
    op.create_table(
        "dxc_system_update_changelog",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "uuid", sqlalchemy_utils.types.uuid.UUIDType(binary=False), nullable=False
        ),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.String(length=128), nullable=False),
        sa.Column("repo", sa.String(length=255), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("release_date", sa.String(length=64), nullable=True),
        sa.Column("html_url", sa.String(length=512), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_dxc_system_update_changelog_version"),
        "dxc_system_update_changelog",
        ["version"],
        unique=True,
    )


def downgrade() -> None:
    """Drop dxc_system_update_changelog table."""
    op.drop_index(
        op.f("ix_dxc_system_update_changelog_version"),
        table_name="dxc_system_update_changelog",
    )
    op.drop_table("dxc_system_update_changelog")
