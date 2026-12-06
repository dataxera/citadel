# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add cluster_uid to dxc_k8s_cluster_status and clusters to dxc_enterprise_license

Revision ID: x9c1e3a57d80
Revises: w8b0d2f46c79
Create Date: 2026-12-06 16:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils


# revision identifiers, used by Alembic.
revision: str = "x9c1e3a57d80"
down_revision: Union[str, Sequence[str], None] = "w8b0d2f46c79"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add cluster_uid column to dxc_k8s_cluster_status and clusters column to dxc_enterprise_license."""
    op.add_column(
        "dxc_k8s_cluster_status",
        sa.Column("cluster_uid", sa.String(), nullable=True),
    )
    op.create_index(
        "ix_dxc_k8s_cluster_status_cluster_uid",
        "dxc_k8s_cluster_status",
        ["cluster_uid"],
    )
    op.add_column(
        "dxc_enterprise_license",
        sa.Column(
            "clusters",
            sqlalchemy_utils.JSONType(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )


def downgrade() -> None:
    """Remove cluster_uid and clusters columns."""
    op.drop_column("dxc_enterprise_license", "clusters")
    op.drop_index(
        "ix_dxc_k8s_cluster_status_cluster_uid",
        table_name="dxc_k8s_cluster_status",
    )
    op.drop_column("dxc_k8s_cluster_status", "cluster_uid")
