# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""foundationdb per-component placement fields

Revision ID: j2f6a7b8c9d0
Revises: i1e5f6a7b8c9
Create Date: 2026-12-10 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "j2f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "i1e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add per-component placement columns to dxc_foundationdb_platform."""
    with op.batch_alter_table("dxc_foundationdb_platform", schema=None) as batch_op:
        for comp in ("controller", "log", "storage", "stateless"):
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


def downgrade() -> None:
    """Remove per-component placement columns from dxc_foundationdb_platform."""
    with op.batch_alter_table("dxc_foundationdb_platform", schema=None) as batch_op:
        for comp in ("stateless", "storage", "log", "controller"):
            batch_op.drop_column(f"{comp}_deployment_method")
            batch_op.drop_column(f"{comp}_cluster_role")
