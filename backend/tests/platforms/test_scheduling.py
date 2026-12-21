# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, MagicMock, patch
import pytest
import yaml
from fastapi import Request
from fastapi.testclient import TestClient
from pydantic import ValidationError

from citadel.fw.model import AsyncSession
from citadel.platform_service.base import PlatformDeploymentMethod
from citadel.platform_service.pgsql import PgSqlPlatform, PgSqlPlatformService
from citadel.platform_service.hive_metastore import (
    HiveMetastorePlatform,
    HiveMetastorePlatformService,
)
from citadel.platform_service.trino import TrinoPlatform, TrinoPlatformService
from citadel.platform_service.superset import (
    SupersetPlatform,
    SupersetPlatformService,
)
from citadel.platform_service.airflow import AirflowPlatform, AirflowPlatformService
from citadel.platform_service.kafka import KafkaPlatform, KafkaPlatformService
from citadel.platform_service.nifi import NifiPlatform, NifiPlatformService
from citadel.platform_service.doris import DorisPlatform, DorisPlatformService
from citadel.platform_service.doris_disaggregated import (
    DorisDisaggregatedPlatform,
    DorisDisaggregatedPlatformService,
)
from citadel.platform_service.foundationdb import (
    FoundationDBPlatform,
    FoundationDBPlatformService,
)
from citadel.platform_service.custom_app import CustomAppPlatform, CustomAppPlatformService
from citadel.service.k8s_cluster.model import DEFAULT_NODE_ROLES


def _mock_request_session():
    request = MagicMock(spec=Request)
    session = MagicMock(spec=AsyncSession)
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_exec_result.first.return_value = None
    mock_exec_result.one_or_none.return_value = None
    session.exec = AsyncMock(return_value=mock_exec_result)
    session.flush = AsyncMock()
    return request, session


def test_platform_scheduling_defaults():
    """Verify PlatformBase models default cluster_role=None and deployment_method=default."""
    model = KafkaPlatform(name="test-kafka", title="Test Kafka", project_id=1)
    assert model.cluster_role is None
    assert model.deployment_method == PlatformDeploymentMethod.DEFAULT


def test_cluster_role_validation():
    """Verify cluster_role coerces empty strings to None and rejects invalid/protected roles."""
    m_empty = KafkaPlatform.model_validate(
        {"name": "k1", "title": "K1", "project_id": 1, "cluster_role": "  "}
    )
    assert m_empty.cluster_role is None

    m_valid = KafkaPlatform.model_validate(
        {"name": "k2", "title": "K2", "project_id": 1, "cluster_role": "queue"}
    )
    assert m_valid.cluster_role == "queue"

    for bad_role in ["control-plane", "master", "etcd", "bad role!"]:
        with pytest.raises(ValidationError):
            KafkaPlatform.model_validate(
                {"name": "k3", "title": "K3", "project_id": 1, "cluster_role": bad_role}
            )


