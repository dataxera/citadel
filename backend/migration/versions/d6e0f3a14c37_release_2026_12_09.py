# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Release migration: split Superset/Airflow resources and add Java/component tunables

Revision ID: d6e0f3a14c37
Revises: a3f9b2c71d04
Create Date: 2026-12-09 22:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d6e0f3a14c37"
down_revision: Union[str, Sequence[str], None] = "a3f9b2c71d04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Apply squashed schema changes for Superset/Airflow resource splits and Java/component tunables."""
    # --- Superset resource split ---
    with op.batch_alter_table("dxc_superset_platform") as batch_op:
        batch_op.add_column(sa.Column("web_cpu_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("web_cpu_limit", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("web_mem_request", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("web_mem_limit", sa.Float(), nullable=False, server_default="4.0"))
        batch_op.add_column(sa.Column("worker_cpu_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("worker_cpu_limit", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("worker_mem_request", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("worker_mem_limit", sa.Float(), nullable=False, server_default="4.0"))
        batch_op.add_column(sa.Column("scheduler_cpu_request", sa.Float(), nullable=False, server_default="0.25"))
        batch_op.add_column(sa.Column("scheduler_cpu_limit", sa.Float(), nullable=False, server_default="1.0"))
        batch_op.add_column(sa.Column("scheduler_mem_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("scheduler_mem_limit", sa.Float(), nullable=False, server_default="1.0"))

    op.execute(
        """
        UPDATE dxc_superset_platform
        SET web_cpu_request = cpu_request,
            web_cpu_limit = cpu_limit,
            web_mem_request = mem_request,
            web_mem_limit = mem_limit,
            worker_cpu_request = cpu_request,
            worker_cpu_limit = cpu_limit,
            worker_mem_request = mem_request,
            worker_mem_limit = mem_limit
        """
    )

    with op.batch_alter_table("dxc_superset_platform") as batch_op:
        batch_op.drop_column("cpu_request")
        batch_op.drop_column("cpu_limit")
        batch_op.drop_column("mem_request")
        batch_op.drop_column("mem_limit")

    # --- Airflow resource split, replicas, and worker storage ---
    with op.batch_alter_table("dxc_airflow_platform") as batch_op:
        batch_op.add_column(sa.Column("web_replicas", sa.Integer(), nullable=False, server_default="1"))
        batch_op.add_column(sa.Column("worker_replicas", sa.Integer(), nullable=False, server_default="1"))
        batch_op.add_column(sa.Column("worker_storage_size", sa.String(), nullable=False, server_default="10Gi"))
        batch_op.add_column(sa.Column("web_cpu_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("web_cpu_limit", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("web_mem_request", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("web_mem_limit", sa.Float(), nullable=False, server_default="4.0"))
        batch_op.add_column(sa.Column("worker_cpu_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("worker_cpu_limit", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("worker_mem_request", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("worker_mem_limit", sa.Float(), nullable=False, server_default="4.0"))
        batch_op.add_column(sa.Column("scheduler_cpu_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("scheduler_cpu_limit", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("scheduler_mem_request", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("scheduler_mem_limit", sa.Float(), nullable=False, server_default="4.0"))

    op.execute(
        """
        UPDATE dxc_airflow_platform
        SET web_cpu_request = cpu_request,
            web_cpu_limit = cpu_limit,
            web_mem_request = mem_request,
            web_mem_limit = mem_limit,
            worker_cpu_request = cpu_request,
            worker_cpu_limit = cpu_limit,
            worker_mem_request = mem_request,
            worker_mem_limit = mem_limit,
            scheduler_cpu_request = cpu_request,
            scheduler_cpu_limit = cpu_limit,
            scheduler_mem_request = mem_request,
            scheduler_mem_limit = mem_limit
        """
    )

    with op.batch_alter_table("dxc_airflow_platform") as batch_op:
        batch_op.drop_column("cpu_request")
        batch_op.drop_column("cpu_limit")
        batch_op.drop_column("mem_request")
        batch_op.drop_column("mem_limit")

    # --- Java memory tuning and component-specific CPU/memory tunables ---
    with op.batch_alter_table("dxc_pgsql_platform") as batch_op:
        batch_op.add_column(sa.Column("pg_shared_buffers", sa.String(), nullable=True, server_default="512MB"))
        batch_op.add_column(sa.Column("pg_effective_cache_size", sa.String(), nullable=True, server_default="1536MB"))
        batch_op.add_column(sa.Column("pg_work_mem", sa.String(), nullable=False, server_default="8MB"))
        batch_op.add_column(sa.Column("pg_maintenance_work_mem", sa.String(), nullable=False, server_default="128MB"))
        batch_op.add_column(sa.Column("pg_max_connections", sa.Integer(), nullable=False, server_default="100"))

    with op.batch_alter_table("dxc_hive_metastore_platform") as batch_op:
        batch_op.add_column(sa.Column("jvm_xms_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("jvm_xmx_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("jvm_max_metaspace_mb", sa.Integer(), nullable=False, server_default="512"))
        batch_op.add_column(
            sa.Column(
                "jvm_extra_opts",
                sa.String(),
                nullable=False,
                server_default="-XX:+UseG1GC -XX:+UseContainerSupport",
            )
        )

    with op.batch_alter_table("dxc_trino_platform") as batch_op:
        batch_op.add_column(sa.Column("worker_jvm_xms_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("worker_jvm_xmx_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("coordinator_cpu_request", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("coordinator_cpu_limit", sa.Float(), nullable=False, server_default="4.0"))
        batch_op.add_column(sa.Column("coordinator_mem_request", sa.Float(), nullable=False, server_default="8.0"))
        batch_op.add_column(sa.Column("coordinator_mem_limit", sa.Float(), nullable=False, server_default="8.0"))
        batch_op.add_column(sa.Column("coordinator_jvm_xms_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("coordinator_jvm_xmx_gb", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column("include_coordinator", sa.Boolean(), nullable=False, server_default=sa.text("false"))
        )
        batch_op.add_column(
            sa.Column(
                "jvm_extra_opts",
                sa.String(),
                nullable=False,
                server_default="-XX:+UseG1GC -XX:G1HeapRegionSize=32M -XX:+ExplicitGCInvokesConcurrent",
            )
        )
        batch_op.add_column(sa.Column("query_max_memory", sa.String(), nullable=False, server_default="16GB"))
        batch_op.add_column(sa.Column("query_max_memory_per_node", sa.String(), nullable=True))
        batch_op.add_column(
            sa.Column("memory_heap_headroom_per_node", sa.String(), nullable=True)
        )

    with op.batch_alter_table("dxc_doris_platform") as batch_op:
        batch_op.add_column(sa.Column("fe_jvm_xms_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("fe_jvm_xmx_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("fe_jvm_extra_opts", sa.String(), nullable=False, server_default="-XX:+UseG1GC"))
        batch_op.add_column(sa.Column("be_mem_limit_pct", sa.Integer(), nullable=False, server_default="80"))
        batch_op.add_column(sa.Column("be_max_compaction_threads", sa.Integer(), nullable=False, server_default="4"))

    with op.batch_alter_table("dxc_kafka_platform") as batch_op:
        batch_op.add_column(sa.Column("jvm_xms_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("jvm_xmx_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("jvm_max_direct_memory_gb", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "jvm_extra_opts",
                sa.String(),
                nullable=False,
                server_default="-XX:+UseG1GC -XX:MaxGCPauseMillis=20 -XX:InitiatingHeapOccupancyPercent=35 -XX:+ExplicitGCInvokesConcurrent",
            )
        )

    with op.batch_alter_table("dxc_nifi_platform") as batch_op:
        batch_op.add_column(sa.Column("jvm_xms_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("jvm_xmx_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("jvm_max_direct_memory_gb", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("jvm_extra_opts", sa.String(), nullable=False, server_default="-XX:+UseG1GC"))
        batch_op.add_column(sa.Column("content_repo_max_usage_pct", sa.Integer(), nullable=False, server_default="50"))
        batch_op.add_column(
            sa.Column("provenance_max_storage_size", sa.String(), nullable=False, server_default="10 GB")
        )

    with op.batch_alter_table("dxc_airflow_platform") as batch_op:
        batch_op.add_column(sa.Column("worker_concurrency", sa.Integer(), nullable=False, server_default="4"))
        batch_op.add_column(sa.Column("parallelism", sa.Integer(), nullable=False, server_default="16"))

    with op.batch_alter_table("dxc_superset_platform") as batch_op:
        batch_op.add_column(sa.Column("worker_concurrency", sa.Integer(), nullable=False, server_default="2"))
        batch_op.add_column(sa.Column("worker_max_tasks_per_child", sa.Integer(), nullable=False, server_default="100"))


def downgrade() -> None:
    """Revert squashed schema changes back to revision a3f9b2c71d04."""
    # --- Revert Java memory tuning and component-specific CPU/memory tunables ---
    with op.batch_alter_table("dxc_superset_platform") as batch_op:
        batch_op.drop_column("worker_max_tasks_per_child")
        batch_op.drop_column("worker_concurrency")

    with op.batch_alter_table("dxc_airflow_platform") as batch_op:
        batch_op.drop_column("parallelism")
        batch_op.drop_column("worker_concurrency")

    with op.batch_alter_table("dxc_nifi_platform") as batch_op:
        batch_op.drop_column("provenance_max_storage_size")
        batch_op.drop_column("content_repo_max_usage_pct")
        batch_op.drop_column("jvm_extra_opts")
        batch_op.drop_column("jvm_max_direct_memory_gb")
        batch_op.drop_column("jvm_xmx_gb")
        batch_op.drop_column("jvm_xms_gb")

    with op.batch_alter_table("dxc_kafka_platform") as batch_op:
        batch_op.drop_column("jvm_extra_opts")
        batch_op.drop_column("jvm_max_direct_memory_gb")
        batch_op.drop_column("jvm_xmx_gb")
        batch_op.drop_column("jvm_xms_gb")

    with op.batch_alter_table("dxc_doris_platform") as batch_op:
        batch_op.drop_column("be_max_compaction_threads")
        batch_op.drop_column("be_mem_limit_pct")
        batch_op.drop_column("fe_jvm_extra_opts")
        batch_op.drop_column("fe_jvm_xmx_gb")
        batch_op.drop_column("fe_jvm_xms_gb")

    with op.batch_alter_table("dxc_trino_platform") as batch_op:
        batch_op.drop_column("memory_heap_headroom_per_node")
        batch_op.drop_column("query_max_memory_per_node")
        batch_op.drop_column("query_max_memory")
        batch_op.drop_column("jvm_extra_opts")
        batch_op.drop_column("include_coordinator")
        batch_op.drop_column("coordinator_jvm_xmx_gb")
        batch_op.drop_column("coordinator_jvm_xms_gb")
        batch_op.drop_column("coordinator_mem_limit")
        batch_op.drop_column("coordinator_mem_request")
        batch_op.drop_column("coordinator_cpu_limit")
        batch_op.drop_column("coordinator_cpu_request")
        batch_op.drop_column("worker_jvm_xmx_gb")
        batch_op.drop_column("worker_jvm_xms_gb")

    with op.batch_alter_table("dxc_hive_metastore_platform") as batch_op:
        batch_op.drop_column("jvm_extra_opts")
        batch_op.drop_column("jvm_max_metaspace_mb")
        batch_op.drop_column("jvm_xmx_gb")
        batch_op.drop_column("jvm_xms_gb")

    with op.batch_alter_table("dxc_pgsql_platform") as batch_op:
        batch_op.drop_column("pg_max_connections")
        batch_op.drop_column("pg_maintenance_work_mem")
        batch_op.drop_column("pg_work_mem")
        batch_op.drop_column("pg_effective_cache_size")
        batch_op.drop_column("pg_shared_buffers")

    # --- Revert Airflow resource split, replicas, and worker storage ---
    with op.batch_alter_table("dxc_airflow_platform") as batch_op:
        batch_op.add_column(sa.Column("cpu_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("cpu_limit", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("mem_request", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("mem_limit", sa.Float(), nullable=False, server_default="4.0"))

    op.execute(
        """
        UPDATE dxc_airflow_platform
        SET cpu_request = web_cpu_request,
            cpu_limit = web_cpu_limit,
            mem_request = web_mem_request,
            mem_limit = web_mem_limit
        """
    )

    with op.batch_alter_table("dxc_airflow_platform") as batch_op:
        batch_op.drop_column("scheduler_mem_limit")
        batch_op.drop_column("scheduler_mem_request")
        batch_op.drop_column("scheduler_cpu_limit")
        batch_op.drop_column("scheduler_cpu_request")
        batch_op.drop_column("worker_mem_limit")
        batch_op.drop_column("worker_mem_request")
        batch_op.drop_column("worker_cpu_limit")
        batch_op.drop_column("worker_cpu_request")
        batch_op.drop_column("web_mem_limit")
        batch_op.drop_column("web_mem_request")
        batch_op.drop_column("web_cpu_limit")
        batch_op.drop_column("web_cpu_request")
        batch_op.drop_column("worker_storage_size")
        batch_op.drop_column("worker_replicas")
        batch_op.drop_column("web_replicas")

    # --- Revert Superset resource split ---
    with op.batch_alter_table("dxc_superset_platform") as batch_op:
        batch_op.add_column(sa.Column("cpu_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("cpu_limit", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("mem_request", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("mem_limit", sa.Float(), nullable=False, server_default="4.0"))

    op.execute(
        """
        UPDATE dxc_superset_platform
        SET cpu_request = web_cpu_request,
            cpu_limit = web_cpu_limit,
            mem_request = web_mem_request,
            mem_limit = web_mem_limit
        """
    )

    with op.batch_alter_table("dxc_superset_platform") as batch_op:
        batch_op.drop_column("scheduler_mem_limit")
        batch_op.drop_column("scheduler_mem_request")
        batch_op.drop_column("scheduler_cpu_limit")
        batch_op.drop_column("scheduler_cpu_request")
        batch_op.drop_column("worker_mem_limit")
        batch_op.drop_column("worker_mem_request")
        batch_op.drop_column("worker_cpu_limit")
        batch_op.drop_column("worker_cpu_request")
        batch_op.drop_column("web_mem_limit")
        batch_op.drop_column("web_mem_request")
        batch_op.drop_column("web_cpu_limit")
        batch_op.drop_column("web_cpu_request")
