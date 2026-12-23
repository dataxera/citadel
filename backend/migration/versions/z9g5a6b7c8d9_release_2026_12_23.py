# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Release migration: FDB operator/backup/DR, PVC details, Doris disaggregated split, backup service, DDL/export backups, and DB object metadata

Revision ID: z9g5a6b7c8d9
Revises: p8f2a3b4c5d6
Create Date: 2026-12-23 23:10:00.000000

"""
import json
import logging
from typing import Any, Sequence, Union
from uuid import uuid4

from alembic import context, op
import sqlalchemy as sa
import sqlalchemy_utils
import sqlmodel

logger = logging.getLogger(__name__)

# revision identifiers, used by Alembic.
revision: str = "z9g5a6b7c8d9"
down_revision: Union[str, None] = "p8f2a3b4c5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DEPLOYMENT_METHOD_ENUM = sa.Enum(
    "default",
    "prefer_same_node",
    "prefer_different_nodes",
    "require_different_nodes",
    "prefer_different_zones",
    "prefer_different_racks",
    name="platformdeploymentmethod",
    native_enum=False,
)

# Legacy decoupled columns present on dxc_doris_platform at revision p8f2a3b4c5d6.
_DROPPED_DORIS_COLUMNS: tuple[str, ...] = (
    "deployment_mode",
    "platform_fdb_id",
    "s3_storage_id",
    "s3_location",
    "storage_vault_name",
    "compute_group_name",
    "ms_replicas",
    "ms_cpu_request",
    "ms_cpu_limit",
    "ms_mem_request",
    "ms_mem_limit",
    "ms_cluster_role",
    "ms_deployment_method",
)

_DISAGG_COPY_COLUMNS: tuple[str, ...] = (
    "uuid",
    "created",
    "modified",
    "name",
    "title",
    "project_id",
    "fe_replicas",
    "be_replicas",
    "ms_replicas",
    "fe_storage_size",
    "be_storage_size",
    "platform_fdb_id",
    "s3_storage_id",
    "s3_location",
    "storage_vault_name",
    "compute_group_name",
    "ms_cpu_request",
    "ms_cpu_limit",
    "ms_mem_request",
    "ms_mem_limit",
    "fe_cpu_request",
    "fe_cpu_limit",
    "fe_mem_request",
    "fe_mem_limit",
    "fe_jvm_xms_gb",
    "fe_jvm_xmx_gb",
    "fe_jvm_extra_opts",
    "be_cpu_request",
    "be_cpu_limit",
    "be_mem_request",
    "be_mem_limit",
    "be_mem_limit_pct",
    "be_max_compaction_threads",
    "fe_cluster_role",
    "fe_deployment_method",
    "be_cluster_role",
    "be_deployment_method",
    "ms_cluster_role",
    "ms_deployment_method",
    "admin_password",
    "operator_password",
)

_STATE_COPY_COLUMNS: tuple[str, ...] = (
    "uuid",
    "created",
    "modified",
    "status",
    "active",
    "message",
    "last_heartbeat",
    "node_ports",
    "cluster_nodes",
    "extra_data",
    "query_uri",
    "fe_http_uri",
    "admin_user",
    "admin_password",
    "operator_user",
    "operator_password",
)


def _parse_json(value: Any, default: Any) -> Any:
    """Parse a JSON value returned by SQLAlchemy Core on SQLite or PostgreSQL."""
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return default


def _format_uuid_str(value: Any) -> str:
    """Normalize UUID values into dashed lowercase strings for tracker matching."""
    return str(value)


def _doris_disaggregated_table() -> sa.TableClause:
    """Return a lightweight TableClause for dxc_doris_disaggregated_platform."""
    return sa.table(
        "dxc_doris_disaggregated_platform",
        sa.column("id", sa.Integer()),
        *(
            sa.column("uuid", sqlalchemy_utils.types.uuid.UUIDType())
            if name == "uuid"
            else sa.column(name)
            for name in _DISAGG_COPY_COLUMNS
        ),
    )


def _doris_table() -> sa.TableClause:
    """Return a lightweight TableClause for dxc_doris_platform with decoupled columns."""
    return sa.table(
        "dxc_doris_platform",
        sa.column("id", sa.Integer()),
        sa.column("deployment_mode", sa.String()),
        *(
            sa.column("uuid", sqlalchemy_utils.types.uuid.UUIDType())
            if name == "uuid"
            else sa.column(name)
            for name in _DISAGG_COPY_COLUMNS
        ),
    )


def _state_table(table_name: str) -> sa.TableClause:
    """Return a lightweight TableClause for a Doris platform state table."""
    cols = []
    for name in _STATE_COPY_COLUMNS:
        if name == "uuid":
            cols.append(sa.column("uuid", sqlalchemy_utils.types.uuid.UUIDType()))
        elif name in ("node_ports", "cluster_nodes", "extra_data"):
            cols.append(sa.column(name, sqlalchemy_utils.types.json.JSONType()))
        else:
            cols.append(sa.column(name))
    return sa.table(
        table_name,
        sa.column("id", sa.Integer()),
        sa.column("platform_id", sa.Integer()),
        *cols,
    )


def _drop_fks_for_columns(table_name: str, columns: set[str], batch_op: Any) -> None:
    """Drop foreign key constraints on table_name whose constrained columns intersect columns."""
    if context.is_offline_mode():
        return
    inspector = sa.inspect(op.get_bind())
    for fk in inspector.get_foreign_keys(table_name):
        fk_name = fk.get("name")
        constrained = set(fk.get("constrained_columns") or [])
        if fk_name and constrained.intersection(columns):
            batch_op.drop_constraint(fk_name, type_="foreignkey")


def _create_doris_disaggregated_tables() -> None:
    """Create dxc_doris_disaggregated_platform and its state table with indexes."""
    op.create_table(
        "dxc_doris_disaggregated_platform",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sqlalchemy_utils.types.uuid.UUIDType(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("fe_replicas", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("be_replicas", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("ms_replicas", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "fe_storage_size",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default="10Gi",
        ),
        sa.Column(
            "be_storage_size",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default="50Gi",
        ),
        sa.Column("platform_fdb_id", sa.Integer(), nullable=False),
        sa.Column("s3_storage_id", sa.Integer(), nullable=False),
        sa.Column("s3_location", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "storage_vault_name",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default="default_s3_vault",
        ),
        sa.Column(
            "compute_group_name",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default="cg1",
        ),
        sa.Column(
            "cloud_instance_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column("ms_cpu_request", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column("ms_cpu_limit", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("ms_mem_request", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("ms_mem_limit", sa.Float(), nullable=False, server_default="2.0"),
        sa.Column("fe_cpu_request", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("fe_cpu_limit", sa.Float(), nullable=False, server_default="2.0"),
        sa.Column("fe_mem_request", sa.Float(), nullable=False, server_default="3.0"),
        sa.Column("fe_mem_limit", sa.Float(), nullable=False, server_default="4.0"),
        sa.Column("fe_jvm_xms_gb", sa.Float(), nullable=True),
        sa.Column("fe_jvm_xmx_gb", sa.Float(), nullable=True),
        sa.Column(
            "fe_jvm_extra_opts",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default="-XX:+UseG1GC",
        ),
        sa.Column("be_cpu_request", sa.Float(), nullable=False, server_default="2.0"),
        sa.Column("be_cpu_limit", sa.Float(), nullable=False, server_default="4.0"),
        sa.Column("be_mem_request", sa.Float(), nullable=False, server_default="4.0"),
        sa.Column("be_mem_limit", sa.Float(), nullable=False, server_default="8.0"),
        sa.Column("be_mem_limit_pct", sa.Integer(), nullable=False, server_default="80"),
        sa.Column(
            "be_max_compaction_threads",
            sa.Integer(),
            nullable=False,
            server_default="4",
        ),
        sa.Column("fe_cluster_role", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "fe_deployment_method",
            _DEPLOYMENT_METHOD_ENUM,
            nullable=False,
            server_default="default",
        ),
        sa.Column("be_cluster_role", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "be_deployment_method",
            _DEPLOYMENT_METHOD_ENUM,
            nullable=False,
            server_default="default",
        ),
        sa.Column("ms_cluster_role", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "ms_deployment_method",
            _DEPLOYMENT_METHOD_ENUM,
            nullable=False,
            server_default="default",
        ),
        sa.Column("admin_password", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "operator_password", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.ForeignKeyConstraint(["project_id"], ["dxc_project.id"]),
        sa.ForeignKeyConstraint(["platform_fdb_id"], ["dxc_foundationdb_platform.id"]),
        sa.ForeignKeyConstraint(["s3_storage_id"], ["dxc_s3_storage.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index(
        op.f("ix_dxc_doris_disaggregated_platform_project_id"),
        "dxc_doris_disaggregated_platform",
        ["project_id"],
        unique=False,
    )

    op.create_table(
        "dxc_doris_disaggregated_platform_state",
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
        sa.Column("query_uri", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("fe_http_uri", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("admin_user", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("admin_password", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("operator_user", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "operator_password", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.ForeignKeyConstraint(
            ["platform_id"], ["dxc_doris_disaggregated_platform.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_dxc_doris_disaggregated_platform_state_platform_id"),
        "dxc_doris_disaggregated_platform_state",
        ["platform_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dxc_doris_disaggregated_platform_state_status"),
        "dxc_doris_disaggregated_platform_state",
        ["status"],
        unique=False,
    )


def _migrate_decoupled_doris_rows() -> None:
    """Copy decoupled Doris rows and update cross-table references (online mode only)."""
    if context.is_offline_mode():
        return

    conn = op.get_bind()
    doris_tbl = _doris_table()
    disagg_tbl = _doris_disaggregated_table()
    doris_state_tbl = _state_table("dxc_doris_platform_state")
    disagg_state_tbl = _state_table("dxc_doris_disaggregated_platform_state")

    decoupled_rows = (
        conn.execute(
            sa.select(doris_tbl).where(doris_tbl.c.deployment_mode == "decoupled")
        )
        .mappings()
        .all()
    )

    id_map: dict[int, int] = {}
    migrated_uuids: list[str] = []
    migrated_names: list[str] = []

    for row in decoupled_rows:
        old_id = row["id"]
        if row["platform_fdb_id"] is None or row["s3_storage_id"] is None:
            logger.warning(
                "Skipping migration of decoupled Doris row id=%s name=%s due to missing platform_fdb_id or s3_storage_id",
                old_id,
                row["name"],
            )
            continue

        values = {col: row[col] for col in _DISAGG_COPY_COLUMNS}
        if not values.get("s3_location"):
            values["s3_location"] = "s3://unconfigured/doris"
        new_id = int(
            conn.execute(
                sa.insert(disagg_tbl).values(**values).returning(disagg_tbl.c.id)
            ).scalar_one()
        )
        id_map[old_id] = new_id
        migrated_uuids.append(_format_uuid_str(row["uuid"]))
        migrated_names.append(row["name"])

        state_rows = (
            conn.execute(
                sa.select(doris_state_tbl).where(doris_state_tbl.c.platform_id == old_id)
            )
            .mappings()
            .all()
        )
        for state_row in state_rows:
            state_values = {col: state_row[col] for col in _STATE_COPY_COLUMNS}
            state_values["platform_id"] = new_id
            extra_data = _parse_json(state_values.get("extra_data"), {})
            if isinstance(extra_data, dict):
                extra_data = {k: v for k, v in extra_data.items() if k != "dr_state"}
            else:
                extra_data = {}
            state_values["extra_data"] = extra_data
            state_values["node_ports"] = _parse_json(
                state_values.get("node_ports"), []
            )
            state_values["cluster_nodes"] = _parse_json(
                state_values.get("cluster_nodes"), []
            )
            conn.execute(sa.insert(disagg_state_tbl).values(**state_values))

    if not id_map:
        return

    old_ids = list(id_map.keys())
    dep_tbl = sa.table(
        "dxc_dependency_tracker",
        sa.column("service_uuid", sa.String()),
        sa.column("service_type", sa.String()),
        sa.column("dependency_uuid", sa.String()),
        sa.column("dependency_type", sa.String()),
    )
    conn.execute(
        sa.update(dep_tbl)
        .where(dep_tbl.c.service_uuid.in_(migrated_uuids))
        .where(dep_tbl.c.service_type == "doris")
        .values(service_type="doris_disaggregated")
    )
    conn.execute(
        sa.update(dep_tbl)
        .where(dep_tbl.c.dependency_uuid.in_(migrated_uuids))
        .where(dep_tbl.c.dependency_type == "doris")
        .values(dependency_type="doris_disaggregated")
    )

    ver_tbl = sa.table(
        "platform_version",
        sa.column("id", sa.Integer()),
        sa.column("service_type", sa.String()),
        sa.column("platform_id", sa.Integer()),
    )
    for old_id, new_id in id_map.items():
        conn.execute(
            sa.update(ver_tbl)
            .where(ver_tbl.c.service_type == "doris")
            .where(ver_tbl.c.platform_id == old_id)
            .values(service_type="doris_disaggregated", platform_id=new_id)
        )

    name_tbl = sa.table(
        "dxc_name_tracker",
        sa.column("name", sa.String()),
        sa.column("module", sa.String()),
    )
    conn.execute(
        sa.update(name_tbl)
        .where(name_tbl.c.name.in_(migrated_names))
        .where(name_tbl.c.module == "dxc_doris_platform")
        .values(module="dxc_doris_disaggregated_platform")
    )

    superset_tbl = sa.table(
        "dxc_superset_platform",
        sa.column("id", sa.Integer()),
        sa.column("doris_ids", sqlalchemy_utils.types.json.JSONType()),
        sa.column("doris_disaggregated_ids", sqlalchemy_utils.types.json.JSONType()),
    )
    for srow in conn.execute(sa.select(superset_tbl)).mappings().all():
        doris_ids = list(_parse_json(srow["doris_ids"], []))
        disagg_ids = list(_parse_json(srow["doris_disaggregated_ids"], []))
        new_doris_ids: list[int] = []
        changed = False
        for did in doris_ids:
            if did in id_map:
                mapped = id_map[did]
                if mapped not in disagg_ids:
                    disagg_ids.append(mapped)
                changed = True
            else:
                new_doris_ids.append(did)
        if changed:
            conn.execute(
                sa.update(superset_tbl)
                .where(superset_tbl.c.id == srow["id"])
                .values(
                    doris_ids=new_doris_ids,
                    doris_disaggregated_ids=disagg_ids,
                )
            )

    dp_tbl = sa.table(
        "dxc_data_platform",
        sa.column("id", sa.Integer()),
        sa.column("services", sqlalchemy_utils.types.json.JSONType()),
        sa.column("deploy_state", sqlalchemy_utils.types.json.JSONType()),
    )
    for drow in conn.execute(sa.select(dp_tbl)).mappings().all():
        services = _parse_json(drow["services"], [])
        deploy_state = _parse_json(drow["deploy_state"], {})
        changed = False
        updated_services = []
        for entry in services:
            if (
                isinstance(entry, dict)
                and entry.get("service_key") == "doris"
                and entry.get("id") in id_map
            ):
                new_id = id_map[entry["id"]]
                updated = dict(entry)
                updated["service_key"] = "doris_disaggregated"
                updated["label"] = "Apache Doris (Disaggregated)"
                updated["id"] = new_id
                updated["route"] = f"/platform/doris-disaggregated/{new_id}"
                if updated.get("step_key") == "doris":
                    updated["step_key"] = "doris_disaggregated"
                    if isinstance(deploy_state, dict):
                        steps = deploy_state.get("steps")
                        if isinstance(steps, dict) and "doris" in steps:
                            steps["doris_disaggregated"] = steps.pop("doris")
                        if deploy_state.get("current_step") == "doris":
                            deploy_state["current_step"] = "doris_disaggregated"
                updated_services.append(updated)
                changed = True
            else:
                updated_services.append(entry)
        if changed:
            conn.execute(
                sa.update(dp_tbl)
                .where(dp_tbl.c.id == drow["id"])
                .values(
                    services=updated_services,
                    deploy_state=deploy_state,
                )
            )

    conn.execute(
        sa.delete(doris_state_tbl).where(doris_state_tbl.c.platform_id.in_(old_ids))
    )
    conn.execute(sa.delete(doris_tbl).where(doris_tbl.c.id.in_(old_ids)))


def _restore_decoupled_doris_rows() -> None:
    """Copy disaggregated Doris rows back into dxc_doris_platform (online mode only)."""
    if context.is_offline_mode():
        return

    conn = op.get_bind()
    doris_tbl = _doris_table()
    disagg_tbl = _doris_disaggregated_table()
    doris_state_tbl = _state_table("dxc_doris_platform_state")
    disagg_state_tbl = _state_table("dxc_doris_disaggregated_platform_state")

    rows = conn.execute(sa.select(disagg_tbl)).mappings().all()
    id_map: dict[int, int] = {}
    migrated_uuids: list[str] = []
    migrated_names: list[str] = []

    for row in rows:
        old_id = row["id"]
        values = {col: row[col] for col in _DISAGG_COPY_COLUMNS}
        values["deployment_mode"] = "decoupled"
        new_id = int(
            conn.execute(
                sa.insert(doris_tbl).values(**values).returning(doris_tbl.c.id)
            ).scalar_one()
        )
        id_map[old_id] = new_id
        migrated_uuids.append(_format_uuid_str(row["uuid"]))
        migrated_names.append(row["name"])

        state_rows = (
            conn.execute(
                sa.select(disagg_state_tbl).where(
                    disagg_state_tbl.c.platform_id == old_id
                )
            )
            .mappings()
            .all()
        )
        for state_row in state_rows:
            state_values = {col: state_row[col] for col in _STATE_COPY_COLUMNS}
            state_values["platform_id"] = new_id
            state_values["extra_data"] = _parse_json(
                state_values.get("extra_data"), {}
            )
            state_values["node_ports"] = _parse_json(
                state_values.get("node_ports"), []
            )
            state_values["cluster_nodes"] = _parse_json(
                state_values.get("cluster_nodes"), []
            )
            conn.execute(sa.insert(doris_state_tbl).values(**state_values))

    if not id_map:
        return

    dep_tbl = sa.table(
        "dxc_dependency_tracker",
        sa.column("service_uuid", sa.String()),
        sa.column("service_type", sa.String()),
        sa.column("dependency_uuid", sa.String()),
        sa.column("dependency_type", sa.String()),
    )
    conn.execute(
        sa.update(dep_tbl)
        .where(dep_tbl.c.service_uuid.in_(migrated_uuids))
        .where(dep_tbl.c.service_type == "doris_disaggregated")
        .values(service_type="doris")
    )
    conn.execute(
        sa.update(dep_tbl)
        .where(dep_tbl.c.dependency_uuid.in_(migrated_uuids))
        .where(dep_tbl.c.dependency_type == "doris_disaggregated")
        .values(dependency_type="doris")
    )

    ver_tbl = sa.table(
        "platform_version",
        sa.column("service_type", sa.String()),
        sa.column("platform_id", sa.Integer()),
    )
    for old_id, new_id in id_map.items():
        conn.execute(
            sa.update(ver_tbl)
            .where(ver_tbl.c.service_type == "doris_disaggregated")
            .where(ver_tbl.c.platform_id == old_id)
            .values(service_type="doris", platform_id=new_id)
        )

    name_tbl = sa.table(
        "dxc_name_tracker",
        sa.column("name", sa.String()),
        sa.column("module", sa.String()),
    )
    conn.execute(
        sa.update(name_tbl)
        .where(name_tbl.c.name.in_(migrated_names))
        .where(name_tbl.c.module == "dxc_doris_disaggregated_platform")
        .values(module="dxc_doris_platform")
    )

    superset_tbl = sa.table(
        "dxc_superset_platform",
        sa.column("id", sa.Integer()),
        sa.column("doris_ids", sqlalchemy_utils.types.json.JSONType()),
        sa.column("doris_disaggregated_ids", sqlalchemy_utils.types.json.JSONType()),
    )
    for srow in conn.execute(sa.select(superset_tbl)).mappings().all():
        doris_ids = list(_parse_json(srow["doris_ids"], []))
        disagg_ids = list(_parse_json(srow["doris_disaggregated_ids"], []))
        changed = False
        for did in disagg_ids:
            if did in id_map:
                mapped = id_map[did]
                if mapped not in doris_ids:
                    doris_ids.append(mapped)
                changed = True
        if changed:
            conn.execute(
                sa.update(superset_tbl)
                .where(superset_tbl.c.id == srow["id"])
                .values(doris_ids=doris_ids)
            )

    dp_tbl = sa.table(
        "dxc_data_platform",
        sa.column("id", sa.Integer()),
        sa.column("services", sqlalchemy_utils.types.json.JSONType()),
        sa.column("deploy_state", sqlalchemy_utils.types.json.JSONType()),
    )
    for drow in conn.execute(sa.select(dp_tbl)).mappings().all():
        services = _parse_json(drow["services"], [])
        deploy_state = _parse_json(drow["deploy_state"], {})
        changed = False
        updated_services = []
        for entry in services:
            if (
                isinstance(entry, dict)
                and entry.get("service_key") == "doris_disaggregated"
                and entry.get("id") in id_map
            ):
                new_id = id_map[entry["id"]]
                updated = dict(entry)
                updated["service_key"] = "doris"
                updated["label"] = "Apache Doris (Decoupled)"
                updated["id"] = new_id
                updated["route"] = f"/platform/doris/{new_id}"
                if updated.get("step_key") == "doris_disaggregated":
                    updated["step_key"] = "doris"
                    if isinstance(deploy_state, dict):
                        steps = deploy_state.get("steps")
                        if isinstance(steps, dict) and "doris_disaggregated" in steps:
                            steps["doris"] = steps.pop("doris_disaggregated")
                        if deploy_state.get("current_step") == "doris_disaggregated":
                            deploy_state["current_step"] = "doris"
                updated_services.append(updated)
                changed = True
            else:
                updated_services.append(entry)
        if changed:
            conn.execute(
                sa.update(dp_tbl)
                .where(dp_tbl.c.id == drow["id"])
                .values(
                    services=updated_services,
                    deploy_state=deploy_state,
                )
            )


def _create_backup_service_tables() -> None:
    """Create backup repository, schedule, record, DDL backup, and export tables."""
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
        sa.Column("table_scope", sa.JSON(), nullable=True, server_default="{}"),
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
        sa.Column("table_scope", sa.JSON(), nullable=True, server_default="{}"),
    )

    op.create_table(
        "dxc_doris_ddl_backup_schedule",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("uuid", sa.String(), nullable=False, unique=True),
        sa.Column("created", sa.DateTime(timezone=True), nullable=True),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
        sa.Column("name", sa.String(), nullable=False, index=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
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
        sa.Column(
            "preset", sa.String(), nullable=False, server_default="full_metadata"
        ),
        sa.Column("databases", sa.String(), nullable=True),
        sa.Column("include_objects", sa.JSON(), nullable=True, server_default="{}"),
        sa.Column("retention_count", sa.Integer(), nullable=False, server_default="7"),
    )

    op.create_table(
        "dxc_doris_ddl_backup_record",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("uuid", sa.String(), nullable=False, unique=True),
        sa.Column("created", sa.DateTime(timezone=True), nullable=True),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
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
        sa.Column("metadata_json", sa.JSON(), nullable=True, server_default="{}"),
        sa.Column(
            "repository_id",
            sa.Integer(),
            sa.ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("job_name", sa.String(), nullable=True),
        sa.Column(
            "preset", sa.String(), nullable=False, server_default="full_metadata"
        ),
        sa.Column("databases", sa.JSON(), nullable=True, server_default="[]"),
        sa.Column("include_objects", sa.JSON(), nullable=True, server_default="{}"),
        sa.Column("object_counts", sa.JSON(), nullable=True, server_default="{}"),
        sa.Column("s3_prefix", sa.String(), nullable=True),
    )

    op.create_table(
        "dxc_doris_export_schedule",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("uuid", sa.String(), nullable=False, unique=True),
        sa.Column("created", sa.DateTime(timezone=True), nullable=True),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
        sa.Column("name", sa.String(), nullable=False, index=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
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
        sa.Column("table_scope", sa.JSON(), nullable=True, server_default="{}"),
        sa.Column("file_format", sa.String(), nullable=False, server_default="parquet"),
        sa.Column("parallelism", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("retention_count", sa.Integer(), nullable=False, server_default="7"),
    )

    op.create_table(
        "dxc_doris_export_record",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("uuid", sa.String(), nullable=False, unique=True),
        sa.Column("created", sa.DateTime(timezone=True), nullable=True),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=True),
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
        sa.Column("metadata_json", sa.JSON(), nullable=True, server_default="{}"),
        sa.Column(
            "repository_id",
            sa.Integer(),
            sa.ForeignKey("dxc_doris_backup_repo.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("job_name", sa.String(), nullable=True),
        sa.Column("file_format", sa.String(), nullable=False, server_default="parquet"),
        sa.Column("tables", sa.JSON(), nullable=True, server_default="[]"),
        sa.Column("s3_prefix", sa.String(), nullable=True),
    )


def _migrate_inline_pgsql_backup_configs() -> None:
    """Backfill PostgreSQL backup repositories and schedules from legacy inline columns."""
    if context.is_offline_mode():
        return

    conn = op.get_bind()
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


def _create_db_object_metadata_tables() -> None:
    """Create generic DB object metadata snapshot and sync state tables."""
    op.create_table(
        "db_object_metadata",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("source_type", sa.String(length=64), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("object_type", sa.String(length=32), nullable=False),
        sa.Column("catalog", sa.String(length=255), nullable=True),
        sa.Column("database", sa.String(length=255), nullable=True),
        sa.Column("schema", sa.String(length=255), nullable=True),
        sa.Column("table", sa.String(length=255), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("table_type", sa.String(length=64), nullable=True),
        sa.Column("full_path", sa.String(length=1024), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_db_object_metadata_source_type", "db_object_metadata", ["source_type"]
    )
    op.create_index(
        "ix_db_object_metadata_source_id", "db_object_metadata", ["source_id"]
    )
    op.create_index(
        "ix_db_object_metadata_object_type", "db_object_metadata", ["object_type"]
    )
    op.create_index("ix_db_object_metadata_name", "db_object_metadata", ["name"])
    op.create_index(
        "ix_db_object_metadata_full_path", "db_object_metadata", ["full_path"]
    )
    op.create_index(
        "ix_db_obj_meta_source_type",
        "db_object_metadata",
        ["source_type", "source_id", "object_type"],
    )
    op.create_index(
        "ix_db_obj_meta_source_path",
        "db_object_metadata",
        ["source_type", "source_id", "full_path"],
    )

    op.create_table(
        "db_metadata_sync_state",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("source_type", sa.String(length=64), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="idle"
        ),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(length=1024), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("source_type", "source_id", name="uq_db_meta_sync_source"),
    )
    op.create_index(
        "ix_db_metadata_sync_state_source_type",
        "db_metadata_sync_state",
        ["source_type"],
    )
    op.create_index(
        "ix_db_metadata_sync_state_source_id", "db_metadata_sync_state", ["source_id"]
    )


def upgrade() -> None:
    """Apply squashed schema changes for the 2026-12-23 release."""
    # 1. dxc_k8s_cluster_status: fdb_operator status and pvcs_details
    with op.batch_alter_table("dxc_k8s_cluster_status", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "fdb_operator_installed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column(
                "fdb_operator_version",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=True,
            )
        )
        batch_op.add_column(
            sa.Column(
                "pvcs_details",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )

    # 2. dxc_foundationdb_platform: S3 backup/restore and DR columns
    with op.batch_alter_table("dxc_foundationdb_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "enable_backup",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column("backup_destination", sa.String(), nullable=True)
        )
        batch_op.add_column(sa.Column("s3_storage_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "backup_snapshot_period_seconds",
                sa.Integer(),
                nullable=False,
                server_default="86400",
            )
        )
        batch_op.add_column(
            sa.Column(
                "backup_agent_count",
                sa.Integer(),
                nullable=False,
                server_default="2",
            )
        )
        batch_op.add_column(
            sa.Column(
                "backup_state",
                sa.String(),
                nullable=False,
                server_default="Running",
            )
        )
        batch_op.add_column(
            sa.Column("restore_source_cluster", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("restore_backup_destination", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("restore_s3_storage_id", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("restore_backup_name", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("restore_key_ranges", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "is_replica",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column("replica_source_id", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "dr_tag",
                sa.String(),
                nullable=False,
                server_default="default",
            )
        )
        batch_op.add_column(
            sa.Column(
                "dr_agent_count",
                sa.Integer(),
                nullable=False,
                server_default="2",
            )
        )
        batch_op.add_column(
            sa.Column("replica_source_connection_string", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("promoted_from_id", sa.Integer(), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_fdb_s3_storage_id",
            "dxc_s3_storage",
            ["s3_storage_id"],
            ["id"],
        )
        batch_op.create_foreign_key(
            "fk_fdb_restore_s3_storage_id",
            "dxc_s3_storage",
            ["restore_s3_storage_id"],
            ["id"],
        )
        batch_op.create_foreign_key(
            "fk_fdb_replica_source_id",
            "dxc_foundationdb_platform",
            ["replica_source_id"],
            ["id"],
        )

    # 3. Split decoupled Apache Doris into doris_disaggregated platform service
    _create_doris_disaggregated_tables()
    with op.batch_alter_table("dxc_superset_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "doris_disaggregated_ids",
                sqlalchemy_utils.types.json.JSONType(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )
    _migrate_decoupled_doris_rows()

    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        _drop_fks_for_columns(
            "dxc_doris_platform", set(_DROPPED_DORIS_COLUMNS), batch_op
        )
        for col_name in _DROPPED_DORIS_COLUMNS:
            batch_op.drop_column(col_name)
        batch_op.add_column(sa.Column("restored_from_id", sa.Integer(), nullable=True))

    # 4. Create backup_service, DDL backup, and export tables; migrate inline PgSQL backups
    _create_backup_service_tables()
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
    _migrate_inline_pgsql_backup_configs()
    with op.batch_alter_table("dxc_pgsql_platform", schema=None) as batch_op:
        _drop_fks_for_columns("dxc_pgsql_platform", {"s3_storage_id"}, batch_op)
        batch_op.drop_column("enable_backup")
        batch_op.drop_column("backup_schedule")
        batch_op.drop_column("backup_destination")
        batch_op.drop_column("backup_retention_policy")
        batch_op.drop_column("backup_encryption")
        batch_op.drop_column("s3_storage_id")

    # 5. Create generic DB object metadata tables
    _create_db_object_metadata_tables()


def downgrade() -> None:
    """Revert squashed schema changes back to revision p8f2a3b4c5d6."""
    # 5. Drop generic DB object metadata tables
    op.drop_table("db_metadata_sync_state")
    op.drop_table("db_object_metadata")

    # 4. Restore inline PgSQL backup columns and drop backup_service/DDL/export tables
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

    for table in (
        "dxc_doris_export_record",
        "dxc_doris_export_schedule",
        "dxc_doris_ddl_backup_record",
        "dxc_doris_ddl_backup_schedule",
        "dxc_doris_backup_record",
        "dxc_doris_backup_schedule",
        "dxc_doris_backup_repo",
        "dxc_pgsql_backup_record",
        "dxc_pgsql_backup_schedule",
        "dxc_pgsql_backup_repo",
    ):
        op.drop_table(table)

    # 3. Restore decoupled Doris columns and merge disaggregated rows back
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.drop_column("restored_from_id")
        batch_op.add_column(
            sa.Column(
                "deployment_mode",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="coupled",
            )
        )
        batch_op.add_column(sa.Column("platform_fdb_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("s3_storage_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("s3_location", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "storage_vault_name",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="default_s3_vault",
            )
        )
        batch_op.add_column(
            sa.Column(
                "compute_group_name",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="cg1",
            )
        )
        batch_op.add_column(
            sa.Column("ms_replicas", sa.Integer(), nullable=False, server_default="1")
        )
        batch_op.add_column(
            sa.Column("ms_cpu_request", sa.Float(), nullable=False, server_default="0.5")
        )
        batch_op.add_column(
            sa.Column("ms_cpu_limit", sa.Float(), nullable=False, server_default="1.0")
        )
        batch_op.add_column(
            sa.Column("ms_mem_request", sa.Float(), nullable=False, server_default="1.0")
        )
        batch_op.add_column(
            sa.Column("ms_mem_limit", sa.Float(), nullable=False, server_default="2.0")
        )
        batch_op.add_column(
            sa.Column(
                "ms_cluster_role", sqlmodel.sql.sqltypes.AutoString(), nullable=True
            )
        )
        batch_op.add_column(
            sa.Column(
                "ms_deployment_method",
                _DEPLOYMENT_METHOD_ENUM,
                nullable=False,
                server_default="default",
            )
        )
        batch_op.create_foreign_key(
            "fk_dxc_doris_platform_platform_fdb_id",
            "dxc_foundationdb_platform",
            ["platform_fdb_id"],
            ["id"],
        )
        batch_op.create_foreign_key(
            "fk_dxc_doris_platform_s3_storage_id",
            "dxc_s3_storage",
            ["s3_storage_id"],
            ["id"],
        )

    _restore_decoupled_doris_rows()

    with op.batch_alter_table("dxc_superset_platform", schema=None) as batch_op:
        batch_op.drop_column("doris_disaggregated_ids")

    op.drop_index(
        op.f("ix_dxc_doris_disaggregated_platform_state_status"),
        table_name="dxc_doris_disaggregated_platform_state",
    )
    op.drop_index(
        op.f("ix_dxc_doris_disaggregated_platform_state_platform_id"),
        table_name="dxc_doris_disaggregated_platform_state",
    )
    op.drop_table("dxc_doris_disaggregated_platform_state")
    op.drop_index(
        op.f("ix_dxc_doris_disaggregated_platform_project_id"),
        table_name="dxc_doris_disaggregated_platform",
    )
    op.drop_table("dxc_doris_disaggregated_platform")

    # 2. Drop FoundationDB DR and backup/restore columns
    with op.batch_alter_table("dxc_foundationdb_platform", schema=None) as batch_op:
        batch_op.drop_constraint("fk_fdb_replica_source_id", type_="foreignkey")
        batch_op.drop_constraint("fk_fdb_restore_s3_storage_id", type_="foreignkey")
        batch_op.drop_constraint("fk_fdb_s3_storage_id", type_="foreignkey")
        batch_op.drop_column("promoted_from_id")
        batch_op.drop_column("replica_source_connection_string")
        batch_op.drop_column("dr_agent_count")
        batch_op.drop_column("dr_tag")
        batch_op.drop_column("replica_source_id")
        batch_op.drop_column("is_replica")
        batch_op.drop_column("restore_key_ranges")
        batch_op.drop_column("restore_backup_name")
        batch_op.drop_column("restore_s3_storage_id")
        batch_op.drop_column("restore_backup_destination")
        batch_op.drop_column("restore_source_cluster")
        batch_op.drop_column("backup_state")
        batch_op.drop_column("backup_agent_count")
        batch_op.drop_column("backup_snapshot_period_seconds")
        batch_op.drop_column("s3_storage_id")
        batch_op.drop_column("backup_destination")
        batch_op.drop_column("enable_backup")

    # 1. Drop fdb_operator status and pvcs_details columns from dxc_k8s_cluster_status
    with op.batch_alter_table("dxc_k8s_cluster_status", schema=None) as batch_op:
        batch_op.drop_column("pvcs_details")
        batch_op.drop_column("fdb_operator_version")
        batch_op.drop_column("fdb_operator_installed")
