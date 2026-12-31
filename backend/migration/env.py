# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from logging.config import fileConfig

from sqlalchemy import engine_from_config
from sqlalchemy import pool
from alembic import context
from sqlmodel import SQLModel

# Import all models for autogenerate support
from citadel.service.project.model import Project
from citadel.service.stack.model import Stack
from citadel.service.k8s_cluster.model import K8sClusterStatus
from citadel.datasource_service import DatabaseSource
from citadel.service.s3_storage.model import S3Storage
from citadel.platform_service.pgsql.model import PgSqlPlatform, PgSqlPlatformState
from citadel.platform_service.hive_metastore.model import HiveMetastorePlatform, HiveMetastorePlatformState
from citadel.platform_service.trino.model import TrinoPlatform, TrinoPlatformState
from citadel.platform_service.superset.model import SupersetPlatform, SupersetPlatformState
from citadel.platform_service.airflow.model import AirflowPlatform, AirflowPlatformState
from citadel.platform_service.kafka.model import KafkaPlatform, KafkaPlatformState
from citadel.platform_service.nifi.model import NifiPlatform, NifiPlatformState
from citadel.platform_service.doris.model import DorisPlatform, DorisPlatformState
from citadel.platform_service.doris_disaggregated.model import (
    DorisDisaggregatedPlatform,
    DorisDisaggregatedPlatformState,
)
from citadel.platform_service.foundationdb.model import (
    FoundationDBPlatform,
    FoundationDBPlatformState,
)
from citadel.platform_service.custom_app.model import CustomAppPlatform, CustomAppPlatformState
from citadel.platform_service.version import PlatformVersion
from citadel.service.ldap_config.model import LdapConfig
from citadel.service.smtp_config.model import SmtpConfig
from citadel.fw.auth import User
from citadel.service.project_user.model import ProjectLocalUser
from citadel.service.name_tracker.model import NameTracker
from citadel.service.ssh_key.model import SSHKey
from citadel.service.git_repo.model import GitRepo
from citadel.service.container_registry.model import ContainerRegistry
from citadel.service.system_update.model import (
    SystemUpdateChangelog,
    SystemUpdateConfig,
    SystemUpdateRecord,
)
from citadel.service.db_metadata.model import DbObjectMetadata, DbMetadataSyncState

# from citadel.auth.model import User # If exists


from citadel.config import settings

config = context.config
if (
    not config.get_main_option("sqlalchemy.url")
    or config.get_main_option("sqlalchemy.url") == "driver://user:pass@localhost/dbname"
):
    config.set_main_option("sqlalchemy.url", settings.db_uri)


# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
target_metadata = SQLModel.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
