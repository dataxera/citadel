# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from starlette.requests import Request

from citadel.fw.model import AsyncSession, get_engine
from citadel.platform_service.airflow.model import AirflowPlatform
from citadel.platform_service.airflow.service import AirflowPlatformService
from citadel.platform_service.custom_app.model import CustomAppPlatform
from citadel.platform_service.custom_app.service import CustomAppPlatformService
from citadel.platform_service.doris.model import DorisPlatform
from citadel.platform_service.doris.service import DorisPlatformService
from citadel.platform_service.kafka.model import KafkaPlatform
from citadel.platform_service.kafka.service import KafkaPlatformService
from citadel.platform_service.nifi.model import NifiPlatform
from citadel.platform_service.nifi.service import NifiPlatformService
from citadel.platform_service.pgsql.model import PgSqlPlatform, PgSqlPlatformState
from citadel.platform_service.pgsql.service import PgSqlPlatformService
from citadel.platform_service.superset.model import SupersetPlatform
from citadel.platform_service.superset.service import SupersetPlatformService
from citadel.platform_service.trino.model import TrinoPlatform
from citadel.platform_service.trino.service import TrinoPlatformService
from citadel.service.k8s_cluster.model import (
    K8sCluster,
    K8sClusterEnvironment,
    K8sClusterType,
)
from citadel.service.project.model import Project


def _dummy_request() -> Request:
    """Create a minimal Starlette Request for instantiating PlatformService in tests."""
    return Request({"type": "http", "method": "GET", "path": "/", "headers": []})


