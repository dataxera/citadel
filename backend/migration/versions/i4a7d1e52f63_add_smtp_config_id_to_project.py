# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add smtp_config_id column to dxc_project

Revision ID: i4a7d1e52f63
Revises: g2e5b9c30d21, h3f6c0d41e52
Create Date: 2026-12-04 22:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "i4a7d1e52f63"
down_revision: Union[str, Sequence[str], None] = ("g2e5b9c30d21", "h3f6c0d41e52")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add optional smtp_config_id foreign key column to dxc_project."""
    op.add_column(
        "dxc_project",
        sa.Column("smtp_config_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_dxc_project_smtp_config_id",
        "dxc_project",
        "dxc_smtp_config",
        ["smtp_config_id"],
        ["id"],
    )


def downgrade() -> None:
    """Remove smtp_config_id foreign key column from dxc_project."""
    op.drop_constraint(
        "fk_dxc_project_smtp_config_id",
        "dxc_project",
        type_="foreignkey",
    )
    op.drop_column("dxc_project", "smtp_config_id")
