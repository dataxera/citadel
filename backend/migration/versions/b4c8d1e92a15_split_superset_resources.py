# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Split Superset resource fields into web, worker, and scheduler

Revision ID: b4c8d1e92a15
Revises: a3f9b2c71d04
Create Date: 2026-12-09 09:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b4c8d1e92a15"
down_revision: Union[str, Sequence[str], None] = "a3f9b2c71d04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add per-component resource columns to dxc_superset_platform and migrate existing values."""
    with op.batch_alter_table("dxc_superset_platform") as batch_op:
        batch_op.add_column(sa.Column("web_cpu_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("web_cpu_limit", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("web_mem_request", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("web_mem_limit", sa.Float(), nullable=False, server_default="4.0"))
        batch_op.add_column(sa.Column("worker_cpu_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("worker_cpu_limit", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("worker_mem_request", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("worker_mem_limit", sa.Float(), nullable=False, server_default="4.0"))
        batch_op.add_column(sa.Column("scheduler_cpu_request", sa.Float(), nullable=False, server_default="0.25"))
        batch_op.add_column(sa.Column("scheduler_cpu_limit", sa.Float(), nullable=False, server_default="1.0"))
        batch_op.add_column(sa.Column("scheduler_mem_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("scheduler_mem_limit", sa.Float(), nullable=False, server_default="1.0"))

    op.execute(
        """
        UPDATE dxc_superset_platform
        SET web_cpu_request = cpu_request,
            web_cpu_limit = cpu_limit,
            web_mem_request = mem_request,
            web_mem_limit = mem_limit,
            worker_cpu_request = cpu_request,
            worker_cpu_limit = cpu_limit,
            worker_mem_request = mem_request,
            worker_mem_limit = mem_limit
        """
    )

    with op.batch_alter_table("dxc_superset_platform") as batch_op:
        batch_op.drop_column("cpu_request")
        batch_op.drop_column("cpu_limit")
        batch_op.drop_column("mem_request")
        batch_op.drop_column("mem_limit")


def downgrade() -> None:
    """Restore shared resource columns on dxc_superset_platform."""
    with op.batch_alter_table("dxc_superset_platform") as batch_op:
        batch_op.add_column(sa.Column("cpu_request", sa.Float(), nullable=False, server_default="0.5"))
        batch_op.add_column(sa.Column("cpu_limit", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("mem_request", sa.Float(), nullable=False, server_default="2.0"))
        batch_op.add_column(sa.Column("mem_limit", sa.Float(), nullable=False, server_default="4.0"))

    op.execute(
        """
        UPDATE dxc_superset_platform
        SET cpu_request = web_cpu_request,
            cpu_limit = web_cpu_limit,
            mem_request = web_mem_request,
            mem_limit = web_mem_limit
        """
    )

    with op.batch_alter_table("dxc_superset_platform") as batch_op:
        batch_op.drop_column("scheduler_mem_limit")
        batch_op.drop_column("scheduler_mem_request")
        batch_op.drop_column("scheduler_cpu_limit")
        batch_op.drop_column("scheduler_cpu_request")
        batch_op.drop_column("worker_mem_limit")
        batch_op.drop_column("worker_mem_request")
        batch_op.drop_column("worker_cpu_limit")
        batch_op.drop_column("worker_cpu_request")
        batch_op.drop_column("web_mem_limit")
        batch_op.drop_column("web_mem_request")
        batch_op.drop_column("web_cpu_limit")
        batch_op.drop_column("web_cpu_request")
