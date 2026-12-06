# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Release 2026-12-06: data platforms, trino/hms updates, licensing, and cluster metadata

Revision ID: x9c1e3a57d80
Revises: n9f2c6d07e18
Create Date: 2026-12-06 17:02:47.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils


# revision identifiers, used by Alembic.
revision: str = "x9c1e3a57d80"
down_revision: Union[str, Sequence[str], None] = "n9f2c6d07e18"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Apply release schema changes for data platforms, licensing, and cluster metadata."""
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
        sa.Column(
            "deploy_state",
            sqlalchemy_utils.types.json.JSONType(),
            nullable=False,
            server_default="{}",
        ),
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

    op.add_column(
        "dxc_trino_platform",
        sa.Column(
            "enable_loadbalancer",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )

    with op.batch_alter_table("dxc_hive_metastore_platform") as batch_op:
        batch_op.alter_column(
            "s3_storage_id",
            existing_type=sa.Integer(),
            nullable=False,
        )

    op.add_column(
        "dxc_user",
        sa.Column(
            "license_accepted",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "dxc_user",
        sa.Column(
            "license_accepted_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "dxc_user",
        sa.Column(
            "license_accepted_edition",
            sa.String(),
            nullable=True,
        ),
    )

    op.create_table(
        "dxc_enterprise_license",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sqlalchemy_utils.UUIDType(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("license_id", sa.String(), nullable=False),
        sa.Column("customer_name", sa.String(), nullable=False),
        sa.Column("customer_email", sa.String(), nullable=True),
        sa.Column("order_ref", sa.String(), nullable=True),
        sa.Column("edition", sa.String(), nullable=False),
        sa.Column("licensed_vcpu", sa.Integer(), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("not_before", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_license", sa.Text(), nullable=False),
        sa.Column("uploaded_by", sa.String(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "clusters",
            sqlalchemy_utils.JSONType(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dxc_enterprise_license_license_id", "dxc_enterprise_license", ["license_id"])
    op.create_index("ix_dxc_enterprise_license_is_active", "dxc_enterprise_license", ["is_active"])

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

    op.add_column(
        "dxc_k8s_cluster",
        sa.Column(
            "environment",
            sa.String(length=32),
            nullable=False,
            server_default="production",
        ),
    )

    op.add_column(
        "dxc_k8s_cluster_status",
        sa.Column("cluster_uid", sa.String(), nullable=True),
    )
    op.create_index(
        "ix_dxc_k8s_cluster_status_cluster_uid",
        "dxc_k8s_cluster_status",
        ["cluster_uid"],
    )


def downgrade() -> None:
    """Revert release schema changes in exact reverse order."""
    op.drop_index(
        "ix_dxc_k8s_cluster_status_cluster_uid",
        table_name="dxc_k8s_cluster_status",
    )
    op.drop_column("dxc_k8s_cluster_status", "cluster_uid")

    op.drop_column("dxc_k8s_cluster", "environment")

    op.drop_index(
        "ix_dxc_installation_identity_installation_id",
        table_name="dxc_installation_identity",
    )
    op.drop_table("dxc_installation_identity")

    op.drop_index("ix_dxc_enterprise_license_is_active", table_name="dxc_enterprise_license")
    op.drop_index("ix_dxc_enterprise_license_license_id", table_name="dxc_enterprise_license")
    op.drop_table("dxc_enterprise_license")

    op.drop_column("dxc_user", "license_accepted_edition")
    op.drop_column("dxc_user", "license_accepted_at")
    op.drop_column("dxc_user", "license_accepted")

    with op.batch_alter_table("dxc_hive_metastore_platform") as batch_op:
        batch_op.alter_column(
            "s3_storage_id",
            existing_type=sa.Integer(),
            nullable=True,
        )

    op.drop_column("dxc_trino_platform", "enable_loadbalancer")

    op.drop_index(op.f("ix_dxc_data_platform_project_id"), table_name="dxc_data_platform")
    op.drop_table("dxc_data_platform")
