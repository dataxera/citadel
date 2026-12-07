# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add supported_k8s_versions to dxc_stack

Revision ID: z2e8a9c14f03
Revises: y1d4f7b82c91
Create Date: 2026-12-08 00:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy_utils import JSONType


# revision identifiers, used by Alembic.
revision: str = "z2e8a9c14f03"
down_revision: Union[str, Sequence[str], None] = "y1d4f7b82c91"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add supported_k8s_versions column to dxc_stack."""
    with op.batch_alter_table("dxc_stack") as batch_op:
        batch_op.add_column(
            sa.Column(
                "supported_k8s_versions",
                JSONType(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )


def downgrade() -> None:
    """Remove supported_k8s_versions column from dxc_stack."""
    with op.batch_alter_table("dxc_stack") as batch_op:
        batch_op.drop_column("supported_k8s_versions")