@pytest.mark.asyncio
async def test_dr_cluster_suppresses_ingress_and_loadbalancer(client):
    """Verify platform services on a disaster_recovery cluster do not render HTTPRoute or LoadBalancer."""
    engine = get_engine()
    async with AsyncSession(engine, expire_on_commit=False) as session:
        dr_cluster = K8sCluster(
            name="dr-enforcement-cluster",
            title="DR Enforcement Cluster",
            type=K8sClusterType.IN_CLUSTER,
            environment=K8sClusterEnvironment.DISASTER_RECOVERY,
        )
        prod_cluster = K8sCluster(
            name="prod-enforcement-cluster",
            title="Prod Enforcement Cluster",
            type=K8sClusterType.IN_CLUSTER,
            environment=K8sClusterEnvironment.PRODUCTION,
        )
        session.add_all([dr_cluster, prod_cluster])
        await session.commit()
        await session.refresh(dr_cluster)
        await session.refresh(prod_cluster)

        dr_project = Project(
            name="dr-proj",
            title="DR Project",
            k8s_cluster_id=dr_cluster.id,
            ingress_domain="dr.example.com",
        )
        prod_project = Project(
            name="prod-proj",
            title="Prod Project",
            k8s_cluster_id=prod_cluster.id,
            ingress_domain="prod.example.com",
        )
        session.add_all([dr_project, prod_project])
        await session.commit()
        await session.refresh(dr_project)
        await session.refresh(prod_project)

        req = _dummy_request()

        # 1. PgSQL with enable_loadbalancer=True
        pg_dr = PgSqlPlatform(
            name="pg-dr",
            title="PG DR",
            project_id=dr_project.id,
            enable_loadbalancer=True,
        )
        pg_prod = PgSqlPlatform(
            name="pg-prod",
            title="PG Prod",
            project_id=prod_project.id,
            enable_loadbalancer=True,
        )
        session.add_all([pg_dr, pg_prod])
        await session.commit()
        session.add(PgSqlPlatformState(platform_id=pg_dr.id, active=True))
        await session.commit()
        pg_svc = PgSqlPlatformService(req, session)
        pg_dr_manifest = await pg_svc.render_manifests(pg_dr)
        pg_prod_manifest = await pg_svc.render_manifests(pg_prod)
        assert "type: LoadBalancer" not in pg_dr_manifest
        assert "type: LoadBalancer" in pg_prod_manifest

        # 2. Trino with enable_loadbalancer=True + HTTPRoute
        trino_dr = TrinoPlatform(
            name="trino-dr",
            title="Trino DR",
            project_id=dr_project.id,
            enable_loadbalancer=True,
        )
        trino_prod = TrinoPlatform(
            name="trino-prod",
            title="Trino Prod",
            project_id=prod_project.id,
            enable_loadbalancer=True,
        )
        session.add_all([trino_dr, trino_prod])
        await session.commit()
        trino_svc = TrinoPlatformService(req, session)
        trino_dr_manifest = await trino_svc.render_manifests(trino_dr)
        trino_prod_manifest = await trino_svc.render_manifests(trino_prod)
        assert "type: LoadBalancer" not in trino_dr_manifest
        assert "kind: HTTPRoute" not in trino_dr_manifest
        assert "type: LoadBalancer" in trino_prod_manifest
        assert "kind: HTTPRoute" in trino_prod_manifest

        # 3. Doris (unconditional MySQL LB + HTTPRoute)
        doris_dr = DorisPlatform(
            name="doris-dr",
            title="Doris DR",
            project_id=dr_project.id,
        )
        doris_prod = DorisPlatform(
            name="doris-prod",
            title="Doris Prod",
            project_id=prod_project.id,
        )
        session.add_all([doris_dr, doris_prod])
        await session.commit()
        doris_svc = DorisPlatformService(req, session)
        doris_dr_manifest = await doris_svc.render_manifests(doris_dr)
        doris_prod_manifest = await doris_svc.render_manifests(doris_prod)
        assert "type: LoadBalancer" not in doris_dr_manifest
        assert "kind: HTTPRoute" not in doris_dr_manifest
        assert "type: LoadBalancer" in doris_prod_manifest
        assert "kind: HTTPRoute" in doris_prod_manifest

        # 4. Kafka with enable_loadbalancer=True
        kafka_dr = KafkaPlatform(
            name="kafka-dr",
            title="Kafka DR",
            project_id=dr_project.id,
            enable_loadbalancer=True,
        )
        session.add(kafka_dr)
        await session.commit()
        kafka_svc = KafkaPlatformService(req, session)
        kafka_dr_manifest = await kafka_svc.render_manifests(kafka_dr)
        assert "enableLoadBalancer: false" in kafka_dr_manifest
        assert "kafka-external-bootstrap" not in kafka_dr_manifest

        # 5. CustomApp with enable_load_balancer=True + HTTPRoute
        app_dr = CustomAppPlatform(
            name="app-dr",
            title="App DR",
            project_id=dr_project.id,
            container_url="nginx:latest",
            http_port=80,
            enable_load_balancer=True,
            load_balancer_ports=[{"name": "http", "port": 8080, "target_port": 80, "protocol": "TCP"}],
        )
        session.add(app_dr)
        await session.commit()
        app_svc = CustomAppPlatformService(req, session)
        app_dr_manifest = await app_svc.render_manifests(app_dr)
        assert "enabled: false" in app_dr_manifest
        assert "kind: HTTPRoute" not in app_dr_manifest

        # 6. Superset, NiFi, Airflow HTTPRoutes suppressed
        sup_dr = SupersetPlatform(name="sup-dr", title="Superset DR", project_id=dr_project.id, platform_pgsql_id=pg_dr.id)
        nifi_dr = NifiPlatform(name="nifi-dr", title="NiFi DR", project_id=dr_project.id)
        af_dr = AirflowPlatform(name="af-dr", title="Airflow DR", project_id=dr_project.id, platform_pgsql_id=pg_dr.id)
        session.add_all([sup_dr, nifi_dr, af_dr])
        await session.commit()

        assert "kind: HTTPRoute" not in await SupersetPlatformService(req, session).render_manifests(sup_dr)
        nifi_dr_manifest = await NifiPlatformService(req, session).render_manifests(nifi_dr)
        assert "kind: HTTPRoute" not in nifi_dr_manifest
        assert "nifi.web.proxy.host" not in nifi_dr_manifest
        assert "kind: HTTPRoute" not in await AirflowPlatformService(req, session).render_manifests(af_dr)
