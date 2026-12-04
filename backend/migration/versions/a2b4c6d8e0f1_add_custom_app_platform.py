# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Add custom app platform tables

Revision ID: a2b4c6d8e0f1
Revises: f1d4a8b29c10
Create Date: 2026-11-27 22:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy_utils
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = 'a2b4c6d8e0f1'
down_revision: Union[str, Sequence[str], None] = 'f1d4a8b29c10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create dxc_custom_app_platform and dxc_custom_app_platform_state tables."""
    op.create_table(
        'dxc_custom_app_platform',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('uuid', sqlalchemy_utils.types.uuid.UUIDType(), nullable=False),
        sa.Column('created', sa.DateTime(timezone=True), nullable=False),
        sa.Column('modified', sa.DateTime(timezone=True), nullable=False),
        sa.Column('name', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('title', sa.String(length=500), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('cluster_role', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            'deployment_method',
            sa.Enum(
                'default',
                'prefer_same_node',
                'prefer_different_nodes',
                'require_different_nodes',
                'prefer_different_zones',
                'prefer_different_racks',
                name='platformdeploymentmethod',
                native_enum=False,
            ),
            server_default='default',
            nullable=False,
        ),
        sa.Column('container_url', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('http_port', sa.Integer(), nullable=False),
        sa.Column('replicas', sa.Integer(), nullable=False),
        sa.Column('command', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('args', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('env_vars', sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column('env_secrets', sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column('enable_load_balancer', sa.Boolean(), nullable=False),
        sa.Column('load_balancer_ports', sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column('cpu_request', sa.Float(), nullable=False),
        sa.Column('cpu_limit', sa.Float(), nullable=False),
        sa.Column('mem_request', sa.Float(), nullable=False),
        sa.Column('mem_limit', sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['dxc_project.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )
    op.create_index(
        op.f('ix_dxc_custom_app_platform_project_id'),
        'dxc_custom_app_platform',
        ['project_id'],
        unique=False,
    )

    op.create_table(
        'dxc_custom_app_platform_state',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('uuid', sqlalchemy_utils.types.uuid.UUIDType(), nullable=False),
        sa.Column('created', sa.DateTime(timezone=True), nullable=False),
        sa.Column('modified', sa.DateTime(timezone=True), nullable=False),
        sa.Column('platform_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('message', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('last_heartbeat', sa.DateTime(timezone=True), nullable=True),
        sa.Column('node_ports', sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column('cluster_nodes', sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column('extra_data', sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.Column('app_uri', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('load_balancer_ips', sqlalchemy_utils.types.json.JSONType(), nullable=False),
        sa.ForeignKeyConstraint(['platform_id'], ['dxc_custom_app_platform.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        op.f('ix_dxc_custom_app_platform_state_platform_id'),
        'dxc_custom_app_platform_state',
        ['platform_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_dxc_custom_app_platform_state_status'),
        'dxc_custom_app_platform_state',
        ['status'],
        unique=False,
    )


def downgrade() -> None:
    """Drop dxc_custom_app_platform_state and dxc_custom_app_platform tables."""
    op.drop_index(
        op.f('ix_dxc_custom_app_platform_state_status'),
        table_name='dxc_custom_app_platform_state',
    )
    op.drop_index(
        op.f('ix_dxc_custom_app_platform_state_platform_id'),
        table_name='dxc_custom_app_platform_state',
    )
    op.drop_table('dxc_custom_app_platform_state')
    op.drop_index(
        op.f('ix_dxc_custom_app_platform_project_id'),
        table_name='dxc_custom_app_platform',
    )
    op.drop_table('dxc_custom_app_platform')
