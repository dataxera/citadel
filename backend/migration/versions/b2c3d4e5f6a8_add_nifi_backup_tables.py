# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add Apache NiFi backup repository, schedule, and record tables.

Revision ID: b2c3d4e5f6a8
Revises: a1b2c3d4e5f7
Create Date: 2026-12-28 23:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a8"
down_revision: Union[str, None] = "a1b2c3d4e5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create NiFi backup repository, schedule, and record tables."""
    op.create_table(
        "dxc_nifi_backup_repo",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=True),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("title", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("s3_storage_id", sa.Integer(), nullable=False),
        sa.Column(
            "backup_destination", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.Column(
            "retention_policy",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default="30d",
        ),
        sa.ForeignKeyConstraint(["s3_storage_id"], ["dxc_s3_storage.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_repo_uuid"),
        "dxc_nifi_backup_repo",
        ["uuid"],
        unique=True,
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_repo_s3_storage_id"),
        "dxc_nifi_backup_repo",
        ["s3_storage_id"],
        unique=False,
    )

    op.create_table(
        "dxc_nifi_backup_schedule",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=True),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "schedule",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default="0 2 * * *",
        ),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("platform_id", sa.Integer(), nullable=True),
        sa.Column(
            "process_group_ids", sqlalchemy_utils.types.json.JSONType(), nullable=False
        ),
        sa.Column(
            "include_referenced_services",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column(
            "retention_policy", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.ForeignKeyConstraint(
            ["platform_id"], ["dxc_nifi_platform.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"], ["dxc_nifi_backup_repo.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_schedule_uuid"),
        "dxc_nifi_backup_schedule",
        ["uuid"],
        unique=True,
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_schedule_name"),
        "dxc_nifi_backup_schedule",
        ["name"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_schedule_repository_id"),
        "dxc_nifi_backup_schedule",
        ["repository_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_schedule_platform_id"),
        "dxc_nifi_backup_schedule",
        ["platform_id"],
        unique=False,
    )

    op.create_table(
        "dxc_nifi_backup_record",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=True),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "backup_identifier", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.Column("source_platform_id", sa.Integer(), nullable=True),
        sa.Column(
            "source_cluster_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.Column(
            "source_project_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column(
            "trigger_type",
            sa.String(),
            nullable=False,
            server_default="manual",
        ),
        sa.Column(
            "status",
            sa.String(),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "metadata_json", sqlalchemy_utils.types.json.JSONType(), nullable=False
        ),
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("job_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "include_referenced_services",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column(
            "process_groups", sqlalchemy_utils.types.json.JSONType(), nullable=False
        ),
        sa.Column("s3_prefix", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("nifi_version", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "sensitive_props_warning",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"], ["dxc_nifi_backup_repo.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_record_uuid"),
        "dxc_nifi_backup_record",
        ["uuid"],
        unique=True,
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_record_backup_identifier"),
        "dxc_nifi_backup_record",
        ["backup_identifier"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_record_source_platform_id"),
        "dxc_nifi_backup_record",
        ["source_platform_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_record_source_cluster_name"),
        "dxc_nifi_backup_record",
        ["source_cluster_name"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_record_status"),
        "dxc_nifi_backup_record",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_nifi_backup_record_repository_id"),
        "dxc_nifi_backup_record",
        ["repository_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop NiFi backup repository, schedule, and record tables."""
    op.drop_table("dxc_nifi_backup_record")
    op.drop_table("dxc_nifi_backup_schedule")
    op.drop_table("dxc_nifi_backup_repo")
