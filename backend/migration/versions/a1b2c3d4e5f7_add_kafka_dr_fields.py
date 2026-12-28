# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add DR replication fields to dxc_kafka_platform

Revision ID: a1b2c3d4e5f7
Revises: z9g5a6b7c8d9
Create Date: 2026-12-28 14:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, None] = "z9g5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add MirrorMaker 2 disaster recovery columns to dxc_kafka_platform."""
    op.add_column(
        "dxc_kafka_platform",
        sa.Column(
            "is_replica",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column("replica_source_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column(
            "replication_policy",
            sa.String(),
            nullable=False,
            server_default=sa.text("'identity'"),
        ),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column("replica_source_bootstrap", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column(
            "topics_pattern",
            sa.String(),
            nullable=False,
            server_default=sa.text("'.*'"),
        ),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column(
            "topics_exclude_pattern",
            sa.String(),
            nullable=False,
            server_default=sa.text("'.*[\\-\\.]internal,.*\\.replica,__.*,mm2-.*'"),
        ),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column(
            "groups_pattern",
            sa.String(),
            nullable=False,
            server_default=sa.text("'.*'"),
        ),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column(
            "groups_exclude_pattern",
            sa.String(),
            nullable=False,
            server_default=sa.text("'console-consumer-.*,connect-.*,__.*'"),
        ),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column(
            "sync_group_offsets",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column(
            "mm2_replicas",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column("promoted_from_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_dxc_kafka_platform_replica_source_id",
        "dxc_kafka_platform",
        "dxc_kafka_platform",
        ["replica_source_id"],
        ["id"],
    )


def downgrade() -> None:
    """Remove MirrorMaker 2 disaster recovery columns from dxc_kafka_platform."""
    op.drop_constraint(
        "fk_dxc_kafka_platform_replica_source_id",
        "dxc_kafka_platform",
        type_="foreignkey",
    )
    op.drop_column("dxc_kafka_platform", "promoted_from_id")
    op.drop_column("dxc_kafka_platform", "mm2_replicas")
    op.drop_column("dxc_kafka_platform", "sync_group_offsets")
    op.drop_column("dxc_kafka_platform", "groups_exclude_pattern")
    op.drop_column("dxc_kafka_platform", "groups_pattern")
    op.drop_column("dxc_kafka_platform", "topics_exclude_pattern")
    op.drop_column("dxc_kafka_platform", "topics_pattern")
    op.drop_column("dxc_kafka_platform", "replica_source_bootstrap")
    op.drop_column("dxc_kafka_platform", "replication_policy")
    op.drop_column("dxc_kafka_platform", "replica_source_id")
    op.drop_column("dxc_kafka_platform", "is_replica")
