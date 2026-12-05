# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Make ContainerRegistry global and add container_registry_ids to Project

Revision ID: k6c9f3a74b85
Revises: j5b8e2f63a74
Create Date: 2026-12-05 17:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils


# revision identifiers, used by Alembic.
revision: str = "k6c9f3a74b85"
down_revision: Union[str, Sequence[str], None] = "j5b8e2f63a74"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop project_id from dxc_container_registry and add container_registry_ids to dxc_project."""
    op.drop_index(
        op.f("ix_dxc_container_registry_project_id"),
        table_name="dxc_container_registry",
    )
    with op.batch_alter_table("dxc_container_registry", schema=None) as batch_op:
        batch_op.drop_column("project_id")

    op.add_column(
        "dxc_project",
        sa.Column(
            "container_registry_ids",
            sqlalchemy_utils.types.json.JSONType(),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Restore project_id on dxc_container_registry and remove container_registry_ids from dxc_project."""
    op.drop_column("dxc_project", "container_registry_ids")

    with op.batch_alter_table("dxc_container_registry", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("project_id", sa.Integer(), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_dxc_container_registry_project_id",
            "dxc_project",
            ["project_id"],
            ["id"],
        )
    op.create_index(
        op.f("ix_dxc_container_registry_project_id"),
        "dxc_container_registry",
        ["project_id"],
        unique=False,
    )
