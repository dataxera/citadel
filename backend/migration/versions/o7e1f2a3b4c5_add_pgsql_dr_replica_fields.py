# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add pgsql dr replica fields

Revision ID: o7e1f2a3b4c5
Revises: n6d0e1f2a3b4
Create Date: 2026-12-16 21:55:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "o7e1f2a3b4c5"
down_revision: Union[str, Sequence[str], None] = "n6d0e1f2a3b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add DR replica columns to dxc_pgsql_platform."""
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column(
            "is_replica",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column(
            "replica_source_id",
            sa.Integer(),
            sa.ForeignKey("dxc_pgsql_platform.id"),
            nullable=True,
        ),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column(
            "replication_mode",
            sa.String(length=32),
            nullable=False,
            server_default="object_store",
        ),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("replica_source_host", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column(
            "replica_source_port",
            sa.Integer(),
            nullable=False,
            server_default="5432",
        ),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("promoted_from_id", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    """Remove DR replica columns from dxc_pgsql_platform."""
    op.drop_column("dxc_pgsql_platform", "promoted_from_id")
    op.drop_column("dxc_pgsql_platform", "replica_source_port")
    op.drop_column("dxc_pgsql_platform", "replica_source_host")
    op.drop_column("dxc_pgsql_platform", "replication_mode")
    op.drop_column("dxc_pgsql_platform", "replica_source_id")
    op.drop_column("dxc_pgsql_platform", "is_replica")
