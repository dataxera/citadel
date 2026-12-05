# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Make ContainerRegistry, TrustedCert, S3Storage, SSHKey, GitRepo, and DatabaseSource global

Revision ID: n9f2c6d07e18
Revises: j5b8e2f63a74
Create Date: 2026-12-05 19:33:18.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils


# revision identifiers, used by Alembic.
revision: str = "n9f2c6d07e18"
down_revision: Union[str, Sequence[str], None] = "j5b8e2f63a74"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_GLOBAL_TABLES = [
    ("dxc_container_registry", "ix_dxc_container_registry_project_id"),
    ("dxc_trusted_cert", "ix_dxc_trusted_cert_project_id"),
    ("dxc_s3_storage", "ix_dxc_s3_storage_project_id"),
    ("dxc_ssh_key", "ix_dxc_ssh_key_project_id"),
    ("dxc_git_repo", "ix_dxc_git_repo_project_id"),
    ("dxc_database_source", "ix_dxc_database_source_project_id"),
]

_PROJECT_JSON_COLUMNS = [
    "container_registry_ids",
    "trusted_cert_ids",
]


def upgrade() -> None:
    """Drop project_id from globalized resource tables and add association columns to dxc_project."""
    for table_name, index_name in _GLOBAL_TABLES:
        op.drop_index(op.f(index_name), table_name=table_name)
        with op.batch_alter_table(table_name, schema=None) as batch_op:
            batch_op.drop_column("project_id")

    for column_name in _PROJECT_JSON_COLUMNS:
        op.add_column(
            "dxc_project",
            sa.Column(
                column_name,
                sqlalchemy_utils.types.json.JSONType(),
                server_default=sa.text("'[]'"),
                nullable=False,
            ),
        )


def downgrade() -> None:
    """Remove association columns from dxc_project and restore project_id on resource tables."""
    for column_name in reversed(_PROJECT_JSON_COLUMNS):
        op.drop_column("dxc_project", column_name)

    for table_name, index_name in reversed(_GLOBAL_TABLES):
        with op.batch_alter_table(table_name, schema=None) as batch_op:
            batch_op.add_column(sa.Column("project_id", sa.Integer(), nullable=True))
            batch_op.create_foreign_key(
                f"fk_{table_name}_project_id",
                "dxc_project",
                ["project_id"],
                ["id"],
            )
        op.create_index(op.f(index_name), table_name, ["project_id"], unique=False)
