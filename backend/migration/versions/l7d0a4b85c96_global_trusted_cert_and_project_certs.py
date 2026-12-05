# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Make TrustedCert global and add trusted_cert_ids to Project

Revision ID: l7d0a4b85c96
Revises: k6c9f3a74b85
Create Date: 2026-12-05 17:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils


# revision identifiers, used by Alembic.
revision: str = "l7d0a4b85c96"
down_revision: Union[str, Sequence[str], None] = "k6c9f3a74b85"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop project_id from dxc_trusted_cert and add trusted_cert_ids to dxc_project."""
    op.drop_index(
        op.f("ix_dxc_trusted_cert_project_id"),
        table_name="dxc_trusted_cert",
    )
    with op.batch_alter_table("dxc_trusted_cert", schema=None) as batch_op:
        batch_op.drop_column("project_id")

    op.add_column(
        "dxc_project",
        sa.Column(
            "trusted_cert_ids",
            sqlalchemy_utils.types.json.JSONType(),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Restore project_id on dxc_trusted_cert and remove trusted_cert_ids from dxc_project."""
    op.drop_column("dxc_project", "trusted_cert_ids")

    with op.batch_alter_table("dxc_trusted_cert", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("project_id", sa.Integer(), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_dxc_trusted_cert_project_id",
            "dxc_project",
            ["project_id"],
            ["id"],
        )
    op.create_index(
        op.f("ix_dxc_trusted_cert_project_id"),
        "dxc_trusted_cert",
        ["project_id"],
        unique=False,
    )
