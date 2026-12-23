# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""add backup_service tables and migrate inline pgsql/doris backup configs

Revision ID: z8d2e3f4a5b6
Revises: y7c1d2e3f4a5
Create Date: 2026-12-23 11:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from uuid import uuid4


# revision identifiers, used by Alembic.
revision: str = "z8d2e3f4a5b6"
down_revision: Union[str, None] = "y7c1d2e3f4a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _create_repo_tables() -> None:
    """Create backup repository, schedule, and record tables for PgSQL and Doris."""
    op.create_table(
        "dxc_pgsql_backup_repo",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column(
            "created",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "modified",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("name", sa.String(length=32), nullable=False, unique=True, index=True),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "s3_storage_id",
            sa.Integer(),
            sa.ForeignKey("dxc_s3_storage.id"),
            nullable=False,
            index=True,
        ),
        sa.Column("backup_destination", sa.String(), nullable=False),
        sa.Column(
            "retention_policy", sa.String(), nullable=False, server_default="30d"
        ),
        sa.Column("encryption", sa.String(), nullable=False, server_default=""),
    )

    op.create_table(
        "dxc_pgsql_backup_schedule",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column(
            "created",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "modified",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("name", sa.String(), nullable=False, index=True),
        sa.Column(
            "enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("schedule", sa.String(), nullable=False, server_default="0 2 * * *"),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(), nullable=True),
        sa.Column(
            "repository_id",
            sa.Integer(),
            sa.ForeignKey("dxc_pgsql_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "platform_id",
            sa.Integer(),
            sa.ForeignKey("dxc_pgsql_platform.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column(
            "backup_owner_reference", sa.String(), nullable=False, server_default="self"
        ),
    )

    op.create_table(
        "dxc_pgsql_backup_record",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column(
            "created",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "modified",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("backup_identifier", sa.String(), nullable=False, index=True),
        sa.Column("source_platform_id", sa.Integer(), nullable=True, index=True),
        sa.Column("source_cluster_name", sa.String(), nullable=False, index=True),
        sa.Column("source_project_name", sa.String(), nullable=True),
        sa.Column(
            "trigger_type", sa.String(), nullable=False, server_default="manual"
        ),
        sa.Column(
            "status", sa.String(), nullable=False, server_default="pending", index=True
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column(
            "repository_id",
            sa.Integer(),
            sa.ForeignKey("dxc_pgsql_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("cnpg_backup_id", sa.String(), nullable=True),
        sa.Column("begin_wal", sa.String(), nullable=True),
        sa.Column("end_wal", sa.String(), nullable=True),
        sa.Column(
            "first_recoverability_point", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "last_recoverability_point", sa.DateTime(timezone=True), nullable=True
        ),
    )

    op.create_table(
        "dxc_doris_backup_repo",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column(
            "created",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "modified",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("name", sa.String(length=32), nullable=False, unique=True, index=True),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "s3_storage_id",
            sa.Integer(),
            sa.ForeignKey("dxc_s3_storage.id"),
            nullable=False,
            index=True,
        ),
        sa.Column("backup_destination", sa.String(), nullable=False),
        sa.Column(
            "default_retention_count", sa.Integer(), nullable=False, server_default="7"
        ),
    )

    op.create_table(
        "dxc_doris_backup_schedule",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column(
            "created",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "modified",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("name", sa.String(), nullable=False, index=True),
        sa.Column(
            "enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("schedule", sa.String(), nullable=False, server_default="0 2 * * *"),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(), nullable=True),
        sa.Column(
            "repository_id",
            sa.Integer(),
            sa.ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "platform_id",
            sa.Integer(),
            sa.ForeignKey("dxc_doris_platform.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("databases", sa.String(), nullable=True),
        sa.Column(
            "retention_count", sa.Integer(), nullable=False, server_default="7"
        ),
    )

    op.create_table(
        "dxc_doris_backup_record",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column(
            "created",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "modified",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("backup_identifier", sa.String(), nullable=False, index=True),
        sa.Column("source_platform_id", sa.Integer(), nullable=True, index=True),
        sa.Column("source_cluster_name", sa.String(), nullable=False, index=True),
        sa.Column("source_project_name", sa.String(), nullable=True),
        sa.Column(
            "trigger_type", sa.String(), nullable=False, server_default="manual"
        ),
        sa.Column(
            "status", sa.String(), nullable=False, server_default="pending", index=True
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column(
            "repository_id",
            sa.Integer(),
            sa.ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("repo_name", sa.String(), nullable=True),
        sa.Column("job_name", sa.String(), nullable=True),
        sa.Column("databases", sa.JSON(), nullable=False, server_default="[]"),
    )


def _migrate_inline_configs() -> None:
    """Backfill backup repositories and schedules from legacy inline platform columns."""
    conn = op.get_bind()

    # PostgreSQL inline backup migration
    pg_rows = conn.execute(
        sa.text(
            "SELECT id, name, s3_storage_id, backup_destination, enable_backup, "
            "backup_schedule, backup_retention_policy, backup_encryption "
            "FROM dxc_pgsql_platform "
            "WHERE s3_storage_id IS NOT NULL AND backup_destination IS NOT NULL "
            "AND backup_destination != ''"
        )
    ).fetchall()
    pg_repo_map: dict[tuple[int, str], int] = {}
    for row in pg_rows:
        p_id, name, s3_id, dest, enabled, sched, ret, enc = row
        key = (int(s3_id), str(dest).rstrip("/"))
        repo_id = pg_repo_map.get(key)
        if repo_id is None:
            repo_name = f"{name}-repo"
            res = conn.execute(
                sa.text(
                    "INSERT INTO dxc_pgsql_backup_repo "
                    "(uuid, name, title, s3_storage_id, backup_destination, retention_policy, encryption) "
                    "VALUES (:uuid, :name, :title, :s3_id, :dest, :ret, :enc) RETURNING id"
                ),
                {
                    "uuid": str(uuid4()),
                    "name": repo_name,
                    "title": f"{name} Backup Repository",
                    "s3_id": key[0],
                    "dest": key[1],
                    "ret": ret or "30d",
                    "enc": enc or "",
                },
            )
            repo_id = int(res.scalar_one())
            pg_repo_map[key] = repo_id
        conn.execute(
            sa.text(
                "UPDATE dxc_pgsql_platform SET backup_repository_id = :repo_id WHERE id = :p_id"
            ),
            {"repo_id": repo_id, "p_id": p_id},
        )
        if enabled:
            conn.execute(
                sa.text(
                    "INSERT INTO dxc_pgsql_backup_schedule "
                    "(uuid, name, enabled, schedule, repository_id, platform_id, backup_owner_reference) "
                    "VALUES (:uuid, :name, true, :sched, :repo_id, :p_id, 'self')"
                ),
                {
                    "uuid": str(uuid4()),
                    "name": f"{name}-default",
                    "sched": sched or "0 0 * * *",
                    "repo_id": repo_id,
                    "p_id": p_id,
                },
            )

    # Doris inline backup migration
    doris_rows = conn.execute(
        sa.text(
            "SELECT id, name, s3_storage_id, backup_destination, enable_backup, "
            "backup_schedule, backup_retention_count, backup_databases "
            "FROM dxc_doris_platform "
            "WHERE s3_storage_id IS NOT NULL AND backup_destination IS NOT NULL "
            "AND backup_destination != ''"
        )
    ).fetchall()
    doris_repo_map: dict[tuple[int, str], int] = {}
    for row in doris_rows:
        p_id, name, s3_id, dest, enabled, sched, ret_count, dbs = row
        key = (int(s3_id), str(dest).rstrip("/"))
        repo_id = doris_repo_map.get(key)
        if repo_id is None:
            repo_name = f"{name}-repo"
            res = conn.execute(
                sa.text(
                    "INSERT INTO dxc_doris_backup_repo "
                    "(uuid, name, title, s3_storage_id, backup_destination, default_retention_count) "
                    "VALUES (:uuid, :name, :title, :s3_id, :dest, :ret) RETURNING id"
                ),
                {
                    "uuid": str(uuid4()),
                    "name": repo_name,
                    "title": f"{name} Backup Repository",
                    "s3_id": key[0],
                    "dest": key[1],
                    "ret": int(ret_count or 7),
                },
            )
            repo_id = int(res.scalar_one())
            doris_repo_map[key] = repo_id
        if enabled:
            conn.execute(
                sa.text(
                    "INSERT INTO dxc_doris_backup_schedule "
                    "(uuid, name, enabled, schedule, repository_id, platform_id, databases, retention_count) "
                    "VALUES (:uuid, :name, true, :sched, :repo_id, :p_id, :dbs, :ret)"
                ),
                {
                    "uuid": str(uuid4()),
                    "name": f"{name}-default",
                    "sched": sched or "0 2 * * *",
                    "repo_id": repo_id,
                    "p_id": p_id,
                    "dbs": dbs,
                    "ret": int(ret_count or 7),
                },
            )


def upgrade() -> None:
    """Create backup_service tables, migrate inline configs, and drop legacy columns."""
    _create_repo_tables()

    with op.batch_alter_table("dxc_pgsql_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("backup_repository_id", sa.Integer(), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_dxc_pgsql_platform_backup_repository_id",
            "dxc_pgsql_backup_repo",
            ["backup_repository_id"],
            ["id"],
        )

    _migrate_inline_configs()

    with op.batch_alter_table("dxc_pgsql_platform", schema=None) as batch_op:
        batch_op.drop_column("enable_backup")
        batch_op.drop_column("backup_schedule")
        batch_op.drop_column("backup_destination")
        batch_op.drop_column("backup_retention_policy")
        batch_op.drop_column("backup_encryption")
        batch_op.drop_column("s3_storage_id")

    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.drop_column("enable_backup")
        batch_op.drop_column("s3_storage_id")
        batch_op.drop_column("backup_destination")
        batch_op.drop_column("backup_schedule")
        batch_op.drop_column("backup_retention_count")
        batch_op.drop_column("backup_databases")


def downgrade() -> None:
    """Restore legacy inline backup columns and drop backup_service tables."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "enable_backup",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(sa.Column("s3_storage_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("backup_destination", sa.String(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "backup_schedule",
                sa.String(),
                nullable=False,
                server_default="0 2 * * *",
            )
        )
        batch_op.add_column(
            sa.Column(
                "backup_retention_count",
                sa.Integer(),
                nullable=False,
                server_default="7",
            )
        )
        batch_op.add_column(sa.Column("backup_databases", sa.String(), nullable=True))

    with op.batch_alter_table("dxc_pgsql_platform", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_dxc_pgsql_platform_backup_repository_id", type_="foreignkey"
        )
        batch_op.drop_column("backup_repository_id")
        batch_op.add_column(
            sa.Column(
                "enable_backup",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(
            sa.Column(
                "backup_schedule",
                sa.String(),
                nullable=False,
                server_default="0 0 * * *",
            )
        )
        batch_op.add_column(sa.Column("backup_destination", sa.String(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "backup_retention_policy",
                sa.String(),
                nullable=False,
                server_default="30d",
            )
        )
        batch_op.add_column(
            sa.Column("backup_encryption", sa.String(), nullable=False, server_default="")
        )
        batch_op.add_column(sa.Column("s3_storage_id", sa.Integer(), nullable=True))

    op.drop_table("dxc_doris_backup_record")
    op.drop_table("dxc_doris_backup_schedule")
    op.drop_table("dxc_doris_backup_repo")
    op.drop_table("dxc_pgsql_backup_record")
    op.drop_table("dxc_pgsql_backup_schedule")
    op.drop_table("dxc_pgsql_backup_repo")
