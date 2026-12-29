# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Convert Doris backup retention from count-based to duration-based policy.

Revision ID: c3d4e5f6a7b9
Revises: b2c3d4e5f6a8
Create Date: 2026-12-29 15:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b9"
down_revision: Union[str, None] = "b2c3d4e5f6a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE_COLUMNS = (
    ("dxc_doris_backup_repo", "default_retention_count"),
    ("dxc_doris_backup_schedule", "retention_count"),
    ("dxc_doris_ddl_backup_schedule", "retention_count"),
    ("dxc_doris_export_schedule", "retention_count"),
)


def upgrade() -> None:
    """Replace integer retention count columns with string retention_policy (e.g. '30d')."""
    bind = op.get_bind()
    for table_name, old_col in _TABLE_COLUMNS:
        op.add_column(
            table_name,
            sa.Column(
                "retention_policy",
                sa.String(),
                nullable=False,
                server_default="30d",
            ),
        )
        rows = bind.execute(
            sa.text(f"SELECT id, {old_col} FROM {table_name}")
        ).fetchall()
        for row_id, old_val in rows:
            days = int(old_val) if old_val and int(old_val) > 0 else 30
            bind.execute(
                sa.text(
                    f"UPDATE {table_name} SET retention_policy = :policy WHERE id = :id"
                ),
                {"policy": f"{days}d", "id": row_id},
            )
        op.drop_column(table_name, old_col)


def downgrade() -> None:
    """Restore integer retention count columns from string retention_policy."""
    bind = op.get_bind()
    for table_name, old_col in _TABLE_COLUMNS:
        op.add_column(
            table_name,
            sa.Column(
                old_col,
                sa.Integer(),
                nullable=False,
                server_default="30",
            ),
        )
        rows = bind.execute(
            sa.text(f"SELECT id, retention_policy FROM {table_name}")
        ).fetchall()
        for row_id, policy in rows:
            val = 30
            if isinstance(policy, str) and policy.strip():
                raw = policy.strip().lower()
                if raw.endswith("d") and raw[:-1].isdigit():
                    val = max(1, min(365, int(raw[:-1])))
                elif raw.endswith("w") and raw[:-1].isdigit():
                    val = max(1, min(365, int(raw[:-1]) * 7))
                elif raw.endswith("h") and raw[:-1].isdigit():
                    val = max(1, min(365, (int(raw[:-1]) + 23) // 24))
            bind.execute(
                sa.text(
                    f"UPDATE {table_name} SET {old_col} = :val WHERE id = :id"
                ),
                {"val": val, "id": row_id},
            )
        op.drop_column(table_name, "retention_policy")
