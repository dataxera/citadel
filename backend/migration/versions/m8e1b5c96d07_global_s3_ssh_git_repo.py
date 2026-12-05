# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Make S3Storage, SSHKey, and GitRepo global resources

Revision ID: m8e1b5c96d07
Revises: l7d0a4b85c96
Create Date: 2026-12-05 17:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "m8e1b5c96d07"
down_revision: Union[str, Sequence[str], None] = "l7d0a4b85c96"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLES = [
    ("dxc_s3_storage", "ix_dxc_s3_storage_project_id"),
    ("dxc_ssh_key", "ix_dxc_ssh_key_project_id"),
    ("dxc_git_repo", "ix_dxc_git_repo_project_id"),
]


def upgrade() -> None:
    """Drop project_id from dxc_s3_storage, dxc_ssh_key, and dxc_git_repo."""
    for table_name, index_name in _TABLES:
        op.drop_index(op.f(index_name), table_name=table_name)
        with op.batch_alter_table(table_name, schema=None) as batch_op:
            batch_op.drop_column("project_id")


def downgrade() -> None:
    """Restore project_id on dxc_s3_storage, dxc_ssh_key, and dxc_git_repo."""
    for table_name, index_name in reversed(_TABLES):
        with op.batch_alter_table(table_name, schema=None) as batch_op:
            batch_op.add_column(sa.Column("project_id", sa.Integer(), nullable=True))
            batch_op.create_foreign_key(
                f"fk_{table_name}_project_id",
                "dxc_project",
                ["project_id"],
                ["id"],
            )
        op.create_index(op.f(index_name), table_name, ["project_id"], unique=False)
