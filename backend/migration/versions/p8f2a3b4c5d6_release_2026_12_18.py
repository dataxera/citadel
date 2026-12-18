# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Release migration: PostgreSQL backup/restore, encryption, DR replica, stop/start, and background task run tracker

Revision ID: p8f2a3b4c5d6
Revises: l4b8c9d0e1f2
Create Date: 2026-12-18 15:20:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "p8f2a3b4c5d6"
down_revision: Union[str, Sequence[str], None] = "l4b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Apply schema changes for PostgreSQL restore, backup encryption, DR replicas, stop/start, and background task runs."""
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("restore_source_cluster", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("restore_backup_destination", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("restore_s3_storage_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("restore_backup_id", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column("restore_target_time", sa.String(), nullable=True),
    )
    op.create_foreign_key(
        "fk_dxc_pgsql_platform_restore_s3_storage_id",
        "dxc_pgsql_platform",
        "dxc_s3_storage",
        ["restore_s3_storage_id"],
        ["id"],
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column(
            "backup_encryption",
            sa.String(),
            nullable=False,
            server_default="",
        ),
    )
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
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column(
            "is_stopped",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.create_table(
        "dxc_background_task_run",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.Integer(), nullable=False),
        sa.Column("related_resource_type", sa.String(length=64), nullable=True),
        sa.Column("related_resource_id", sa.Integer(), nullable=True),
        sa.Column("resource_name", sa.String(length=255), nullable=True),
        sa.Column(
            "operation",
            sa.String(length=64),
            nullable=False,
            server_default="run",
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="in_progress",
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("context", sa.JSON(), nullable=False),
        sa.Column("triggered_by", sa.String(length=255), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_dxc_background_task_run_task_type",
        "dxc_background_task_run",
        ["task_type"],
    )
    op.create_index(
        "ix_dxc_background_task_run_resource_type",
        "dxc_background_task_run",
        ["resource_type"],
    )
    op.create_index(
        "ix_dxc_background_task_run_resource_id",
        "dxc_background_task_run",
        ["resource_id"],
    )
    op.create_index(
        "ix_dxc_background_task_run_related_resource_type",
        "dxc_background_task_run",
        ["related_resource_type"],
    )
    op.create_index(
        "ix_dxc_background_task_run_related_resource_id",
        "dxc_background_task_run",
        ["related_resource_id"],
    )
    op.create_index(
        "ix_dxc_background_task_run_status",
        "dxc_background_task_run",
        ["status"],
    )


def downgrade() -> None:
    """Revert schema changes from this release migration."""
    op.drop_index(
        "ix_dxc_background_task_run_status", table_name="dxc_background_task_run"
    )
    op.drop_index(
        "ix_dxc_background_task_run_related_resource_id",
        table_name="dxc_background_task_run",
    )
    op.drop_index(
        "ix_dxc_background_task_run_related_resource_type",
        table_name="dxc_background_task_run",
    )
    op.drop_index(
        "ix_dxc_background_task_run_resource_id", table_name="dxc_background_task_run"
    )
    op.drop_index(
        "ix_dxc_background_task_run_resource_type",
        table_name="dxc_background_task_run",
    )
    op.drop_index(
        "ix_dxc_background_task_run_task_type", table_name="dxc_background_task_run"
    )
    op.drop_table("dxc_background_task_run")
    op.drop_column("dxc_pgsql_platform", "is_stopped")
    op.drop_column("dxc_pgsql_platform", "promoted_from_id")
    op.drop_column("dxc_pgsql_platform", "replica_source_port")
    op.drop_column("dxc_pgsql_platform", "replica_source_host")
    op.drop_column("dxc_pgsql_platform", "replication_mode")
    op.drop_column("dxc_pgsql_platform", "replica_source_id")
    op.drop_column("dxc_pgsql_platform", "is_replica")
    op.drop_column("dxc_pgsql_platform", "backup_encryption")
    op.drop_constraint(
        "fk_dxc_pgsql_platform_restore_s3_storage_id",
        "dxc_pgsql_platform",
        type_="foreignkey",
    )
    op.drop_column("dxc_pgsql_platform", "restore_target_time")
    op.drop_column("dxc_pgsql_platform", "restore_backup_id")
    op.drop_column("dxc_pgsql_platform", "restore_s3_storage_id")
    op.drop_column("dxc_pgsql_platform", "restore_backup_destination")
    op.drop_column("dxc_pgsql_platform", "restore_source_cluster")