def test_all_platform_services_expose_scheduling_widgets():
    """Verify all platform services expose component-scoped placement widgets and no global placement on multi-component services."""
    single_component_services = [
        PgSqlPlatformService,
        HiveMetastorePlatformService,
        KafkaPlatformService,
        NifiPlatformService,
        CustomAppPlatformService,
    ]
    for svc_cls in single_component_services:
        widgets = svc_cls.widgets()
        assert "cluster_role" in widgets, f"{svc_cls.__name__} missing cluster_role widget"
        assert "deployment_method" in widgets, f"{svc_cls.__name__} missing deployment_method widget"
        assert widgets["cluster_role"]["type"] == "select"
        assert widgets["cluster_role"]["endpoint"].endswith("/_cluster-roles")
        assert widgets["deployment_method"]["type"] == "select"
        values = [opt["value"] for opt in widgets["deployment_method"]["options"]]
        assert set(values) == {m.value for m in PlatformDeploymentMethod}

    multi_component_services = {
        TrinoPlatformService: ["coordinator", "worker"],
        SupersetPlatformService: ["web", "worker", "scheduler"],
        AirflowPlatformService: ["web", "worker", "scheduler"],
        DorisPlatformService: ["fe", "be"],
        DorisDisaggregatedPlatformService: ["fe", "be", "ms"],
        FoundationDBPlatformService: ["controller", "log", "storage", "stateless"],
    }
    for svc_cls, components in multi_component_services.items():
        widgets = svc_cls.widgets()
        assert "cluster_role" not in widgets, f"{svc_cls.__name__} should not expose global cluster_role widget"
        assert "deployment_method" not in widgets, f"{svc_cls.__name__} should not expose global deployment_method widget"
        fs_ids = {fs["id"] for fs in svc_cls.fieldsets()}
        assert "placement" not in fs_ids, f"{svc_cls.__name__} should not have a global placement fieldset"
        for comp in components:
            role_key = f"{comp}_cluster_role"
            method_key = f"{comp}_deployment_method"
            assert role_key in widgets, f"{svc_cls.__name__} missing {role_key} widget"
            assert method_key in widgets, f"{svc_cls.__name__} missing {method_key} widget"
            assert widgets[role_key]["type"] == "select"
            assert widgets[role_key]["endpoint"].endswith("/_cluster-roles")
            assert widgets[method_key]["type"] == "select"
            values = [opt["value"] for opt in widgets[method_key]["options"]]
            assert set(values) == {m.value for m in PlatformDeploymentMethod}


def test_placement_fields_before_resource_tunables():
    """Verify placement policy fields are ordered before resource allocation tunables in every component fieldset."""
    expected_tabs = [
        (PgSqlPlatformService, "resources", "cluster_role", "deployment_method", ["instances", "cpu_request"]),
        (HiveMetastorePlatformService, "resources", "cluster_role", "deployment_method", ["replica_count", "cpu_request"]),
        (KafkaPlatformService, "resources", "cluster_role", "deployment_method", ["replica_count", "cpu_request"]),
        (NifiPlatformService, "resources", "cluster_role", "deployment_method", ["replica_count", "cpu_request"]),
        (CustomAppPlatformService, "resources", "cluster_role", "deployment_method", ["replicas", "cpu_request"]),
        (TrinoPlatformService, "coordinator_resources", "coordinator_cluster_role", "coordinator_deployment_method", ["coordinator_cpu_request"]),
        (TrinoPlatformService, "worker_resources", "worker_cluster_role", "worker_deployment_method", ["replica_count", "cpu_request"]),
        (SupersetPlatformService, "web_resources", "web_cluster_role", "web_deployment_method", ["web_cpu_request"]),
        (SupersetPlatformService, "worker_resources", "worker_cluster_role", "worker_deployment_method", ["worker_cpu_request"]),
        (SupersetPlatformService, "scheduler_resources", "scheduler_cluster_role", "scheduler_deployment_method", ["scheduler_cpu_request"]),
        (AirflowPlatformService, "web_resources", "web_cluster_role", "web_deployment_method", ["web_replicas", "web_cpu_request"]),
        (AirflowPlatformService, "worker_resources", "worker_cluster_role", "worker_deployment_method", ["worker_storage_size", "worker_replicas", "worker_cpu_request"]),
        (AirflowPlatformService, "scheduler_resources", "scheduler_cluster_role", "scheduler_deployment_method", ["scheduler_cpu_request"]),
        (DorisPlatformService, "fe_resources", "fe_cluster_role", "fe_deployment_method", ["fe_replicas", "fe_cpu_request"]),
        (DorisPlatformService, "be_resources", "be_cluster_role", "be_deployment_method", ["be_replicas", "be_cpu_request"]),
        (DorisDisaggregatedPlatformService, "fe_resources", "fe_cluster_role", "fe_deployment_method", ["fe_replicas", "fe_cpu_request"]),
        (DorisDisaggregatedPlatformService, "be_resources", "be_cluster_role", "be_deployment_method", ["be_replicas", "be_cpu_request"]),
        (DorisDisaggregatedPlatformService, "ms_resources", "ms_cluster_role", "ms_deployment_method", ["ms_replicas", "ms_cpu_request"]),
        (FoundationDBPlatformService, "controller_resources", "controller_cluster_role", "controller_deployment_method", ["cluster_controller_count", "controller_cpu_request"]),
        (FoundationDBPlatformService, "log_resources", "log_cluster_role", "log_deployment_method", ["log_count", "log_cpu_request"]),
        (FoundationDBPlatformService, "storage_resources", "storage_cluster_role", "storage_deployment_method", ["storage_count", "storage_cpu_request"]),
        (FoundationDBPlatformService, "stateless_resources", "stateless_cluster_role", "stateless_deployment_method", ["stateless_count", "stateless_cpu_request"]),
    ]
    for svc_cls, fs_id, role_field, method_field, tunable_fields in expected_tabs:
        fs = next(f for f in svc_cls.fieldsets() if f["id"] == fs_id)
        fields = fs["fields"]
        assert fields.index(role_field) < fields.index(method_field)
        widgets = svc_cls.widgets()
        assert widgets[role_field]["order"] < widgets[method_field]["order"]
        for tunable in tunable_fields:
            if tunable in fields:
                assert fields.index(method_field) < fields.index(tunable), (
                    f"{svc_cls.__name__}.{fs_id}: {method_field} should be before {tunable}"
                )
            assert widgets[method_field]["order"] < widgets[tunable]["order"], (
                f"{svc_cls.__name__}.{fs_id}: {method_field} widget order ({widgets[method_field]['order']}) "
                f"should be < {tunable} ({widgets[tunable]['order']})"
            )


