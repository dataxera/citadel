# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.celery_app import app
from citadel.fw.model import get_engine, ts_now
from sqlmodel.ext.asyncio.session import AsyncSession
from citadel.platform_service.base import PlatformService
from citadel.platform_service.pgsql import PgSqlPlatformService
from citadel.platform_service.hive_metastore import HiveMetastorePlatformService
from citadel.platform_service.trino import TrinoPlatformService
from citadel.platform_service.superset import SupersetPlatformService
from citadel.platform_service.airflow import AirflowPlatformService
from citadel.platform_service.kafka import KafkaPlatformService
from citadel.platform_service.nifi import NifiPlatformService
from citadel.platform_service.doris import DorisPlatformService
from citadel.platform_service.doris_disaggregated import (
    DorisDisaggregatedPlatformService,
)
from citadel.platform_service.foundationdb import FoundationDBPlatformService
from citadel.platform_service.custom_app import CustomAppPlatformService
from citadel.config import logger, settings
from typing import Type
from .base import run_async
from .poll_coordinator import acquire_poll_lock, release_poll_lock


@app.task(acks_late=False, reject_on_worker_lost=False, max_retries=0, ignore_result=True)
def poll_all_platforms():
    """Discovers all platform services and triggers polling tasks."""
    logger.info("Starting polling of all platforms")

    # We need to discover all subclasses of PlatformService
    # and for each, find active platforms.

    services = [
        PgSqlPlatformService,
        HiveMetastorePlatformService,
        TrinoPlatformService,
        SupersetPlatformService,
        AirflowPlatformService,
        KafkaPlatformService,
        NifiPlatformService,
        DorisPlatformService,
        DorisDisaggregatedPlatformService,
        FoundationDBPlatformService,
        CustomAppPlatformService,
    ]

    for svc_cls in services:
        run_async(_trigger_service_polling(svc_cls))


async def _trigger_service_polling(svc_cls: Type[PlatformService]):
    engine = get_engine()
    async with AsyncSession(engine) as session:
        # Mock request since some service methods might expect it
        # In a worker, we don't have a real request.
        class MockRequest:
            headers = {}

        svc = svc_cls(MockRequest(), session)
        platforms = await svc.list_active_platforms()

        for platform in platforms:
            state = await svc.platform_state(platform)
            should_poll = True
            if state and state.last_heartbeat:
                elapsed = (ts_now() - state.last_heartbeat).total_seconds()
                if elapsed < svc._polling_frequency:
                    should_poll = False

            if should_poll:
                poll_platform_status.apply_async(
                    args=[svc_cls.__name__, platform.id],
                    expires=min(settings.status_polling_expiry, 60),
                    retry=False,
                )


@app.task(acks_late=False, reject_on_worker_lost=False, max_retries=0, ignore_result=True)
def poll_platform_status(service_class_name: str, platform_id: int):
    """Poll status for a specific platform instance."""
    logger.info(f"Polling status for {service_class_name} instance {platform_id}")
    run_async(_poll_platform_status(service_class_name, platform_id))


async def _poll_platform_status(service_class_name: str, platform_id: int):
    # Dynamically find the service class

    mapping = {
        "PgSqlPlatformService": PgSqlPlatformService,
        "HiveMetastorePlatformService": HiveMetastorePlatformService,
        "TrinoPlatformService": TrinoPlatformService,
        "SupersetPlatformService": SupersetPlatformService,
        "AirflowPlatformService": AirflowPlatformService,
        "KafkaPlatformService": KafkaPlatformService,
        "NifiPlatformService": NifiPlatformService,
        "DorisPlatformService": DorisPlatformService,
        "DorisDisaggregatedPlatformService": DorisDisaggregatedPlatformService,
        "FoundationDBPlatformService": FoundationDBPlatformService,
        "CustomAppPlatformService": CustomAppPlatformService,
    }

    svc_cls = mapping.get(service_class_name)
    if not svc_cls:
        logger.error(f"Service class {service_class_name} not found")
        return

    resource_key = f"platform:{service_class_name}:{platform_id}"
    if not await acquire_poll_lock(resource_key):
        logger.debug(f"Skipping poll for {resource_key}; already in flight")
        return

    engine = get_engine()
    try:
        async with AsyncSession(engine) as session:

            class MockRequest:
                headers = {}

            svc = svc_cls(MockRequest(), session)
            try:
                model = await svc.get(platform_id)
                await svc.poll_status(model)
                await session.commit()
                logger.info(
                    f"Successfully polled {service_class_name} instance {platform_id}"
                )
            except Exception as e:
                logger.error(
                    f"Error polling {service_class_name} instance {platform_id}: {e}"
                )
                try:
                    state = await svc.platform_state(platform_id)
                    if state:
                        state.status = "error"
                        state.message = f"Cluster is unreachable: {str(e)}"
                        state.last_heartbeat = ts_now()
                        await session.commit()
                except Exception as se:
                    logger.error(
                        f"Failed to record error state for {service_class_name} {platform_id}: {se}"
                    )
    finally:
        await release_poll_lock(resource_key)
