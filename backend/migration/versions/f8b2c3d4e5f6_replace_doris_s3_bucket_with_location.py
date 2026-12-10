# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""replace doris s3_bucket and s3_prefix with s3_location

Revision ID: f8b2c3d4e5f6
Revises: e7a1b2c3d4e5
Create Date: 2026-12-10 10:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "f8b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "e7a1b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Replace s3_bucket and s3_prefix columns with s3_location on dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("s3_location", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.drop_column("s3_prefix")
        batch_op.drop_column("s3_bucket")


def downgrade() -> None:
    """Restore s3_bucket and s3_prefix columns on dxc_doris_platform."""
    with op.batch_alter_table("dxc_doris_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("s3_bucket", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "s3_prefix",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="doris",
            )
        )
        batch_op.drop_column("s3_location")