def test_cluster_roles_endpoint(client: TestClient, test_project):
    """Verify /_cluster-roles returns defaults without cluster and custom roles when cluster is attached."""
    headers = {"x-project-id": str(test_project["id"])}
    resp = client.get("/api/v1/platform/pgsql/_cluster-roles", headers=headers)
    resp.raise_for_status()
    values = [item["value"] for item in resp.json()]
    for r in DEFAULT_NODE_ROLES:
        assert r in values

    cluster_resp = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "sched-cluster",
            "title": "Sched Cluster",
            "type": "remote",
            "kubeconfig": "dummy-kubeconfig",
        },
    )
    cluster_resp.raise_for_status()
    cluster_id = cluster_resp.json()["data"]["id"]

    topo_resp = client.put(
        f"/api/v1/k8s_clusters/{cluster_id}/_topology",
        json={"roles": ["database", "gpu-worker"]},
    )
    topo_resp.raise_for_status()

    proj_resp = client.put(
        f"/api/v1/projects/{test_project['id']}",
        json={
            "name": test_project["name"],
            "title": test_project["title"],
            "description": test_project["description"],
            "k8s_cluster_id": cluster_id,
        },
    )
    proj_resp.raise_for_status()

    resp2 = client.get("/api/v1/platform/pgsql/_cluster-roles", headers=headers)
    resp2.raise_for_status()
    values2 = [item["value"] for item in resp2.json()]
    assert values2 == ["database", "gpu-worker"]


