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

        # 1. PgSQL never renders LoadBalancer on DR or prod clusters
        pg_dr = PgSqlPlatform(
            name="pg-dr",
            title="PG DR",
            project_id=dr_project.id,
        )
        pg_prod = PgSqlPlatform(
            name="pg-prod",
            title="PG Prod",
            project_id=prod_project.id,
        )
        session.add_all([pg_dr, pg_prod])
        await session.commit()
        session.add(PgSqlPlatformState(platform_id=pg_dr.id, active=True))
        await session.commit()
        pg_svc = PgSqlPlatformService(req, session)
        pg_dr_manifest = await pg_svc.render_manifests(pg_dr)
        pg_prod_manifest = await pg_svc.render_manifests(pg_prod)
        assert "type: LoadBalancer" not in pg_dr_manifest
        assert "type: LoadBalancer" not in pg_prod_manifest

        # 2. Trino never renders LoadBalancer; HTTPRoute suppressed on DR
        trino_dr = TrinoPlatform(
            name="trino-dr",
            title="Trino DR",
            project_id=dr_project.id,
        )
        trino_prod = TrinoPlatform(
            name="trino-prod",
            title="Trino Prod",
            project_id=prod_project.id,
        )
        session.add_all([trino_dr, trino_prod])
        await session.commit()
        trino_svc = TrinoPlatformService(req, session)
        trino_dr_manifest = await trino_svc.render_manifests(trino_dr)
        trino_prod_manifest = await trino_svc.render_manifests(trino_prod)
        assert "type: LoadBalancer" not in trino_dr_manifest
        assert "kind: HTTPRoute" not in trino_dr_manifest
        assert "type: LoadBalancer" not in trino_prod_manifest
        assert "kind: HTTPRoute" in trino_prod_manifest

        # 3. Doris never renders MySQL LB; HTTPRoute suppressed on DR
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
        assert "type: LoadBalancer" not in doris_prod_manifest
        assert "kind: HTTPRoute" in doris_prod_manifest

        # 4. Kafka always disables external LoadBalancer
        kafka_dr = KafkaPlatform(
            name="kafka-dr",
            title="Kafka DR",
            project_id=dr_project.id,
        )
        session.add(kafka_dr)
        await session.commit()
        kafka_svc = KafkaPlatformService(req, session)
        kafka_dr_manifest = await kafka_svc.render_manifests(kafka_dr)
        assert "enableLoadBalancer: false" in kafka_dr_manifest
        assert "kafka-external-bootstrap" not in kafka_dr_manifest

        # 5. CustomApp always disables LoadBalancer; HTTPRoute suppressed on DR
        app_dr = CustomAppPlatform(
            name="app-dr",
            title="App DR",
            project_id=dr_project.id,
            container_url="nginx:latest",
            http_port=80,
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


@pytest.mark.asyncio
async def test_check_argo_drift_detects_stale_and_missing_httproute():
    """_check_argo_drift flags stale or missing HTTPRoute hostnames and clears when matched."""
    from unittest.mock import AsyncMock, MagicMock, patch
    from kubernetes.client.rest import ApiException

    req = _dummy_request()
    session = MagicMock()
    session.flush = AsyncMock()
    svc = DorisPlatformService(req, session)
    model = DorisPlatform(name="doris-drift", title="Doris Drift", project_id=1)
    state = MagicMock()
    state.status = "online"
    state.message = "Healthy"
    state.extra_data = {}

    route_yaml = """
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: doris-drift-route
  namespace: myproj
spec:
  hostnames:
    - doris-drift.10-210-14-224.sslip.io
"""
    svc.render_manifests = AsyncMock(return_value=route_yaml)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._build_k8s_client = MagicMock(return_value=MagicMock())

    # 1. Stale hostname -> outdated with drift_details diff
    mock_custom = MagicMock()
    mock_custom.get_namespaced_custom_object.return_value = {
        "spec": {"hostnames": ["doris-drift.old.example.com"]}
    }
    with patch("citadel.platform_service.base.client.CustomObjectsApi", return_value=mock_custom):
        await svc._check_argo_drift(model, state)

    assert state.status == "outdated"
    assert state.extra_data["drift_details"] == [{
        "app_name": "doris-drift-route",
        "changes": [{
            "field": "HTTPRoute.spec.hostnames",
            "live": "doris-drift.old.example.com",
            "expected": "doris-drift.10-210-14-224.sslip.io",
        }],
    }]

    # 2. Missing HTTPRoute (404) -> outdated
    state.status = "online"
    state.message = "Healthy"
    state.extra_data = {}
    mock_custom.get_namespaced_custom_object.side_effect = ApiException(status=404)
    with patch("citadel.platform_service.base.client.CustomObjectsApi", return_value=mock_custom):
        await svc._check_argo_drift(model, state)

    assert state.status == "outdated"
    assert state.extra_data["drift_details"][0]["changes"][0]["live"] == "<missing>"

    # 3. Matching hostname -> clears drift_details
    state.status = "online"
    state.message = "Healthy"
    mock_custom.get_namespaced_custom_object.side_effect = None
    mock_custom.get_namespaced_custom_object.return_value = {
        "spec": {"hostnames": ["doris-drift.10-210-14-224.sslip.io"]}
    }
    with patch("citadel.platform_service.base.client.CustomObjectsApi", return_value=mock_custom):
        await svc._check_argo_drift(model, state)

    assert state.status == "online"
    assert "drift_details" not in state.extra_data

    # 4. Stale BackendTLSPolicy hostname -> outdated with drift_details diff
    tls_policy_yaml = """
apiVersion: gateway.networking.k8s.io/v1
kind: BackendTLSPolicy
metadata:
  name: doris-drift-tls-policy
  namespace: myproj
spec:
  validation:
    hostname: doris-drift.10-210-14-224.sslip.io
"""
    svc.render_manifests = AsyncMock(return_value=tls_policy_yaml)
    mock_custom.get_namespaced_custom_object.return_value = {
        "spec": {"validation": {"hostname": "doris-drift.old.example.com"}}
    }
    with patch("citadel.platform_service.base.client.CustomObjectsApi", return_value=mock_custom):
        await svc._check_argo_drift(model, state)

    assert state.status == "outdated"
    assert state.extra_data["drift_details"] == [{
        "app_name": "doris-drift-tls-policy",
        "changes": [{
            "field": "BackendTLSPolicy.spec.validation.hostname",
            "live": "doris-drift.old.example.com",
            "expected": "doris-drift.10-210-14-224.sslip.io",
        }],
    }]

    # 5. Missing BackendTLSPolicy (404) -> outdated
    state.status = "online"
    state.message = "Healthy"
    state.extra_data = {}
    mock_custom.get_namespaced_custom_object.side_effect = ApiException(status=404)
    with patch("citadel.platform_service.base.client.CustomObjectsApi", return_value=mock_custom):
        await svc._check_argo_drift(model, state)

    assert state.status == "outdated"
    assert state.extra_data["drift_details"][0]["changes"][0]["live"] == "<missing>"
