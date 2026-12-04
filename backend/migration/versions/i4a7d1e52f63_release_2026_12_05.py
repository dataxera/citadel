# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Release 2026-12-05: custom app, SMTP, platform versioning, and status updates

Revision ID: i4a7d1e52f63
Revises: 08254395e9bf
Create Date: 2026-12-05 00:38:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils
import sqlmodel
import sqlmodel.sql.sqltypes


# revision identifiers, used by Alembic.
revision: str = "i4a7d1e52f63"
down_revision: Union[str, Sequence[str], None] = "08254395e9bf"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Apply all schema changes from dev branch on top of initial release."""
    # Add kube_prometheus_stack status columns and pvs_details to dxc_k8s_cluster_status
    op.add_column(
        "dxc_k8s_cluster_status",
        sa.Column(
            "kube_prometheus_stack_installed",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.add_column(
        "dxc_k8s_cluster_status",
        sa.Column(
            "kube_prometheus_stack_version",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
        ),
    )
    op.add_column(
        "dxc_k8s_cluster_status",
        sa.Column(
            "pvs_details",
            sqlalchemy_utils.types.json.JSONType(),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
    )

    # Add sync_state column to dxc_project
    op.add_column(
        "dxc_project",
        sa.Column(
            "sync_state",
            sqlalchemy_utils.types.json.JSONType(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )

    # Remove redis_enabled column from dxc_airflow_platform
    op.drop_column("dxc_airflow_platform", "redis_enabled")

    # Create dxc_custom_app_platform and dxc_custom_app_platform_state tables
    op.create_table(
        "dxc_custom_app_platform",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sqlalchemy_utils.types.uuid.UUIDType(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("cluster_role", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "deployment_method",
            sa.Enum(
                "default",
                "prefer_same_node",
                "prefer_different_nodes",
                "require_different_nodes",
                "prefer_different_zones",
                "prefer_different_racks",
                name="platformdeploymentmethod",
                native_enum=False,
            ),
            server_default="default",
            nullable=False,
        ),
        sa.Column("container_url", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("http_port", sa.Integer(), nullable=False),
        sa.Column("replicas", sa.Integer(), nullable=False),
        sa.Column("command", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("args", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("env_vars", sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column("env_secrets", sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column("enable_load_balancer", sa.Boolean(), nullable=False),
        sa.Column(
            "load_balancer_ports",
            sqlalchemy_utils.types.json.JSONType(),
            nullable=False,
        ),
        sa.Column("cpu_request", sa.Float(), nullable=False),
        sa.Column("cpu_limit", sa.Float(), nullable=False),
        sa.Column("mem_request", sa.Float(), nullable=False),
        sa.Column("mem_limit", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index(
        op.f("ix_dxc_custom_app_platform_project_id"),
        "dxc_custom_app_platform",
        ["project_id"],
        unique=False,
    )

    op.create_table(
        "dxc_custom_app_platform_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sqlalchemy_utils.types.uuid.UUIDType(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("platform_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("message", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("last_heartbeat", sa.DateTime(timezone=True), nullable=True),
        sa.Column("node_ports", sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column(
            "cluster_nodes", sqlalchemy_utils.types.json.JSONType(), nullable=False
        ),
        sa.Column("extra_data", sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column("app_uri", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "load_balancer_ips", sqlalchemy_utils.types.json.JSONType(), nullable=False
        ),
        sa.ForeignKeyConstraint(["platform_id"], ["dxc_custom_app_platform.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_dxc_custom_app_platform_state_platform_id"),
        "dxc_custom_app_platform_state",
        ["platform_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_custom_app_platform_state_status"),
        "dxc_custom_app_platform_state",
        ["status"],
        unique=False,
    )

    # Create dxc_smtp_config table and link smtp_config_id on dxc_project
    op.create_table(
        "dxc_smtp_config",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sqlalchemy_utils.types.uuid.UUIDType(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("host", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("username", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("password", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("from_email", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("from_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("encryption", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("verify_ssl", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.add_column(
        "dxc_project",
        sa.Column("smtp_config_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_dxc_project_smtp_config_id",
        "dxc_project",
        "dxc_smtp_config",
        ["smtp_config_id"],
        ["id"],
    )

    # Create platform_version table and indexes
    op.create_table(
        "platform_version",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sqlalchemy_utils.types.uuid.UUIDType(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column(
            "service_type", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False
        ),
        sa.Column("platform_id", sa.Integer(), nullable=False),
        sa.Column(
            "platform_uuid", sqlalchemy_utils.types.uuid.UUIDType(), nullable=False
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "action", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False
        ),
        sa.Column("snapshot", sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column(
            "changed_fields", sqlalchemy_utils.types.json.JSONType(), nullable=False
        ),
        sa.Column(
            "change_summary", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=True
        ),
        sa.Column(
            "created_by", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=True
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "service_type",
            "platform_id",
            "version",
            name="uq_platform_version_instance",
        ),
    )
    op.create_index(
        op.f("ix_platform_version_project_id"),
        "platform_version",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_platform_version_service_type"),
        "platform_version",
        ["service_type"],
        unique=False,
    )
    op.create_index(
        op.f("ix_platform_version_platform_id"),
        "platform_version",
        ["platform_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_platform_version_platform_uuid"),
        "platform_version",
        ["platform_uuid"],
        unique=False,
    )
    op.create_index(
        op.f("ix_platform_version_version"),
        "platform_version",
        ["version"],
        unique=False,
    )


def downgrade() -> None:
    """Revert all schema changes from dev branch back to initial release."""
    # Drop platform_version table and indexes
    op.drop_index(op.f("ix_platform_version_version"), table_name="platform_version")
    op.drop_index(
        op.f("ix_platform_version_platform_uuid"), table_name="platform_version"
    )
    op.drop_index(
        op.f("ix_platform_version_platform_id"), table_name="platform_version"
    )
    op.drop_index(
        op.f("ix_platform_version_service_type"), table_name="platform_version"
    )
    op.drop_index(op.f("ix_platform_version_project_id"), table_name="platform_version")
    op.drop_table("platform_version")

    # Remove smtp_config_id from dxc_project and drop dxc_smtp_config table
    op.drop_constraint(
        "fk_dxc_project_smtp_config_id",
        "dxc_project",
        type_="foreignkey",
    )
    op.drop_column("dxc_project", "smtp_config_id")
    op.drop_table("dxc_smtp_config")

    # Drop dxc_custom_app_platform_state and dxc_custom_app_platform tables
    op.drop_index(
        op.f("ix_dxc_custom_app_platform_state_status"),
        table_name="dxc_custom_app_platform_state",
    )
    op.drop_index(
        op.f("ix_dxc_custom_app_platform_state_platform_id"),
        table_name="dxc_custom_app_platform_state",
    )
    op.drop_table("dxc_custom_app_platform_state")
    op.drop_index(
        op.f("ix_dxc_custom_app_platform_project_id"),
        table_name="dxc_custom_app_platform",
    )
    op.drop_table("dxc_custom_app_platform")

    # Restore redis_enabled column to dxc_airflow_platform
    op.add_column(
        "dxc_airflow_platform",
        sa.Column(
            "redis_enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
    )

    # Remove sync_state column from dxc_project
    op.drop_column("dxc_project", "sync_state")

    # Remove pvs_details and kube_prometheus_stack status columns from dxc_k8s_cluster_status
    op.drop_column("dxc_k8s_cluster_status", "pvs_details")
    op.drop_column("dxc_k8s_cluster_status", "kube_prometheus_stack_version")
    op.drop_column("dxc_k8s_cluster_status", "kube_prometheus_stack_installed")
