# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""per-component placement policy across multi-component platform services

Revision ID: k3a7b8c9d0e1
Revises: j2f6a7b8c9d0
Create Date: 2026-12-10 16:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "k3a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = "j2f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MULTI_COMPONENT_NEW = (
    ("dxc_airflow_platform", ("web", "worker", "scheduler")),
    ("dxc_trino_platform", ("coordinator", "worker")),
    ("dxc_superset_platform", ("web", "worker", "scheduler")),
)

_MULTI_COMPONENT_EXISTING = (
    "dxc_doris_platform",
    "dxc_foundationdb_platform",
)


def upgrade() -> None:
    """Add per-component placement columns and drop global placement columns on multi-component services."""
    for table, components in _MULTI_COMPONENT_NEW:
        with op.batch_alter_table(table, schema=None) as batch_op:
            for comp in components:
                batch_op.add_column(
                    sa.Column(
                        f"{comp}_cluster_role",
                        sqlmodel.sql.sqltypes.AutoString(),
                        nullable=True,
                    )
                )
                batch_op.add_column(
                    sa.Column(
                        f"{comp}_deployment_method",
                        sqlmodel.sql.sqltypes.AutoString(),
                        nullable=False,
                        server_default="default",
                    )
                )

        assignments = ", ".join(
            f"{comp}_cluster_role = cluster_role, "
            f"{comp}_deployment_method = COALESCE(deployment_method, 'default')"
            for comp in components
        )
        op.execute(sa.text(f"UPDATE {table} SET {assignments}"))

        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column("deployment_method")
            batch_op.drop_column("cluster_role")

    for table in _MULTI_COMPONENT_EXISTING:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column("deployment_method")
            batch_op.drop_column("cluster_role")


def downgrade() -> None:
    """Restore global placement columns and drop per-component placement columns."""
    global_enum = sa.Enum(
        "default",
        "prefer_same_node",
        "prefer_different_nodes",
        "require_different_nodes",
        "prefer_different_zones",
        "prefer_different_racks",
        name="platformdeploymentmethod",
        native_enum=False,
    )

    for table in reversed(_MULTI_COMPONENT_EXISTING):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(
                sa.Column(
                    "cluster_role",
                    sqlmodel.sql.sqltypes.AutoString(),
                    nullable=True,
                )
            )
            batch_op.add_column(
                sa.Column(
                    "deployment_method",
                    global_enum,
                    nullable=False,
                    server_default="default",
                )
            )

    for table, components in reversed(_MULTI_COMPONENT_NEW):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(
                sa.Column(
                    "cluster_role",
                    sqlmodel.sql.sqltypes.AutoString(),
                    nullable=True,
                )
            )
            batch_op.add_column(
                sa.Column(
                    "deployment_method",
                    global_enum,
                    nullable=False,
                    server_default="default",
                )
            )

        first = components[0]
        op.execute(
            sa.text(
                f"UPDATE {table} SET cluster_role = {first}_cluster_role, "
                f"deployment_method = COALESCE({first}_deployment_method, 'default')"
            )
        )

        with op.batch_alter_table(table, schema=None) as batch_op:
            for comp in reversed(components):
                batch_op.drop_column(f"{comp}_deployment_method")
                batch_op.drop_column(f"{comp}_cluster_role")