@pytest.mark.parametrize(
    "method,expected_key,expected_kind,expected_topo",
    [
        (PlatformDeploymentMethod.DEFAULT, None, None, None),
        (
            PlatformDeploymentMethod.PREFER_SAME_NODE,
            "podAffinity",
            "preferredDuringSchedulingIgnoredDuringExecution",
            "kubernetes.io/hostname",
        ),
        (
            PlatformDeploymentMethod.PREFER_DIFFERENT_NODES,
            "podAntiAffinity",
            "preferredDuringSchedulingIgnoredDuringExecution",
            "kubernetes.io/hostname",
        ),
        (
            PlatformDeploymentMethod.REQUIRE_DIFFERENT_NODES,
            "podAntiAffinity",
            "requiredDuringSchedulingIgnoredDuringExecution",
            "kubernetes.io/hostname",
        ),
        (
            PlatformDeploymentMethod.PREFER_DIFFERENT_ZONES,
            "podAntiAffinity",
            "preferredDuringSchedulingIgnoredDuringExecution",
            "topology.kubernetes.io/zone",
        ),
        (
            PlatformDeploymentMethod.PREFER_DIFFERENT_RACKS,
            "podAntiAffinity",
            "preferredDuringSchedulingIgnoredDuringExecution",
            "topology.kubernetes.io/rack",
        ),
    ],
)
def test_build_scheduling_config_methods(
    method, expected_key, expected_kind, expected_topo
):
    """Verify build_scheduling_config generates correct Kubernetes affinity structures."""
    request, session = _mock_request_session()
    svc = KafkaPlatformService(request, session)
    model = KafkaPlatform(
        name="kafka-sched",
        title="Kafka Sched",
        project_id=1,
        cluster_role="queue",
        deployment_method=method,
    )
    cfg = svc.build_scheduling_config(model, pod_labels={"strimzi.io/cluster": "kafka-sched"})
    affinity = cfg["affinity"]
    assert "nodeAffinity" in affinity
    expr = affinity["nodeAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"][
        "nodeSelectorTerms"
    ][0]["matchExpressions"][0]
    assert expr == {"key": "node-role.kubernetes.io/queue", "operator": "Exists"}

    if expected_key is None:
        assert "podAffinity" not in affinity
        assert "podAntiAffinity" not in affinity
    else:
        assert expected_key in affinity
        rules = affinity[expected_key][expected_kind]
        term = rules[0]["podAffinityTerm"] if "podAffinityTerm" in rules[0] else rules[0]
        assert term["topologyKey"] == expected_topo
        assert term["labelSelector"]["matchLabels"] == {"strimzi.io/cluster": "kafka-sched"}


