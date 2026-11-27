# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Remove redis_enabled column from airflow platform

Revision ID: f1d4a8b29c10
Revises: e9c3f5a14b32
Create Date: 2026-11-22 19:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f1d4a8b29c10'
down_revision: Union[str, Sequence[str], None] = 'e9c3f5a14b32'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema by removing redis_enabled column from dxc_airflow_platform."""
    op.drop_column('dxc_airflow_platform', 'redis_enabled')


def downgrade() -> None:
    """Downgrade schema by restoring redis_enabled column to dxc_airflow_platform."""
    op.add_column(
        'dxc_airflow_platform',
        sa.Column(
            'redis_enabled',
            sa.Boolean(),
            server_default=sa.text('true'),
            nullable=False,
        ),
    )
