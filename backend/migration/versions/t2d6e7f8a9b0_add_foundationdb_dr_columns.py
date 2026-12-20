# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add disaster recovery columns to dxc_foundationdb_platform

Revision ID: t2d6e7f8a9b0
Revises: s1c5d6e7f8a9
Create Date: 2026-12-20 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "t2d6e7f8a9b0"
down_revision: Union[str, None] = "s1c5d6e7f8a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add DR replication configuration columns to dxc_foundationdb_platform."""
    with op.batch_alter_table("dxc_foundationdb_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_replica",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column("replica_source_id", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "dr_tag",
                sa.String(),
                nullable=False,
                server_default="default",
            )
        )
        batch_op.add_column(
            sa.Column(
                "dr_agent_count",
                sa.Integer(),
                nullable=False,
                server_default="2",
            )
        )
        batch_op.add_column(
            sa.Column("replica_source_connection_string", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("promoted_from_id", sa.Integer(), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_fdb_replica_source_id",
            "dxc_foundationdb_platform",
            ["replica_source_id"],
            ["id"],
        )


def downgrade() -> None:
    """Remove DR replication configuration columns from dxc_foundationdb_platform."""
    with op.batch_alter_table("dxc_foundationdb_platform", schema=None) as batch_op:
        batch_op.drop_constraint("fk_fdb_replica_source_id", type_="foreignkey")
        batch_op.drop_column("promoted_from_id")
        batch_op.drop_column("replica_source_connection_string")
        batch_op.drop_column("dr_agent_count")
        batch_op.drop_column("dr_tag")
        batch_op.drop_column("replica_source_id")
        batch_op.drop_column("is_replica")
