# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Consolidate to single cluster LoadBalancer and add default_ingress_domain to k8s_cluster

Revision ID: c8f5a0b3d2e1
Revises: b7e4f9a2c1d0
Create Date: 2026-12-31 09:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c8f5a0b3d2e1"
down_revision: Union[str, None] = "b7e4f9a2c1d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add default_ingress_domain to dxc_k8s_cluster and drop per-service LoadBalancer columns."""
    op.add_column(
        "dxc_k8s_cluster",
        sa.Column("default_ingress_domain", sa.String(length=255), nullable=True),
    )

    op.drop_column("dxc_pgsql_platform", "enable_loadbalancer")
    op.drop_column("dxc_trino_platform", "enable_loadbalancer")
    op.drop_column("dxc_kafka_platform", "enable_loadbalancer")
    op.drop_column("dxc_kafka_platform_state", "kafka_external_url")
    op.drop_column("dxc_custom_app_platform", "enable_load_balancer")
    op.drop_column("dxc_custom_app_platform", "load_balancer_ports")
    op.drop_column("dxc_custom_app_platform_state", "load_balancer_ips")


def downgrade() -> None:
    """Restore per-service LoadBalancer columns and drop default_ingress_domain from dxc_k8s_cluster."""
    op.add_column(
        "dxc_custom_app_platform_state",
        sa.Column("load_balancer_ips", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "dxc_custom_app_platform",
        sa.Column("load_balancer_ports", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "dxc_custom_app_platform",
        sa.Column("enable_load_balancer", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "dxc_kafka_platform_state",
        sa.Column("kafka_external_url", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column("enable_loadbalancer", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "dxc_trino_platform",
        sa.Column("enable_loadbalancer", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("enable_loadbalancer", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )

    op.drop_column("dxc_k8s_cluster", "default_ingress_domain")
