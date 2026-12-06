# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add dxc_installation_identity table

Revision ID: v7a9c1e35b68
Revises: u6f8b0d24a57
Create Date: 2026-12-06 15:23:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils


# revision identifiers, used by Alembic.
revision: str = "v7a9c1e35b68"
down_revision: Union[str, Sequence[str], None] = "u6f8b0d24a57"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create dxc_installation_identity table."""
    op.create_table(
        "dxc_installation_identity",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sqlalchemy_utils.UUIDType(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("installation_id", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("installation_id"),
    )
    op.create_index(
        "ix_dxc_installation_identity_installation_id",
        "dxc_installation_identity",
        ["installation_id"],
    )


def downgrade() -> None:
    """Drop dxc_installation_identity table."""
    op.drop_index(
        "ix_dxc_installation_identity_installation_id",
        table_name="dxc_installation_identity",
    )
    op.drop_table("dxc_installation_identity")
