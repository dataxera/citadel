# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""foundationdb per-component resource allocation

Revision ID: i1e5f6a7b8c9
Revises: h0d4e5f6a7b8
Create Date: 2026-12-10 14:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "i1e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "h0d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Replace shared FDB CPU/mem columns with per-component resource columns."""
    with op.batch_alter_table("dxc_foundationdb_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "controller_cpu_request", sa.Float(), nullable=False, server_default="0.25"
            )
        )
        batch_op.add_column(
            sa.Column(
                "controller_cpu_limit", sa.Float(), nullable=False, server_default="0.5"
            )
        )
        batch_op.add_column(
            sa.Column(
                "controller_mem_request", sa.Float(), nullable=False, server_default="0.5"
            )
        )
        batch_op.add_column(
            sa.Column(
                "controller_mem_limit", sa.Float(), nullable=False, server_default="1.0"
            )
        )
        for prefix in ("log", "storage"):
            batch_op.add_column(
                sa.Column(
                    f"{prefix}_cpu_request", sa.Float(), nullable=False, server_default="0.5"
                )
            )
            batch_op.add_column(
                sa.Column(
                    f"{prefix}_cpu_limit", sa.Float(), nullable=False, server_default="1.0"
                )
            )
            batch_op.add_column(
                sa.Column(
                    f"{prefix}_mem_request", sa.Float(), nullable=False, server_default="2.0"
                )
            )
            batch_op.add_column(
                sa.Column(
                    f"{prefix}_mem_limit", sa.Float(), nullable=False, server_default="4.0"
                )
            )
        batch_op.add_column(
            sa.Column(
                "log_storage_size",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="10Gi",
            )
        )
        batch_op.add_column(
            sa.Column(
                "stateless_cpu_request", sa.Float(), nullable=False, server_default="0.5"
            )
        )
        batch_op.add_column(
            sa.Column(
                "stateless_cpu_limit", sa.Float(), nullable=False, server_default="1.0"
            )
        )
        batch_op.add_column(
            sa.Column(
                "stateless_mem_request", sa.Float(), nullable=False, server_default="1.0"
            )
        )
        batch_op.add_column(
            sa.Column(
                "stateless_mem_limit", sa.Float(), nullable=False, server_default="2.0"
            )
        )
        for col in ("cpu_request", "cpu_limit", "mem_request", "mem_limit"):
            batch_op.drop_column(col)


def downgrade() -> None:
    """Restore shared FDB CPU/mem columns and drop per-component resource columns."""
    with op.batch_alter_table("dxc_foundationdb_platform", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("cpu_request", sa.Float(), nullable=False, server_default="0.5")
        )
        batch_op.add_column(
            sa.Column("cpu_limit", sa.Float(), nullable=False, server_default="1.0")
        )
        batch_op.add_column(
            sa.Column("mem_request", sa.Float(), nullable=False, server_default="2.0")
        )
        batch_op.add_column(
            sa.Column("mem_limit", sa.Float(), nullable=False, server_default="4.0")
        )
        for col in (
            "stateless_mem_limit",
            "stateless_mem_request",
            "stateless_cpu_limit",
            "stateless_cpu_request",
            "log_storage_size",
            "storage_mem_limit",
            "storage_mem_request",
            "storage_cpu_limit",
            "storage_cpu_request",
            "log_mem_limit",
            "log_mem_request",
            "log_cpu_limit",
            "log_cpu_request",
            "controller_mem_limit",
            "controller_mem_request",
            "controller_cpu_limit",
            "controller_cpu_request",
        ):
            batch_op.drop_column(col)
