# SPDX-FileCopyrightText: Copyright © 2027 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Release migration: Kafka DR, NiFi backups & secrets, Doris retention policy, single cluster LoadBalancer, project VPN, system update changelog, and project network rules.

Revision ID: b8d1f3a5c902
Revises: z9g5a6b7c8d9
Create Date: 2027-01-01 07:00:00.000000

"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa
import sqlalchemy_utils
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "b8d1f3a5c902"
down_revision: Union[str, None] = "z9g5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DORIS_RETENTION_TABLE_COLUMNS = (
    ("dxc_doris_backup_repo", "default_retention_count"),
    ("dxc_doris_backup_schedule", "retention_count"),
    ("dxc_doris_ddl_backup_schedule", "retention_count"),
    ("dxc_doris_export_schedule", "retention_count"),
)


def upgrade() -> None:
    """Apply all schema changes for the 0.6.0 release."""
    # --- 1. Kafka MirrorMaker 2 DR replication columns ---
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

    # --- 2. Apache NiFi backup repository, schedule, and record tables ---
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

    # --- 3. Convert Doris backup retention from count-based to duration-based ---
    for table_name, old_col in _DORIS_RETENTION_TABLE_COLUMNS:
        op.add_column(
            table_name,
            sa.Column(
                "retention_policy",
                sa.String(),
                nullable=False,
                server_default="30d",
            ),
        )
        if context.is_offline_mode():
            op.execute(
                f"UPDATE {table_name} SET retention_policy = "
                f"CASE WHEN {old_col} IS NOT NULL AND {old_col} > 0 "
                f"THEN CAST({old_col} AS VARCHAR) || 'd' ELSE '30d' END"
            )
        else:
            bind = op.get_bind()
            rows = bind.execute(
                sa.text(f"SELECT id, {old_col} FROM {table_name}")
            ).fetchall()
            for row_id, old_val in rows:
                days = int(old_val) if old_val and int(old_val) > 0 else 30
                bind.execute(
                    sa.text(
                        f"UPDATE {table_name} SET retention_policy = :policy WHERE id = :id"
                    ),
                    {"policy": f"{days}d", "id": row_id},
                )
        op.drop_column(table_name, old_col)

    # --- 4. Internal NiFi sensitive_props_key and persisted platform secret columns ---
    op.add_column(
        "dxc_nifi_platform",
        sa.Column(
            "sensitive_props_key",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
        ),
    )
    op.add_column(
        "dxc_nifi_platform",
        sa.Column("admin_password", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_trino_platform",
        sa.Column("jks_password", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_doris_platform",
        sa.Column("jks_password", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_doris_platform",
        sa.Column("pkcs12_password", sa.String(), nullable=True),
    )

    # --- 5. Single cluster LoadBalancer & default_ingress_domain ---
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

    # --- 6. Project VPN config and peer tables ---
    op.create_table(
        "dxc_project_vpn_config",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "uuid",
            sqlalchemy_utils.types.uuid.UUIDType(),
            nullable=False,
        ),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "transport_mode",
            sa.String(length=32),
            nullable=False,
            server_default="wss",
        ),
        sa.Column("ws_path_prefix", sa.String(length=512), nullable=True),
        sa.Column(
            "vpn_subnet",
            sa.String(length=64),
            nullable=False,
            server_default="10.250.1.0/24",
        ),
        sa.Column("service_cidr", sa.String(length=64), nullable=True),
        sa.Column("pod_cidr", sa.String(length=64), nullable=True),
        sa.Column("dns_ip", sa.String(length=64), nullable=True),
        sa.Column(
            "isolate_namespace", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column(
            "extra_allowed_ips",
            sqlalchemy_utils.types.json.JSONType(),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("server_public_key", sa.String(length=128), nullable=True),
        sa.Column("server_private_key", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id"),
    )
    op.create_index(
        op.f("ix_dxc_project_vpn_config_project_id"),
        "dxc_project_vpn_config",
        ["project_id"],
        unique=True,
    )

    op.create_table(
        "dxc_project_vpn_peer",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "uuid",
            sqlalchemy_utils.types.uuid.UUIDType(),
            nullable=False,
        ),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("owner_username", sa.String(length=255), nullable=True),
        sa.Column("assigned_ip", sa.String(length=64), nullable=False),
        sa.Column("public_key", sa.String(length=128), nullable=False),
        sa.Column("preshared_key", sa.String(length=512), nullable=True),
        sa.Column("bearer_token_hash", sa.String(length=128), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_handshake_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["dxc_user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "assigned_ip", name="uq_vpn_peer_project_ip"),
        sa.UniqueConstraint("project_id", "name", name="uq_vpn_peer_project_name"),
    )
    op.create_index(
        op.f("ix_dxc_project_vpn_peer_name"),
        "dxc_project_vpn_peer",
        ["name"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_project_vpn_peer_project_id"),
        "dxc_project_vpn_peer",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_project_vpn_peer_user_id"),
        "dxc_project_vpn_peer",
        ["user_id"],
        unique=False,
    )

    # --- 7. System update changelog cache table ---
    op.create_table(
        "dxc_system_update_changelog",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "uuid", sqlalchemy_utils.types.uuid.UUIDType(binary=False), nullable=False
        ),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.String(length=128), nullable=False),
        sa.Column("repo", sa.String(length=255), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("release_date", sa.String(length=64), nullable=True),
        sa.Column("html_url", sa.String(length=512), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_dxc_system_update_changelog_version"),
        "dxc_system_update_changelog",
        ["version"],
        unique=True,
    )

    # --- 8. Project network config and whitelist rules tables ---
    op.create_table(
        "dxc_project_network_config",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "uuid",
            sqlalchemy_utils.types.uuid.UUIDType(),
            nullable=False,
        ),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column(
            "isolate_namespaces",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column(
            "allow_system_namespaces",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index(
        op.f("ix_dxc_project_network_config_project_id"),
        "dxc_project_network_config",
        ["project_id"],
        unique=True,
    )

    op.create_table(
        "dxc_project_network_rule",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "uuid",
            sqlalchemy_utils.types.uuid.UUIDType(),
            nullable=False,
        ),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("source_project_id", sa.Integer(), nullable=True),
        sa.Column("source_cluster_id", sa.Integer(), nullable=True),
        sa.Column("source_namespace", sa.String(length=63), nullable=False),
        sa.Column(
            "protocol",
            sa.String(length=16),
            nullable=False,
            server_default="ANY",
        ),
        sa.Column("port", sa.Integer(), nullable=True),
        sa.Column(
            "enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.ForeignKeyConstraint(["source_project_id"], ["dxc_project.id"]),
        sa.ForeignKeyConstraint(["source_cluster_id"], ["dxc_k8s_cluster.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index(
        op.f("ix_dxc_project_network_rule_project_id"),
        "dxc_project_network_rule",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_project_network_rule_source_project_id"),
        "dxc_project_network_rule",
        ["source_project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_project_network_rule_source_cluster_id"),
        "dxc_project_network_rule",
        ["source_cluster_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_project_network_rule_source_namespace"),
        "dxc_project_network_rule",
        ["source_namespace"],
        unique=False,
    )


def downgrade() -> None:
    """Revert all schema changes for the 0.6.0 release."""
    # --- 8. Drop project network config and whitelist rules tables ---
    op.drop_index(
        op.f("ix_dxc_project_network_rule_source_namespace"),
        table_name="dxc_project_network_rule",
    )
    op.drop_index(
        op.f("ix_dxc_project_network_rule_source_cluster_id"),
        table_name="dxc_project_network_rule",
    )
    op.drop_index(
        op.f("ix_dxc_project_network_rule_source_project_id"),
        table_name="dxc_project_network_rule",
    )
    op.drop_index(
        op.f("ix_dxc_project_network_rule_project_id"),
        table_name="dxc_project_network_rule",
    )
    op.drop_table("dxc_project_network_rule")

    op.drop_index(
        op.f("ix_dxc_project_network_config_project_id"),
        table_name="dxc_project_network_config",
    )
    op.drop_table("dxc_project_network_config")

    # --- 7. Drop system update changelog cache table ---
    op.drop_index(
        op.f("ix_dxc_system_update_changelog_version"),
        table_name="dxc_system_update_changelog",
    )
    op.drop_table("dxc_system_update_changelog")

    # --- 6. Drop project VPN config and peer tables ---
    op.drop_index(
        op.f("ix_dxc_project_vpn_peer_user_id"),
        table_name="dxc_project_vpn_peer",
    )
    op.drop_index(
        op.f("ix_dxc_project_vpn_peer_project_id"),
        table_name="dxc_project_vpn_peer",
    )
    op.drop_index(
        op.f("ix_dxc_project_vpn_peer_name"),
        table_name="dxc_project_vpn_peer",
    )
    op.drop_table("dxc_project_vpn_peer")
    op.drop_index(
        op.f("ix_dxc_project_vpn_config_project_id"),
        table_name="dxc_project_vpn_config",
    )
    op.drop_table("dxc_project_vpn_config")

    # --- 5. Restore per-service LoadBalancer columns and drop default_ingress_domain ---
    op.add_column(
        "dxc_custom_app_platform_state",
        sa.Column(
            "load_balancer_ips",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )
    op.add_column(
        "dxc_custom_app_platform",
        sa.Column(
            "load_balancer_ports",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )
    op.add_column(
        "dxc_custom_app_platform",
        sa.Column(
            "enable_load_balancer",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "dxc_kafka_platform_state",
        sa.Column("kafka_external_url", sa.String(), nullable=True),
    )
    op.add_column(
        "dxc_kafka_platform",
        sa.Column(
            "enable_loadbalancer",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "dxc_trino_platform",
        sa.Column(
            "enable_loadbalancer",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "dxc_pgsql_platform",
        sa.Column(
            "enable_loadbalancer",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.drop_column("dxc_k8s_cluster", "default_ingress_domain")

    # --- 4. Drop persisted platform secret columns and sensitive_props_key ---
    op.drop_column("dxc_doris_platform", "pkcs12_password")
    op.drop_column("dxc_doris_platform", "jks_password")
    op.drop_column("dxc_trino_platform", "jks_password")
    op.drop_column("dxc_nifi_platform", "admin_password")
    op.drop_column("dxc_nifi_platform", "sensitive_props_key")

    # --- 3. Restore Doris integer retention count columns ---
    for table_name, old_col in _DORIS_RETENTION_TABLE_COLUMNS:
        op.add_column(
            table_name,
            sa.Column(
                old_col,
                sa.Integer(),
                nullable=False,
                server_default="30",
            ),
        )
        if context.is_offline_mode():
            op.execute(f"UPDATE {table_name} SET {old_col} = 30")
        else:
            bind = op.get_bind()
            rows = bind.execute(
                sa.text(f"SELECT id, retention_policy FROM {table_name}")
            ).fetchall()
            for row_id, policy in rows:
                val = 30
                if isinstance(policy, str) and policy.strip():
                    raw = policy.strip().lower()
                    if raw.endswith("d") and raw[:-1].isdigit():
                        val = max(1, min(365, int(raw[:-1])))
                    elif raw.endswith("w") and raw[:-1].isdigit():
                        val = max(1, min(365, int(raw[:-1]) * 7))
                    elif raw.endswith("h") and raw[:-1].isdigit():
                        val = max(1, min(365, (int(raw[:-1]) + 23) // 24))
                bind.execute(
                    sa.text(
                        f"UPDATE {table_name} SET {old_col} = :val WHERE id = :id"
                    ),
                    {"val": val, "id": row_id},
                )
        op.drop_column(table_name, "retention_policy")

    # --- 2. Drop Apache NiFi backup tables ---
    op.drop_table("dxc_nifi_backup_record")
    op.drop_table("dxc_nifi_backup_schedule")
    op.drop_table("dxc_nifi_backup_repo")

    # --- 1. Remove Kafka MirrorMaker 2 DR replication columns ---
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
