# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""remove cold DR standby columns from dxc_doris_platform

Revision ID: w5a9b0c1d2e3
Revises: v4f8a9b0c1d2
Create Date: 2026-12-21 15:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "w5a9b0c1d2e3"
down_revision: Union[str, None] = "v4f8a9b0c1d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop cold DR standby columns and foreign key from dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_dxc_doris_platform_dr_source_id", type_="foreignkey"
        )
        batch_op.drop_column("dr_source_id")
        batch_op.drop_column("is_dr_standby")


def downgrade() -> None:
    """Re-add cold DR standby columns and foreign key to dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_dr_standby",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(sa.Column("dr_source_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_dxc_doris_platform_dr_source_id",
            "dxc_doris_platform",
            ["dr_source_id"],
            ["id"],
        )
