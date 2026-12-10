# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add user api key table

Revision ID: l4b8c9d0e1f2
Revises: k3a7b8c9d0e1
Create Date: 2026-12-10 23:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils


# revision identifiers, used by Alembic.
revision: str = "l4b8c9d0e1f2"
down_revision: Union[str, Sequence[str], None] = "k3a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create dxc_user_api_key table."""
    op.create_table(
        "dxc_user_api_key",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "uuid",
            sqlalchemy_utils.types.uuid.UUIDType(binary=False),
            nullable=False,
        ),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("key_prefix", sa.String(length=16), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("read_only", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["dxc_user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "name", name="uq_dxc_user_api_key_user_name"),
    )
    op.create_index(
        op.f("ix_dxc_user_api_key_user_id"),
        "dxc_user_api_key",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_user_api_key_key_prefix"),
        "dxc_user_api_key",
        ["key_prefix"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_user_api_key_key_hash"),
        "dxc_user_api_key",
        ["key_hash"],
        unique=True,
    )


def downgrade() -> None:
    """Drop dxc_user_api_key table."""
    op.drop_index(op.f("ix_dxc_user_api_key_key_hash"), table_name="dxc_user_api_key")
    op.drop_index(op.f("ix_dxc_user_api_key_key_prefix"), table_name="dxc_user_api_key")
    op.drop_index(op.f("ix_dxc_user_api_key_user_id"), table_name="dxc_user_api_key")
    op.drop_table("dxc_user_api_key")
