# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""align backup_service tables with citadel.fw.model.Base columns (uuid, created, modified)

Revision ID: z9e3f4a5b6c7
Revises: z8d2e3f4a5b6
Create Date: 2026-12-23 14:06:00.000000

"""
from typing import Sequence, Union
from uuid import uuid4

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "z9e3f4a5b6c7"
down_revision: Union[str, None] = "z8d2e3f4a5b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BACKUP_TABLES = (
    "dxc_pgsql_backup_repo",
    "dxc_pgsql_backup_schedule",
    "dxc_pgsql_backup_record",
    "dxc_doris_backup_repo",
    "dxc_doris_backup_schedule",
    "dxc_doris_backup_record",
)


def _get_columns(conn: sa.Connection, table_name: str) -> set[str]:
    """Return the set of existing column names for the given table."""
    inspector = sa.inspect(conn)
    return {col["name"] for col in inspector.get_columns(table_name)}


def upgrade() -> None:
    """Add uuid and rename created_at/updated_at to created/modified if needed."""
    conn = op.get_bind()
    for table in BACKUP_TABLES:
        cols = _get_columns(conn, table)

        if "uuid" not in cols:
            op.add_column(table, sa.Column("uuid", sa.Uuid(), nullable=True))
            rows = conn.execute(sa.text(f"SELECT id FROM {table}")).fetchall()
            for (row_id,) in rows:
                conn.execute(
                    sa.text(f"UPDATE {table} SET uuid = :u WHERE id = :id"),
                    {"u": str(uuid4()), "id": row_id},
                )
            with op.batch_alter_table(table, schema=None) as batch_op:
                batch_op.alter_column("uuid", nullable=False)

        if "created" not in cols:
            if "created_at" in cols:
                conn.execute(
                    sa.text(
                        f"UPDATE {table} SET created_at = CURRENT_TIMESTAMP WHERE created_at IS NULL"
                    )
                )
                with op.batch_alter_table(table, schema=None) as batch_op:
                    batch_op.alter_column(
                        "created_at",
                        new_column_name="created",
                        existing_type=sa.DateTime(timezone=True),
                        nullable=False,
                        server_default=sa.text("CURRENT_TIMESTAMP"),
                    )
            else:
                op.add_column(
                    table,
                    sa.Column(
                        "created",
                        sa.DateTime(timezone=True),
                        nullable=False,
                        server_default=sa.text("CURRENT_TIMESTAMP"),
                    ),
                )

        if "modified" not in cols:
            if "updated_at" in cols:
                conn.execute(
                    sa.text(
                        f"UPDATE {table} SET updated_at = CURRENT_TIMESTAMP WHERE updated_at IS NULL"
                    )
                )
                with op.batch_alter_table(table, schema=None) as batch_op:
                    batch_op.alter_column(
                        "updated_at",
                        new_column_name="modified",
                        existing_type=sa.DateTime(timezone=True),
                        nullable=False,
                        server_default=sa.text("CURRENT_TIMESTAMP"),
                    )
            else:
                op.add_column(
                    table,
                    sa.Column(
                        "modified",
                        sa.DateTime(timezone=True),
                        nullable=False,
                        server_default=sa.text("CURRENT_TIMESTAMP"),
                    ),
                )


def downgrade() -> None:
    """No-op downgrade because z8d2e3f4a5b6 already defines the canonical Base columns."""
    pass
