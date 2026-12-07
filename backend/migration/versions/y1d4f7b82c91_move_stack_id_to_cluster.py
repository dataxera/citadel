# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Move stack_id from dxc_project to dxc_k8s_cluster

Revision ID: y1d4f7b82c91
Revises: x9c1e3a57d80
Create Date: 2026-12-07 20:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "y1d4f7b82c91"
down_revision: Union[str, Sequence[str], None] = "x9c1e3a57d80"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Move stack_id foreign key from dxc_project to dxc_k8s_cluster."""
    with op.batch_alter_table("dxc_k8s_cluster") as batch_op:
        batch_op.add_column(sa.Column("stack_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_dxc_k8s_cluster_stack_id",
            "dxc_stack",
            ["stack_id"],
            ["id"],
        )
        batch_op.create_index(
            op.f("ix_dxc_k8s_cluster_stack_id"), ["stack_id"], unique=False
        )

    op.execute(
        sa.text(
            """
            UPDATE dxc_k8s_cluster
            SET stack_id = (
                SELECT MAX(p.stack_id)
                FROM dxc_project p
                WHERE p.k8s_cluster_id = dxc_k8s_cluster.id
                  AND p.stack_id IS NOT NULL
            )
            WHERE stack_id IS NULL
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE dxc_k8s_cluster
            SET stack_id = (SELECT MAX(id) FROM dxc_stack)
            WHERE stack_id IS NULL
              AND EXISTS (SELECT 1 FROM dxc_stack)
            """
        )
    )

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    proj_fks = [
        fk["name"]
        for fk in inspector.get_foreign_keys("dxc_project")
        if fk.get("constrained_columns") == ["stack_id"] and fk.get("name")
    ]
    proj_indexes = {idx["name"] for idx in inspector.get_indexes("dxc_project")}
    idx_name = op.f("ix_dxc_project_stack_id")

    with op.batch_alter_table("dxc_project") as batch_op:
        if idx_name in proj_indexes:
            batch_op.drop_index(idx_name)
        for fk_name in proj_fks:
            batch_op.drop_constraint(fk_name, type_="foreignkey")
        batch_op.drop_column("stack_id")


def downgrade() -> None:
    """Restore stack_id on dxc_project and remove it from dxc_k8s_cluster."""
    with op.batch_alter_table("dxc_project") as batch_op:
        batch_op.add_column(sa.Column("stack_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_dxc_project_stack_id",
            "dxc_stack",
            ["stack_id"],
            ["id"],
        )
        batch_op.create_index(
            op.f("ix_dxc_project_stack_id"), ["stack_id"], unique=False
        )

    op.execute(
        sa.text(
            """
            UPDATE dxc_project
            SET stack_id = (
                SELECT c.stack_id
                FROM dxc_k8s_cluster c
                WHERE c.id = dxc_project.k8s_cluster_id
            )
            WHERE stack_id IS NULL
            """
        )
    )

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cls_fks = [
        fk["name"]
        for fk in inspector.get_foreign_keys("dxc_k8s_cluster")
        if fk.get("constrained_columns") == ["stack_id"] and fk.get("name")
    ]
    cls_indexes = {idx["name"] for idx in inspector.get_indexes("dxc_k8s_cluster")}
    idx_name = op.f("ix_dxc_k8s_cluster_stack_id")

    with op.batch_alter_table("dxc_k8s_cluster") as batch_op:
        if idx_name in cls_indexes:
            batch_op.drop_index(idx_name)
        for fk_name in cls_fks:
            batch_op.drop_constraint(fk_name, type_="foreignkey")
        batch_op.drop_column("stack_id")
