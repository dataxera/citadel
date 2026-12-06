# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add dxc_enterprise_license table

Revision ID: u6f8b0d24a57
Revises: t5e7a9c13f46
Create Date: 2026-12-06 15:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils


# revision identifiers, used by Alembic.
revision: str = "u6f8b0d24a57"
down_revision: Union[str, Sequence[str], None] = "t5e7a9c13f46"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create dxc_enterprise_license table."""
    op.create_table(
        "dxc_enterprise_license",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sqlalchemy_utils.UUIDType(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modified", sa.DateTime(timezone=True), nullable=False),
        sa.Column("license_id", sa.String(), nullable=False),
        sa.Column("customer_name", sa.String(), nullable=False),
        sa.Column("customer_email", sa.String(), nullable=True),
        sa.Column("order_ref", sa.String(), nullable=True),
        sa.Column("edition", sa.String(), nullable=False),
        sa.Column("licensed_vcpu", sa.Integer(), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("not_before", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_license", sa.Text(), nullable=False),
        sa.Column("uploaded_by", sa.String(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dxc_enterprise_license_license_id", "dxc_enterprise_license", ["license_id"])
    op.create_index("ix_dxc_enterprise_license_is_active", "dxc_enterprise_license", ["is_active"])


def downgrade() -> None:
    """Drop dxc_enterprise_license table."""
    op.drop_index("ix_dxc_enterprise_license_is_active", table_name="dxc_enterprise_license")
    op.drop_index("ix_dxc_enterprise_license_license_id", table_name="dxc_enterprise_license")
    op.drop_table("dxc_enterprise_license")