@pytest.mark.asyncio
async def test_render_manifests_includes_scheduling_for_all_services():
    """Verify all 8 platform services render valid YAML with cluster_role and deployment_method."""
    request, session = _mock_request_session()

    mock_pgsql_svc = AsyncMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "test-pgsql"
    mock_pgsql_svc.get.return_value = mock_pgsql_model
    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "app_user"
    mock_pgsql_state.db_name = "app_db"
    mock_pgsql_state.db_pass = "secret"
    mock_pgsql_svc.platform_state.return_value = mock_pgsql_state

    mock_s3_svc = AsyncMock()
    mock_s3_model = MagicMock()
    mock_s3_model.endpoint_url = "http://minio:9000"
    mock_s3_model.access_key = "ak"
    mock_s3_model.secret_key = "sk"
    mock_s3_svc.get.return_value = mock_s3_model

    # 1. PgSql
    pgsql_svc = PgSqlPlatformService(request, session)
    pgsql_model = PgSqlPlatform(
        name="pg-sched",
        title="PG Sched",
        project_id=1,
        cluster_role="database",
        deployment_method=PlatformDeploymentMethod.REQUIRE_DIFFERENT_NODES,
    )
    pg_docs = list(yaml.safe_load_all(await pgsql_svc.render_manifests(pgsql_model)))
    pg_app = next(d for d in pg_docs if d and d.get("kind") == "Application")
    pg_vals = yaml.safe_load(pg_app["spec"]["source"]["helm"]["values"])
    assert "nodeAffinity" in pg_vals["cluster"]["affinity"]
    assert "additionalPodAntiAffinity" in pg_vals["cluster"]["affinity"]

    # 2. Hive Metastore
    hms_svc = HiveMetastorePlatformService(request, session)
    hms_model = HiveMetastorePlatform(
        name="hms-sched",
        title="HMS Sched",
        project_id=1,
        database_id=1,
        s3_storage_id=1,
        cluster_role="warehouse",
        deployment_method=PlatformDeploymentMethod.PREFER_DIFFERENT_NODES,
    )
    with (
        patch(
            "citadel.platform_service.hive_metastore.service.PgSqlPlatformService.get_service",
            AsyncMock(return_value=mock_pgsql_svc),
        ),
        patch(
            "citadel.platform_service.hive_metastore.service.S3StorageService.get_service",
            AsyncMock(return_value=mock_s3_svc),
        ),
    ):
        hms_docs = list(yaml.safe_load_all(await hms_svc.render_manifests(hms_model)))
    hms_app = next(d for d in hms_docs if d and d.get("kind") == "Application")
    hms_vals = yaml.safe_load(hms_app["spec"]["source"]["helm"]["values"])
    assert "nodeAffinity" in hms_vals["affinity"]
    assert "podAntiAffinity" in hms_vals["affinity"]

    # 3. Trino (per-component)
    trino_svc = TrinoPlatformService(request, session)
    trino_model = TrinoPlatform(
        name="trino-sched",
        title="Trino Sched",
        project_id=1,
        coordinator_cluster_role="compute",
        coordinator_deployment_method=PlatformDeploymentMethod.PREFER_SAME_NODE,
        worker_cluster_role="compute-worker",
        worker_deployment_method=PlatformDeploymentMethod.REQUIRE_DIFFERENT_NODES,
    )
    mock_project = MagicMock()
    mock_project.name = "mock-project"
    mock_project.title = "Mock Project"
    mock_project.ingress_domain = "example.com"
    mock_project.ldap_config_id = None
    with patch.object(trino_svc, "project", AsyncMock(return_value=mock_project)):
        trino_docs = list(yaml.safe_load_all(await trino_svc.render_manifests(trino_model)))
    trino_app = next(d for d in trino_docs if d and d.get("kind") == "Application")
    trino_vals = yaml.safe_load(trino_app["spec"]["source"]["helm"]["values"])
    assert "nodeAffinity" in trino_vals["coordinator"]["affinity"]
    assert "podAffinity" in trino_vals["coordinator"]["affinity"]
    assert "nodeAffinity" in trino_vals["worker"]["affinity"]
    assert "podAntiAffinity" in trino_vals["worker"]["affinity"]

    # 4. Superset (per-component)
    superset_svc = SupersetPlatformService(request, session)
    superset_model = SupersetPlatform(
        name="superset-sched",
        title="Superset Sched",
        project_id=1,
        platform_pgsql_id=1,
        web_cluster_role="application",
        web_deployment_method=PlatformDeploymentMethod.PREFER_DIFFERENT_ZONES,
        worker_cluster_role="compute",
        worker_deployment_method=PlatformDeploymentMethod.PREFER_DIFFERENT_NODES,
        scheduler_cluster_role="system",
        scheduler_deployment_method=PlatformDeploymentMethod.DEFAULT,
    )
    with (
        patch.object(superset_svc, "project", AsyncMock(return_value=mock_project)),
        patch(
            "citadel.platform_service.superset.service.PgSqlPlatformService.get_service",
            AsyncMock(return_value=mock_pgsql_svc),
        ),
    ):
        sup_docs = list(
            yaml.safe_load_all(await superset_svc.render_manifests(superset_model))
        )
    sup_app = next(d for d in sup_docs if d and d.get("kind") == "Application")
    sup_vals = yaml.safe_load(sup_app["spec"]["source"]["helm"]["values"])
    assert "nodeAffinity" in sup_vals["supersetNode"]["affinity"]
    assert "podAntiAffinity" in sup_vals["supersetNode"]["affinity"]
    assert "nodeAffinity" in sup_vals["supersetWorker"]["affinity"]
    assert "podAntiAffinity" in sup_vals["supersetWorker"]["affinity"]
    assert "nodeAffinity" in sup_vals["supersetCeleryBeat"]["affinity"]

    # 5. Airflow (per-component)
    airflow_svc = AirflowPlatformService(request, session)
    airflow_model = AirflowPlatform(
        name="airflow-sched",
        title="Airflow Sched",
        project_id=1,
        platform_pgsql_id=1,
        web_cluster_role="application",
        web_deployment_method=PlatformDeploymentMethod.PREFER_DIFFERENT_NODES,
        worker_cluster_role="compute",
        worker_deployment_method=PlatformDeploymentMethod.PREFER_DIFFERENT_RACKS,
        scheduler_cluster_role="system",
        scheduler_deployment_method=PlatformDeploymentMethod.PREFER_SAME_NODE,
    )
    with (
        patch.object(airflow_svc, "project", AsyncMock(return_value=mock_project)),
        patch(
            "citadel.platform_service.airflow.service.PgSqlPlatformService.get_service",
            AsyncMock(return_value=mock_pgsql_svc),
        ),
    ):
        af_docs = list(
            yaml.safe_load_all(await airflow_svc.render_manifests(airflow_model))
        )
    af_app = next(d for d in af_docs if d and d.get("kind") == "Application")
    af_vals = yaml.safe_load(af_app["spec"]["source"]["helm"]["values"])
    assert "nodeAffinity" in af_vals["apiServer"]["affinity"]
    assert "podAntiAffinity" in af_vals["apiServer"]["affinity"]
    assert "nodeAffinity" in af_vals["workers"]["affinity"]
    assert "podAntiAffinity" in af_vals["workers"]["affinity"]
    assert "nodeAffinity" in af_vals["scheduler"]["affinity"]
    assert "podAffinity" in af_vals["scheduler"]["affinity"]

    # 6. Kafka
    kafka_svc = KafkaPlatformService(request, session)
    kafka_model = KafkaPlatform(
        name="kafka-sched",
        title="Kafka Sched",
        project_id=1,
        cluster_role="queue",
        deployment_method=PlatformDeploymentMethod.REQUIRE_DIFFERENT_NODES,
    )
    kafka_docs = list(yaml.safe_load_all(await kafka_svc.render_manifests(kafka_model)))
    kafka_app = next(d for d in kafka_docs if d and d.get("kind") == "Application")
    kafka_vals = yaml.safe_load(kafka_app["spec"]["source"]["helm"]["values"])
    assert "nodeAffinity" in kafka_vals["controller"]["affinity"]
    assert "podAntiAffinity" in kafka_vals["controller"]["affinity"]

    # 7. NiFi
    nifi_svc = NifiPlatformService(request, session)
    nifi_model = NifiPlatform(
        name="nifi-sched",
        title="NiFi Sched",
        project_id=1,
        cluster_role="ingest",
        deployment_method=PlatformDeploymentMethod.PREFER_DIFFERENT_NODES,
    )
    nifi_docs = list(yaml.safe_load_all(await nifi_svc.render_manifests(nifi_model)))
    nifi_app = next(d for d in nifi_docs if d and d.get("kind") == "Application")
    nifi_vals = yaml.safe_load(nifi_app["spec"]["source"]["helm"]["values"])
    ng = nifi_vals["cluster"]["nodeConfigGroups"]["default-group"]
    assert "nodeAffinity" in ng
    assert "podAntiAffinity" in ng

    # 8. Doris (per-component)
    doris_svc = DorisPlatformService(request, session)
    doris_model = DorisPlatform(
        name="doris-sched",
        title="Doris Sched",
        project_id=1,
        fe_cluster_role="warehouse",
        fe_deployment_method=PlatformDeploymentMethod.PREFER_DIFFERENT_NODES,
        be_cluster_role="warehouse",
        be_deployment_method=PlatformDeploymentMethod.PREFER_DIFFERENT_NODES,
    )
    doris_docs = list(yaml.safe_load_all(await doris_svc.render_manifests(doris_model)))
    doris_app = next(d for d in doris_docs if d and d.get("kind") == "Application")
    doris_vals = yaml.safe_load(doris_app["spec"]["source"]["helm"]["values"])
    assert "nodeAffinity" in doris_vals["feSpec"]["affinity"]
    assert "podAntiAffinity" in doris_vals["beSpec"]["affinity"]
