# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add platform_version table

Revision ID: h3f6c0d41e52
Revises: a2b4c6d8e0f1
Create Date: 2026-12-04 22:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "h3f6c0d41e52"
down_revision: Union[str, Sequence[str], None] = "a2b4c6d8e0f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create platform_version table and indexes."""
    op.create_table(
        "platform_version",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sqlalchemy_utils.types.uuid.UUIDType(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("service_type", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False),
        sa.Column("platform_id", sa.Integer(), nullable=False),
        sa.Column("platform_uuid", sqlalchemy_utils.types.uuid.UUIDType(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("action", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column("snapshot", sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column("changed_fields", sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column("change_summary", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=True),
        sa.Column("created_by", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "service_type",
            "platform_id",
            "version",
            name="uq_platform_version_instance",
        ),
    )
    op.create_index(
        op.f("ix_platform_version_project_id"),
        "platform_version",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_platform_version_service_type"),
        "platform_version",
        ["service_type"],
        unique=False,
    )
    op.create_index(
        op.f("ix_platform_version_platform_id"),
        "platform_version",
        ["platform_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_platform_version_platform_uuid"),
        "platform_version",
        ["platform_uuid"],
        unique=False,
    )
    op.create_index(
        op.f("ix_platform_version_version"),
        "platform_version",
        ["version"],
        unique=False,
    )


def downgrade() -> None:
    """Drop platform_version table and indexes."""
    op.drop_index(op.f("ix_platform_version_version"), table_name="platform_version")
    op.drop_index(op.f("ix_platform_version_platform_uuid"), table_name="platform_version")
    op.drop_index(op.f("ix_platform_version_platform_id"), table_name="platform_version")
    op.drop_index(op.f("ix_platform_version_service_type"), table_name="platform_version")
    op.drop_index(op.f("ix_platform_version_project_id"), table_name="platform_version")
    op.drop_table("platform_version")
