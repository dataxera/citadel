# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Make DatabaseSource a global resource

Revision ID: n9f2c6d07e18
Revises: m8e1b5c96d07
Create Date: 2026-12-05 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "n9f2c6d07e18"
down_revision: Union[str, Sequence[str], None] = "m8e1b5c96d07"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop project_id from dxc_database_source."""
    op.drop_index(
        op.f("ix_dxc_database_source_project_id"),
        table_name="dxc_database_source",
    )
    with op.batch_alter_table("dxc_database_source", schema=None) as batch_op:
        batch_op.drop_column("project_id")


def downgrade() -> None:
    """Restore project_id on dxc_database_source."""
    with op.batch_alter_table("dxc_database_source", schema=None) as batch_op:
        batch_op.add_column(sa.Column("project_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_dxc_database_source_project_id",
            "dxc_project",
            ["project_id"],
            ["id"],
        )
    op.create_index(
        op.f("ix_dxc_database_source_project_id"),
        "dxc_database_source",
        ["project_id"],
        unique=False,
    )
