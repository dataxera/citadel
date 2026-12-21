# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timezone
import json
from pathlib import Path
import uuid
import pytest
import sqlalchemy as sa
import yaml
from alembic import command
from alembic.config import Config
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import Request
from pydantic import ValidationError

from citadel.config import settings
from citadel.crypto import encrypt_password
from citadel.fw.exc import FieldValidationError
from citadel.fw.model import AsyncSession
from citadel.platform_service.doris_disaggregated import (
    DorisDisaggregatedPlatform,
    DorisDisaggregatedPlatformService,
    DorisDisaggregatedPlatformState,
    router as doris_disaggregated_router,
)
from citadel.platform_service.doris_disaggregated.poller import (
    DorisDisaggregatedPoller,
)
from citadel.platform_service.foundationdb.model import FoundationDBPlatform

settings.fernet_key = "EFw4cCjDgHhGuZAGlwXmQhXg134ZdHjb9SeqcszWeSU="


@pytest.fixture
def mock_service_dependencies():
    """Provides mock request and session objects for disaggregated Doris service tests."""
    request = MagicMock(spec=Request)
    session = MagicMock(spec=AsyncSession)
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_exec_result.first.return_value = None
    session.exec = AsyncMock(return_value=mock_exec_result)
    session.flush = AsyncMock()
    session.add = MagicMock()
    return request, session


def _make_mock_pod(name: str, phase: str = "Running", ready: bool = True) -> MagicMock:
    """Create a mock Kubernetes pod object for disaggregated Doris poller tests."""
    pod = MagicMock()
    pod.metadata.name = name
    pod.status.phase = phase
    container_status = MagicMock()
    container_status.ready = ready
    pod.status.container_statuses = [container_status]
    return pod


def test_doris_disaggregated_validation():
    """Test validation rules for Doris (Disaggregated) model fields."""
    model = DorisDisaggregatedPlatform.model_validate(
        {
            "name": "doris-decoupled",
            "title": "Doris Disaggregated",
            "project_id": 1,
            "platform_fdb_id": 1,
            "s3_storage_id": 1,
            "s3_location": "s3://doris-warehouse/doris-data",
            "storage_vault_name": "main_s3_vault",
            "compute_group_name": "cg_analytics",
            "ms_replicas": 2,
        }
    )
    assert model.platform_fdb_id == 1
    assert model.s3_location == "s3://doris-warehouse/doris-data"
    assert model.compute_group_name == "cg_analytics"
    assert model.ms_cpu_request == 0.5
    assert model.ms_cpu_limit == 1.0
    assert model.ms_mem_request == 1.0
    assert model.ms_mem_limit == 2.0
    assert not hasattr(model, "deployment_mode")
    assert not hasattr(model, "enable_fe_backup")
    assert not hasattr(model, "restore_recovery_mode")

    with pytest.raises(ValidationError):
        DorisDisaggregatedPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "s3_storage_id": 1,
                "s3_location": "s3://doris-warehouse/doris-data",
            }
        )

    with pytest.raises(ValidationError):
        DorisDisaggregatedPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "platform_fdb_id": 1,
                "s3_location": "s3://doris-warehouse/doris-data",
            }
        )

    with pytest.raises(ValidationError) as excinfo:
        DorisDisaggregatedPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "platform_fdb_id": 1,
                "s3_storage_id": 1,
                "s3_location": "   ",
            }
        )
    assert "s3_location is required" in str(excinfo.value)

    with pytest.raises(ValidationError) as excinfo:
        DorisDisaggregatedPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "platform_fdb_id": 1,
                "s3_storage_id": 1,
                "s3_location": "doris-warehouse/prefix",
            }
        )
    assert "s3_location must be a valid S3 URI" in str(excinfo.value)

    with pytest.raises(ValidationError) as excinfo:
        DorisDisaggregatedPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "platform_fdb_id": 1,
                "s3_storage_id": 1,
                "s3_location": "s3://doris-warehouse/doris-data",
                "ms_cpu_request": 4.0,
                "ms_cpu_limit": 2.0,
            }
        )
    assert "MetaService CPU request cannot be greater than limit" in str(excinfo.value)

    with pytest.raises(ValidationError) as excinfo:
        DorisDisaggregatedPlatform.model_validate(
            {
                "name": "doris-decoupled",
                "title": "Doris Decoupled",
                "project_id": 1,
                "platform_fdb_id": 1,
                "s3_storage_id": 1,
                "s3_location": "s3://doris-warehouse/doris-data",
                "compute_group_name": "123-invalid",
            }
        )
    assert "compute_group_name" in str(excinfo.value)


def test_doris_disaggregated_routes_only_expose_switch_fdb():
    """Verify disaggregated Doris router exposes _switch-fdb and no legacy backup/DR routes."""
    route_paths = {route.path for route in doris_disaggregated_router.routes}
    assert "/platform/doris-disaggregated/{id}/_switch-fdb" in route_paths
    assert "/platform/doris-disaggregated/{id}/_backups" not in route_paths
    assert "/platform/doris-disaggregated/{id}/_restore" not in route_paths
    assert "/platform/doris-disaggregated/{id}/_dr-resume" not in route_paths


@pytest.mark.asyncio
async def test_doris_disaggregated_template_vars_and_manifests(mock_service_dependencies):
    """Test template_vars and manifest rendering for Doris (Disaggregated)."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    model = DorisDisaggregatedPlatform(
        id=20,
        name="doris-cloud",
        title="Doris Cloud",
        project_id=1,
        platform_fdb_id=3,
        s3_storage_id=5,
        s3_location="s3://my-doris-bucket/cluster-1",
        storage_vault_name="s3_vault_1",
        compute_group_name="cg1",
        fe_replicas=1,
        be_replicas=2,
        ms_replicas=1,
        admin_password=encrypt_password("adminpass123"),
        operator_password=encrypt_password("oppass123"),
    )

    mock_project = MagicMock()
    mock_project.name = "analytics"
    mock_project.title = "Analytics"
    mock_project.ingress_domain = "apps.example.com"
    mock_project.k8s_cluster_id = 1
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")

    mock_s3 = MagicMock()
    mock_s3.endpoint_url = "https://s3.example.com"
    mock_s3.region = "us-east-1"
    mock_s3.access_key = "AKIA_TEST"
    mock_s3.secret_key = encrypt_password("SECRET_TEST")
    mock_s3.verify_ssl = True

    mock_s3_svc = MagicMock()
    mock_s3_svc.get = AsyncMock(return_value=mock_s3)

    mock_fdb_model = MagicMock()
    mock_fdb_model.name = "fdb-shared"
    mock_fdb_model.project_id = 1
    mock_fdb_svc = MagicMock()
    mock_fdb_svc.get = AsyncMock(return_value=mock_fdb_model)
    mock_fdb_svc._resolve_namespace = AsyncMock(return_value="fdb-ns")
    mock_fdb_svc.project = AsyncMock(return_value=mock_project)

    with (
        patch(
            "citadel.platform_service.doris_disaggregated.service.S3StorageService.get_service",
            new=AsyncMock(return_value=mock_s3_svc),
        ) as mock_get_s3_svc,
        patch(
            "citadel.platform_service.doris_disaggregated.service.FoundationDBPlatformService.get_service",
            new=AsyncMock(return_value=mock_fdb_svc),
        ),
    ):
        vars_dict = await svc.template_vars(model)
        mock_get_s3_svc.assert_awaited_once_with(request, session)
        assert vars_dict["fdb_cluster_name"] == "fdb-shared"
        assert vars_dict["fdb_namespace"] == "fdb-ns"
        assert vars_dict["fdb_address"] is None
        assert vars_dict["s3_endpoint"] == "https://s3.example.com"
        assert vars_dict["s3_region"] == "us-east-1"
        assert vars_dict["s3_access_key"] == "AKIA_TEST"
        assert vars_dict["s3_secret_key"] == "SECRET_TEST"
        assert vars_dict["s3_bucket"] == "my-doris-bucket"
        assert vars_dict["s3_prefix"] == "cluster-1"
        assert vars_dict["ms_image"] == "apache/doris"
        assert vars_dict["ms_image_tag"] == "ms-4.1.5"
        assert vars_dict["disaggregated_chart_repo"] == "ghcr.io/dataxera/citadel/charts"
        assert vars_dict["disaggregated_chart_name"] == "doris-disaggregated"
        assert vars_dict["disaggregated_chart_version"] == "0.1.0"
        assert vars_dict["is_citadel_disaggregated_chart"] is True
        assert vars_dict["fe_service_name"] == "doris-cloud-fe"

        manifests = await svc.render_manifests(model)
        docs = [d for d in yaml.safe_load_all(manifests) if d]
        assert "repoURL: ghcr.io/dataxera/citadel/charts" in manifests
        assert "chart: doris-disaggregated" in manifests
        assert 'fdbClusterName: "fdb-shared"' in manifests
        assert 'namespace: "fdb-ns"' in manifests
        assert "msSpec:" in manifests
        assert "computeGroupNames:" in manifests
        assert "- cg1" in manifests
        assert "computeSpec:" in manifests
        assert "CREATE STORAGE VAULT IF NOT EXISTS" in manifests
        assert "SET ${STORAGE_VAULT_NAME} AS DEFAULT STORAGE VAULT" in manifests
        assert not any(d.get("kind") == "CronJob" for d in docs)

        route = next(d for d in docs if d.get("kind") == "HTTPRoute")
        assert route["spec"]["rules"][0]["backendRefs"][0] == {
            "name": "doris-cloud-fe",
            "port": 8030,
        }

        lb_svc = next(
            d for d in docs if d.get("kind") == "Service" and d["metadata"]["name"] == "doris-cloud-mysql-lb"
        )
        assert lb_svc["spec"]["selector"] == {
            "app.doris.disaggregated.cluster": "doris-cloud",
            "app.doris.disaggregated.ownerreference/name": "doris-cloud",
            "app.doris.disaggregated.type": "fe",
        }
        assert "app.kubernetes.io/instance" not in lb_svc["spec"]["selector"]
        assert "app.kubernetes.io/component" not in lb_svc["spec"]["selector"]

        job = next(d for d in docs if d.get("kind") == "Job")
        job_script = job["spec"]["template"]["spec"]["containers"][0]["command"][2]
        assert 'FE_HOST="doris-cloud-fe.analytics-ns.svc.cluster.local"' in job_script

        assert not any(
            d.get("kind") == "ConfigMap" and d["metadata"]["name"] == "fe-configmap"
            for d in docs
        )

        app = next(d for d in docs if d.get("kind") == "Application")
        assert "ignoreDifferences" not in app["spec"]
        vals = yaml.safe_load(app["spec"]["source"]["helm"]["values"])
        assert vals["feSpec"]["jvmXmsMb"] == 3072
        assert vals["feSpec"]["jvmXmxMb"] == 3072
        assert vals["feSpec"]["jvmExtraOpts"] == "-XX:+UseG1GC"
        assert vals["computeSpec"]["memLimitPct"] == 80
        assert vals["computeSpec"]["maxCompactionThreads"] == 4


@pytest.mark.asyncio
async def test_doris_disaggregated_legacy_selectdb_chart_compat(mock_service_dependencies):
    """Test legacy SelectDB disaggregated chart retains standalone fe-configmap and ignoreDifferences."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    model = DorisDisaggregatedPlatform(
        id=20,
        name="doris-legacy",
        title="Doris Legacy",
        project_id=1,
        platform_fdb_id=3,
        s3_storage_id=5,
        s3_location="s3://my-doris-bucket/legacy",
        admin_password=encrypt_password("adminpass123"),
        operator_password=encrypt_password("oppass123"),
    )

    mock_project = MagicMock(title="Analytics", ingress_domain="apps.example.com", k8s_cluster_id=1)
    mock_project.name = "analytics"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")

    mock_s3 = MagicMock(
        endpoint_url="https://s3.example.com",
        region="us-east-1",
        access_key="AKIA_TEST",
        secret_key=encrypt_password("SECRET_TEST"),
        verify_ssl=True,
    )
    mock_s3_svc = MagicMock(get=AsyncMock(return_value=mock_s3))
    mock_fdb_model = MagicMock(project_id=1)
    mock_fdb_model.name = "fdb-shared"
    mock_fdb_svc = MagicMock(
        get=AsyncMock(return_value=mock_fdb_model),
        _resolve_namespace=AsyncMock(return_value="fdb-ns"),
        project=AsyncMock(return_value=mock_project),
    )

    async def _mock_resolve_chart(m, comp, key, repo, chart, ver):
        if key == "disaggregated":
            return ("https://charts.selectdb.com", "doris-disaggregated", "25.8.0")
        return (repo, chart, ver)

    with (
        patch.object(svc, "resolve_chart", side_effect=_mock_resolve_chart),
        patch(
            "citadel.platform_service.doris_disaggregated.service.S3StorageService.get_service",
            new=AsyncMock(return_value=mock_s3_svc),
        ),
        patch(
            "citadel.platform_service.doris_disaggregated.service.FoundationDBPlatformService.get_service",
            new=AsyncMock(return_value=mock_fdb_svc),
        ),
    ):
        vars_dict = await svc.template_vars(model)
        assert vars_dict["is_citadel_disaggregated_chart"] is False
        manifests = await svc.render_manifests(model)

    docs = [d for d in yaml.safe_load_all(manifests) if d]
    fe_cm = next(
        d for d in docs if d.get("kind") == "ConfigMap" and d["metadata"]["name"] == "fe-configmap"
    )
    assert fe_cm["metadata"]["namespace"] == "analytics-ns"
    assert "-Xmx3072m" in fe_cm["data"]["fe.conf"]
    assert "enable_fqdn_mode=true" in fe_cm["data"]["fe.conf"]
    app = next(d for d in docs if d.get("kind") == "Application")
    assert {
        "group": "",
        "kind": "ConfigMap",
        "name": "fe-configmap",
        "jsonPointers": ["/data"],
    } in app["spec"]["ignoreDifferences"]


@pytest.mark.asyncio
async def test_doris_disaggregated_cross_cluster_fdb_address(mock_service_dependencies):
    """Test disaggregated Doris renders msSpec.fdb.address when FDB lives on a different K8s cluster."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    model = DorisDisaggregatedPlatform(
        id=29,
        name="doris-xcluster",
        title="Doris Cross Cluster",
        project_id=1,
        platform_fdb_id=9,
        s3_storage_id=5,
        s3_location="s3://my-doris-bucket/xcluster",
        admin_password=encrypt_password("adminpass123"),
        operator_password=encrypt_password("oppass123"),
    )

    doris_project = MagicMock(title="P1", ingress_domain="apps.example.com", k8s_cluster_id=1)
    doris_project.name = "p1"
    fdb_project = MagicMock(title="P2", ingress_domain="apps2.example.com", k8s_cluster_id=2)
    fdb_project.name = "p2"
    svc.project = AsyncMock(return_value=doris_project)
    svc._resolve_namespace = AsyncMock(return_value="p1-ns")

    mock_s3 = MagicMock(
        endpoint_url="https://s3.example.com",
        region="us-east-1",
        access_key="AKIA_TEST",
        secret_key=encrypt_password("SECRET_TEST"),
        verify_ssl=True,
    )
    mock_s3_svc = MagicMock(get=AsyncMock(return_value=mock_s3))
    mock_fdb_model = MagicMock(project_id=2)
    mock_fdb_model.name = "fdb-remote"
    mock_fdb_svc = MagicMock(
        get=AsyncMock(return_value=mock_fdb_model),
        _resolve_namespace=AsyncMock(return_value="p2-ns"),
        project=AsyncMock(return_value=fdb_project),
        _resolve_source_connection_string=AsyncMock(
            return_value="fdb_remote:abc@10.0.0.1:4501,10.0.0.2:4501"
        ),
    )

    with (
        patch(
            "citadel.platform_service.doris_disaggregated.service.S3StorageService.get_service",
            new=AsyncMock(return_value=mock_s3_svc),
        ),
        patch(
            "citadel.platform_service.doris_disaggregated.service.FoundationDBPlatformService.get_service",
            new=AsyncMock(return_value=mock_fdb_svc),
        ),
    ):
        vars_dict = await svc.template_vars(model)
        assert vars_dict["fdb_address"] == "fdb_remote:abc@10.0.0.1:4501,10.0.0.2:4501"
        manifests = await svc.render_manifests(model)

    docs = [d for d in yaml.safe_load_all(manifests) if d]
    app = next(d for d in docs if d.get("kind") == "Application")
    vals = yaml.safe_load(app["spec"]["source"]["helm"]["values"])
    assert vals["msSpec"]["fdb"] == {"address": "fdb_remote:abc@10.0.0.1:4501,10.0.0.2:4501"}


@pytest.mark.asyncio
async def test_doris_disaggregated_poller_extracts_cloud_instance_id(mock_service_dependencies):
    """Test DorisDisaggregatedPoller reads status.feStatus.clusterId and persists model.cloud_instance_id."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    model = DorisDisaggregatedPlatform(
        id=30,
        name="doris-cloud",
        title="Doris Cloud",
        project_id=1,
        platform_fdb_id=3,
        s3_storage_id=5,
        s3_location="s3://my-doris-bucket/cluster-1",
        fe_replicas=1,
        be_replicas=1,
        ms_replicas=1,
        admin_password=encrypt_password("supersecret123"),
    )
    state = DorisDisaggregatedPlatformState(platform_id=30, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="default")
    svc.project = AsyncMock(return_value=MagicMock(ingress_domain="example.com"))

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = [
        {"status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}}},
        {"status": {"feStatus": {"clusterId": "1778483962"}}},
    ]
    mock_core_v1 = MagicMock()
    mock_pod_list = MagicMock()
    mock_pod_list.items = [
        _make_mock_pod("doris-cloud-fe-0", ready=True),
        _make_mock_pod("doris-cloud-ms-0", ready=True),
        _make_mock_pod("doris-cloud-cg1-0", ready=True),
    ]
    mock_core_v1.list_namespaced_pod.return_value = mock_pod_list
    mock_core_v1.read_namespaced_service.side_effect = Exception("not found")
    mock_node_list = MagicMock()
    mock_node_list.items = []
    mock_core_v1.list_node.return_value = mock_node_list

    with (
        patch("citadel.platform_service.doris_disaggregated.poller.config.load_incluster_config"),
        patch("citadel.platform_service.doris_disaggregated.poller.client.ApiClient"),
        patch(
            "citadel.platform_service.doris_disaggregated.poller.client.CustomObjectsApi",
            return_value=mock_custom_api,
        ),
        patch(
            "citadel.platform_service.doris_disaggregated.poller.client.CoreV1Api",
            return_value=mock_core_v1,
        ),
    ):
        poller = DorisDisaggregatedPoller(svc, model)
        await poller.poll()

    assert state.extra_data["cloud_instance_id"] == "1778483962"
    assert model.cloud_instance_id == "1778483962"
    session.add.assert_any_call(model)


@pytest.mark.asyncio
async def test_doris_disaggregated_switch_fdb_validation_and_success(mock_service_dependencies):
    """Test switch_fdb validates target FDB health/instance presence and redeploys on success."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    doris = DorisDisaggregatedPlatform(
        id=2,
        name="d-dec",
        title="Disaggregated",
        project_id=1,
        platform_fdb_id=2,
        s3_storage_id=1,
        s3_location="s3://b/doris",
        cloud_instance_id="1778483962",
    )
    with pytest.raises(ValueError, match="already pointing"):
        await svc.switch_fdb(doris, 2)

    mock_fdb_svc = MagicMock()
    target_fdb = FoundationDBPlatform(id=5, name="fdb-dr", title="FDB DR", project_id=1, is_replica=True)
    mock_fdb_svc.get = AsyncMock(return_value=target_fdb)
    mock_fdb_svc.platform_state = AsyncMock(return_value=MagicMock(active=True, status="online"))
    svc.platform_state = AsyncMock(
        return_value=DorisDisaggregatedPlatformState(platform_id=2, active=True, status="online")
    )
    svc.deploy = AsyncMock()

    with patch(
        "citadel.platform_service.doris_disaggregated.service.FoundationDBPlatformService.get_service",
        new=AsyncMock(return_value=mock_fdb_svc),
    ):
        with pytest.raises(ValueError, match="DR replica"):
            await svc.switch_fdb(doris, 5)

        target_fdb.is_replica = False
        mock_fdb_svc.platform_state = AsyncMock(return_value=MagicMock(active=False, status="offline"))
        with pytest.raises(ValueError, match="not active"):
            await svc.switch_fdb(doris, 5)

        mock_fdb_svc.platform_state = AsyncMock(return_value=MagicMock(active=True, status="online"))
        mock_fdb_svc.check_doris_instance_exists = AsyncMock(
            return_value={"exists": False, "locked": True, "available": True, "instances": [], "error": "Database is locked (1038)"}
        )
        with pytest.raises(ValueError, match="locked"):
            await svc.switch_fdb(doris, 5)

        mock_fdb_svc.check_doris_instance_exists = AsyncMock(
            return_value={"exists": False, "locked": False, "available": True, "instances": ["999"], "error": None}
        )
        with pytest.raises(ValueError, match="1778483962"):
            await svc.switch_fdb(doris, 5)

        res_forced = await svc.switch_fdb(doris, 5, force=True)
        assert res_forced["target_fdb_id"] == 5
        assert res_forced["previous_fdb_id"] == 2
        assert doris.platform_fdb_id == 5
        svc.deploy.assert_awaited_once_with(doris)

        doris.platform_fdb_id = 2
        svc.deploy.reset_mock()
        mock_fdb_svc.check_doris_instance_exists = AsyncMock(
            return_value={"exists": True, "locked": False, "available": True, "instances": ["1778483962"], "error": None}
        )
        res = await svc.switch_fdb(doris, 5, force=False)
        assert res["status"] == "success"
        assert res["target_fdb_id"] == 5
        assert res["redeployed"] is True
        assert doris.platform_fdb_id == 5
        svc.deploy.assert_awaited_once_with(doris)


@pytest.mark.asyncio
async def test_doris_disaggregated_s3_location_uniqueness_validation(mock_service_dependencies):
    """Test disaggregated Doris rejects duplicate active (s3_storage_id, s3_location) prefixes."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    existing = DorisDisaggregatedPlatform(
        id=15,
        name="doris-existing",
        title="Existing",
        project_id=1,
        platform_fdb_id=2,
        s3_storage_id=1,
        s3_location="s3://development-test/doris/",
    )
    active_state = DorisDisaggregatedPlatformState(platform_id=15, active=True, status="online")
    inactive_state = DorisDisaggregatedPlatformState(platform_id=15, active=False, status="offline")

    candidate = DorisDisaggregatedPlatform(
        id=16,
        name="doris-dup",
        title="Dup",
        project_id=1,
        platform_fdb_id=5,
        s3_storage_id=1,
        s3_location="s3://development-test/doris",
    )

    mock_res = MagicMock()
    mock_res.all.return_value = [(existing, active_state)]
    session.exec = AsyncMock(return_value=mock_res)
    with pytest.raises(FieldValidationError) as excinfo:
        await svc._validate_s3_location_uniqueness(candidate)
    assert "doris-existing" in str(excinfo.value)

    candidate_diff = DorisDisaggregatedPlatform(
        id=17,
        name="doris-other",
        title="Other",
        project_id=1,
        platform_fdb_id=5,
        s3_storage_id=1,
        s3_location="s3://development-test/doris-2",
    )
    await svc._validate_s3_location_uniqueness(candidate_diff)

    mock_res.all.return_value = [(existing, inactive_state)]
    await svc._validate_s3_location_uniqueness(candidate)


@pytest.mark.asyncio
async def test_doris_disaggregated_poller_counts(mock_service_dependencies):
    """Test DorisDisaggregatedPoller checks FE, MS, and CG pods."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    model = DorisDisaggregatedPlatform(
        id=21,
        name="doris-cloud",
        title="Doris Cloud",
        project_id=1,
        platform_fdb_id=3,
        s3_storage_id=5,
        s3_location="s3://my-doris-bucket/cluster-1",
        compute_group_name="cg1",
        fe_replicas=1,
        be_replicas=2,
        ms_replicas=1,
        admin_password=encrypt_password("supersecret123"),
    )

    state = DorisDisaggregatedPlatformState(platform_id=21, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="default")
    svc.project = AsyncMock(return_value=MagicMock(ingress_domain="example.com"))

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}}
    }

    pods = [
        _make_mock_pod("doris-cloud-fe-0", ready=True),
        _make_mock_pod("doris-cloud-ms-0", ready=True),
        _make_mock_pod("doris-cloud-cg1-0", ready=True),
        _make_mock_pod("doris-cloud-cg1-1", ready=True),
    ]
    mock_core_v1 = MagicMock()
    mock_pod_list = MagicMock()
    mock_pod_list.items = pods
    mock_core_v1.list_namespaced_pod.return_value = mock_pod_list
    mock_core_v1.read_namespaced_service.side_effect = Exception("not found")
    mock_node_list = MagicMock()
    mock_node_list.items = []
    mock_core_v1.list_node.return_value = mock_node_list

    with (
        patch("citadel.platform_service.doris_disaggregated.poller.config.load_incluster_config"),
        patch("citadel.platform_service.doris_disaggregated.poller.client.ApiClient"),
        patch(
            "citadel.platform_service.doris_disaggregated.poller.client.CustomObjectsApi",
            return_value=mock_custom_api,
        ),
        patch(
            "citadel.platform_service.doris_disaggregated.poller.client.CoreV1Api",
            return_value=mock_core_v1,
        ),
    ):
        poller = DorisDisaggregatedPoller(svc, model)
        await poller.poll()

    assert state.status == "online"
    assert "FE 1/1" in state.message
    assert "MS 1/1" in state.message
    assert "CG 2/2" in state.message


@pytest.mark.asyncio
async def test_doris_disaggregated_poller_fallback_uris(mock_service_dependencies):
    """Test DorisDisaggregatedPoller uses -fe service name for internal fallback URIs."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    model = DorisDisaggregatedPlatform(
        id=24,
        name="doris-cloud",
        title="Doris Cloud",
        project_id=1,
        platform_fdb_id=3,
        s3_storage_id=5,
        s3_location="s3://my-doris-bucket/cluster-1",
        admin_password=encrypt_password("supersecret123"),
    )

    state = DorisDisaggregatedPlatformState(platform_id=24, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="default")
    svc.project = AsyncMock(return_value=MagicMock(ingress_domain=None))

    with patch("asyncio.to_thread") as mock_thread:
        mock_thread.return_value = (
            "online",
            "Sync: Synced, Health: Healthy | Pods: FE 3/3, MS 1/1, CG 3/3",
            {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}, "load_balancer_ips": []},
            [],
            [],
        )
        poller = DorisDisaggregatedPoller(svc, model)
        await poller.poll()

    assert state.query_uri == "mysql://root:supersecret123@doris-cloud-fe.default.svc.cluster.local:9030"
    assert state.fe_http_uri == "http://doris-cloud-fe.default.svc.cluster.local:8030"


@pytest.mark.asyncio
async def test_doris_disaggregated_overview_spec(mock_service_dependencies):
    """Test overview_spec returns disaggregated FE/MS/CG service names."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    decoupled = DorisDisaggregatedPlatform(
        name="doris-dec",
        title="Disaggregated",
        project_id=1,
        platform_fdb_id=1,
        s3_storage_id=1,
        s3_location="s3://bucket/prefix",
        compute_group_name="cg1",
    )
    dec_spec = await svc.overview_spec(decoupled)
    assert "doris-dec-fe" in dec_spec.service_names
    assert "doris-dec-fe-internal" in dec_spec.service_names
    assert "doris-dec-ms" in dec_spec.service_names
    assert "doris-dec-cg1" in dec_spec.service_names
    assert "doris-dec-cg1-external" in dec_spec.service_names
    assert "doris-dec-mysql-lb" in dec_spec.service_names
    assert "doris-dec-fe-service" not in dec_spec.service_names
    assert "doris-dec-ms-service" not in dec_spec.service_names


@pytest.mark.asyncio
async def test_doris_disaggregated_nullable_orm_fields_render_manifests(mock_service_dependencies):
    """Test manifest rendering backfills legacy NULL ORM columns."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    mock_project = MagicMock(title="P1", ingress_domain="apps.example.com")
    mock_project.name = "p1"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="p1-ns")

    decoupled = DorisDisaggregatedPlatform(
        name="doris-null-d",
        title="Null D",
        project_id=1,
        platform_fdb_id=1,
        s3_storage_id=1,
        s3_location="s3://bucket/prefix",
    )
    decoupled.fe_jvm_xms_gb = None
    decoupled.fe_jvm_xmx_gb = None
    decoupled.fe_jvm_extra_opts = None
    decoupled.be_mem_limit_pct = None
    decoupled.be_max_compaction_threads = None

    mock_s3 = MagicMock(
        endpoint_url="https://s3.example.com",
        region="us-east-1",
        access_key="AKIA",
        secret_key=encrypt_password("SEC"),
        verify_ssl=True,
    )
    mock_s3_svc = MagicMock(get=AsyncMock(return_value=mock_s3))
    mock_fdb_model = MagicMock()
    mock_fdb_model.name = "fdb-1"
    mock_fdb_model.project_id = 1
    mock_fdb_svc = MagicMock(
        get=AsyncMock(return_value=mock_fdb_model),
        _resolve_namespace=AsyncMock(return_value="p1-ns"),
        project=AsyncMock(return_value=mock_project),
    )
    with (
        patch(
            "citadel.platform_service.doris_disaggregated.service.S3StorageService.get_service",
            new=AsyncMock(return_value=mock_s3_svc),
        ),
        patch(
            "citadel.platform_service.doris_disaggregated.service.FoundationDBPlatformService.get_service",
            new=AsyncMock(return_value=mock_fdb_svc),
        ),
    ):
        decoupled_manifests = await svc.render_manifests(decoupled)
    assert "jvmXmsMb: 3072" in decoupled_manifests
    assert "jvmXmxMb: 3072" in decoupled_manifests
    assert "memLimitPct: 80" in decoupled_manifests
    assert "maxCompactionThreads: 4" in decoupled_manifests


@pytest.mark.asyncio
async def test_doris_disaggregated_requires_stack_0_2_0(mock_service_dependencies):
    """Test that disaggregated Doris is rejected on stack < 0.2.0 and allowed on >= 0.2.0."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    model = DorisDisaggregatedPlatform(
        id=22,
        name="doris-cloud",
        title="Doris Cloud",
        project_id=1,
        platform_fdb_id=3,
        s3_storage_id=5,
        s3_location="s3://my-doris-bucket/cluster-1",
    )

    svc._resolve_cluster_stack = AsyncMock(return_value=MagicMock(version="0.1.2"))
    with pytest.raises(FieldValidationError) as excinfo:
        await svc._validate_stack_version(model)
    assert "0.2.0 or higher" in str(excinfo.value)

    svc._resolve_cluster_stack = AsyncMock(return_value=MagicMock(version="0.2.0"))
    await svc._validate_stack_version(model)


@pytest.mark.asyncio
async def test_doris_disaggregated_per_component_affinity(mock_service_dependencies):
    """Test per-component cluster_role and deployment_method generate component-scoped affinity."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    mock_project = MagicMock(title="P1", ingress_domain="apps.example.com")
    mock_project.name = "p1"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="p1-ns")

    decoupled = DorisDisaggregatedPlatform.model_validate(
        {
            "id": 26,
            "name": "doris-dec-aff",
            "title": "Doris Dec Aff",
            "project_id": 1,
            "platform_fdb_id": 1,
            "s3_storage_id": 1,
            "s3_location": "s3://bucket/prefix",
            "compute_group_name": "cg_fast",
            "fe_deployment_method": "require_different_nodes",
            "be_deployment_method": "prefer_different_nodes",
            "ms_deployment_method": "prefer_different_nodes",
        }
    )
    mock_s3 = MagicMock(
        endpoint_url="https://s3.example.com",
        region="us-east-1",
        access_key="AKIA",
        secret_key=encrypt_password("SEC"),
        verify_ssl=True,
    )
    mock_s3_svc = MagicMock(get=AsyncMock(return_value=mock_s3))
    mock_fdb_model = MagicMock()
    mock_fdb_model.name = "fdb-1"
    mock_fdb_model.project_id = 1
    mock_fdb_svc = MagicMock(
        get=AsyncMock(return_value=mock_fdb_model),
        _resolve_namespace=AsyncMock(return_value="p1-ns"),
        project=AsyncMock(return_value=mock_project),
    )
    with (
        patch(
            "citadel.platform_service.doris_disaggregated.service.S3StorageService.get_service",
            new=AsyncMock(return_value=mock_s3_svc),
        ),
        patch(
            "citadel.platform_service.doris_disaggregated.service.FoundationDBPlatformService.get_service",
            new=AsyncMock(return_value=mock_fdb_svc),
        ),
    ):
        dec_vars = await svc.template_vars(decoupled)
    assert "app.doris.disaggregated.cluster" in dec_vars["fe_affinity_yaml"]
    assert "app.doris.disaggregated.type" in dec_vars["fe_affinity_yaml"]
    assert "app.doris.disaggregated.cluster" in dec_vars["be_affinity_yaml"]
    assert "app.doris.disaggregated.cg-uniqueid" in dec_vars["be_affinity_yaml"]
    assert "cg_fast" in dec_vars["be_affinity_yaml"]
    assert "app.doris.disaggregated.type" in dec_vars["ms_affinity_yaml"]
    assert "app.kubernetes.io/instance" not in dec_vars["fe_affinity_yaml"]


@pytest.mark.asyncio
async def test_doris_disaggregated_validate_on_update_self_partial_and_full(mock_service_dependencies):
    """Self-update with Update DorisDisaggregatedPlatform succeeds for partial and full payloads."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)
    svc._resolve_cluster_stack = AsyncMock(return_value=MagicMock(version="0.3.0"))

    existing = DorisDisaggregatedPlatform(
        id=10,
        name="doris-primary",
        title="Doris Primary",
        project_id=1,
        platform_fdb_id=2,
        s3_storage_id=1,
        s3_location="s3://my-bucket/doris",
    )
    active_state = DorisDisaggregatedPlatformState(platform_id=10, active=True, status="online")
    mock_res = MagicMock()
    mock_res.all.return_value = [(existing, active_state)]
    session.exec = AsyncMock(return_value=mock_res)

    UpdateModel = DorisDisaggregatedPlatformService.updatemodel_class()
    assert "id" not in UpdateModel.model_fields

    partial_update = UpdateModel(title="Renamed")
    assert not hasattr(partial_update, "id")
    await svc._validate_on_update(existing, partial_update)

    full_update = UpdateModel(
        project_id=1,
        name="doris-primary",
        title="Doris Primary Updated",
        platform_fdb_id=2,
        s3_storage_id=1,
        s3_location="s3://my-bucket/doris/",
    )
    await svc._validate_on_update(existing, full_update)


@pytest.mark.asyncio
async def test_doris_disaggregated_validate_on_update_s3_collision_partial(mock_service_dependencies):
    """Partial update changing s3_location to match another active cluster raises FieldValidationError."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)
    svc._resolve_cluster_stack = AsyncMock(return_value=MagicMock(version="0.3.0"))

    existing = DorisDisaggregatedPlatform(
        id=10,
        name="doris-one",
        title="Doris One",
        project_id=1,
        platform_fdb_id=2,
        s3_storage_id=1,
        s3_location="s3://my-bucket/doris-1",
    )
    other = DorisDisaggregatedPlatform(
        id=20,
        name="doris-two",
        title="Doris Two",
        project_id=1,
        platform_fdb_id=3,
        s3_storage_id=1,
        s3_location="s3://my-bucket/doris-2/",
    )
    other_state = DorisDisaggregatedPlatformState(platform_id=20, active=True, status="online")
    mock_res = MagicMock()
    mock_res.all.return_value = [(other, other_state)]
    session.exec = AsyncMock(return_value=mock_res)

    UpdateModel = DorisDisaggregatedPlatformService.updatemodel_class()
    partial_update = UpdateModel(s3_location="s3://my-bucket/doris-2")

    with pytest.raises(FieldValidationError) as excinfo:
        await svc._validate_on_update(existing, partial_update)
    assert excinfo.value.detail[0]["loc"] == ["s3_location"]
    assert "doris-two" in str(excinfo.value)


@pytest.mark.asyncio
async def test_doris_disaggregated_validate_on_update_stack_version_partial(mock_service_dependencies):
    """Partial update omitting project_id still checks stack version via existing model."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    resolved_models = []

    async def _fake_resolve_stack(candidate):
        resolved_models.append(candidate)
        return MagicMock(version="0.1.2")

    svc._resolve_cluster_stack = AsyncMock(side_effect=_fake_resolve_stack)

    existing = DorisDisaggregatedPlatform(
        id=10,
        name="doris-legacy",
        title="Doris Legacy",
        project_id=42,
        platform_fdb_id=2,
        s3_storage_id=1,
        s3_location="s3://my-bucket/doris-legacy",
    )

    UpdateModel = DorisDisaggregatedPlatformService.updatemodel_class()
    partial_update = UpdateModel(title="Renamed")

    with pytest.raises(FieldValidationError) as excinfo:
        await svc._validate_on_update(existing, partial_update)
    assert excinfo.value.detail[0]["loc"] == ["project_id"]
    assert "0.2.0 or higher" in str(excinfo.value)
    assert len(resolved_models) == 1
    assert resolved_models[0].project_id == 42


@pytest.mark.asyncio
async def test_doris_disaggregated_validate_s3_location_uniqueness_direct_update_model(
    mock_service_dependencies,
):
    """Direct call to _validate_s3_location_uniqueness with Update model never raises AttributeError."""
    request, session = mock_service_dependencies
    svc = DorisDisaggregatedPlatformService(request, session)

    other = DorisDisaggregatedPlatform(
        id=20,
        name="doris-other",
        title="Doris Other",
        project_id=1,
        platform_fdb_id=3,
        s3_storage_id=1,
        s3_location="s3://my-bucket/shared",
    )
    other_state = DorisDisaggregatedPlatformState(platform_id=20, active=True, status="online")
    mock_res = MagicMock()
    mock_res.all.return_value = [(other, other_state)]
    session.exec = AsyncMock(return_value=mock_res)

    UpdateModel = DorisDisaggregatedPlatformService.updatemodel_class()
    update_collision = UpdateModel(
        s3_storage_id=1,
        s3_location="s3://my-bucket/shared",
    )
    assert not hasattr(update_collision, "id")
    with pytest.raises(FieldValidationError) as excinfo:
        await svc._validate_s3_location_uniqueness(update_collision)
    assert "doris-other" in str(excinfo.value)

    update_no_collision = UpdateModel(
        s3_storage_id=1,
        s3_location="s3://my-bucket/unique",
    )
    await svc._validate_s3_location_uniqueness(update_no_collision)


def test_split_doris_disaggregated_migration_roundtrip(tmp_path: Path):
    """Verify Alembic migration x6b0c1d2e3f4 upgrades and downgrades decoupled Doris data cleanly."""
    db_path = tmp_path / "mig_test.db"
    db_url = f"sqlite:///{db_path}"
    repo_root = Path(__file__).resolve().parents[3]
    cfg = Config(str(repo_root / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "backend" / "migration"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    engine = sa.create_engine(db_url)
    with engine.begin() as conn:
        # Build the exact pre-x6b0c1d2e3f4 (w5a9b0c1d2e3) tables needed by the migration
        # because legacy migration i4a7d1e52f63 uses non-batch create_foreign_key on SQLite.
        conn.execute(sa.text("CREATE TABLE dxc_project (id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, name TEXT UNIQUE, title TEXT, description TEXT, ingress_domain TEXT)"))
        conn.execute(sa.text("CREATE TABLE dxc_s3_storage (id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, name TEXT UNIQUE, title TEXT, endpoint_url TEXT, access_key TEXT, secret_key TEXT, region TEXT, verify_ssl BOOLEAN)"))
        conn.execute(sa.text("CREATE TABLE dxc_foundationdb_platform (id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, name TEXT UNIQUE, title TEXT, project_id INTEGER REFERENCES dxc_project(id))"))
        conn.execute(sa.text("CREATE TABLE dxc_pgsql_platform (id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, name TEXT UNIQUE, title TEXT, project_id INTEGER REFERENCES dxc_project(id), instances INTEGER, storage_size TEXT, cpu_request FLOAT, cpu_limit FLOAT, mem_request FLOAT, mem_limit FLOAT, db_name TEXT, db_user TEXT, db_pass TEXT)"))
        conn.execute(
            sa.text(
                "CREATE TABLE dxc_doris_platform ("
                "id INTEGER PRIMARY KEY, uuid TEXT NOT NULL, created DATETIME NOT NULL, modified DATETIME NOT NULL, "
                "name TEXT NOT NULL UNIQUE, title VARCHAR(500) NOT NULL, "
                "project_id INTEGER NOT NULL REFERENCES dxc_project(id), "
                "fe_replicas INTEGER NOT NULL, be_replicas INTEGER NOT NULL, "
                "fe_storage_size TEXT NOT NULL, be_storage_size TEXT NOT NULL, "
                "fe_cpu_request FLOAT NOT NULL, fe_cpu_limit FLOAT NOT NULL, "
                "fe_mem_request FLOAT NOT NULL, fe_mem_limit FLOAT NOT NULL, "
                "fe_jvm_xms_gb FLOAT, fe_jvm_xmx_gb FLOAT, fe_jvm_extra_opts TEXT DEFAULT '-XX:+UseG1GC', "
                "be_cpu_request FLOAT NOT NULL, be_cpu_limit FLOAT NOT NULL, "
                "be_mem_request FLOAT NOT NULL, be_mem_limit FLOAT NOT NULL, "
                "be_mem_limit_pct INTEGER DEFAULT 80, be_max_compaction_threads INTEGER DEFAULT 4, "
                "fe_cluster_role TEXT, fe_deployment_method TEXT NOT NULL DEFAULT 'default', "
                "be_cluster_role TEXT, be_deployment_method TEXT NOT NULL DEFAULT 'default', "
                "ms_cluster_role TEXT, ms_deployment_method TEXT NOT NULL DEFAULT 'default', "
                "admin_password TEXT NOT NULL, operator_password TEXT NOT NULL, "
                "deployment_mode TEXT NOT NULL DEFAULT 'coupled', "
                "platform_fdb_id INTEGER, s3_storage_id INTEGER, s3_location TEXT, "
                "storage_vault_name TEXT NOT NULL DEFAULT 'default_s3_vault', "
                "compute_group_name TEXT NOT NULL DEFAULT 'cg1', cloud_instance_id TEXT, "
                "ms_replicas INTEGER NOT NULL DEFAULT 1, "
                "ms_cpu_request FLOAT NOT NULL DEFAULT 0.5, ms_cpu_limit FLOAT NOT NULL DEFAULT 1.0, "
                "ms_mem_request FLOAT NOT NULL DEFAULT 1.0, ms_mem_limit FLOAT NOT NULL DEFAULT 2.0, "
                "enable_fe_backup BOOLEAN NOT NULL DEFAULT false, "
                "fe_backup_s3_storage_id INTEGER, fe_backup_destination TEXT, "
                "fe_backup_schedule TEXT NOT NULL DEFAULT '*/15 * * * *', "
                "fe_backup_retention_count INTEGER NOT NULL DEFAULT 24, "
                "promoted_from_id INTEGER, restore_fe_snapshot_id TEXT, "
                "restore_fe_s3_storage_id INTEGER, restore_fe_backup_destination TEXT, "
                "restore_recovery_mode BOOLEAN NOT NULL DEFAULT false, restore_recovery_journal_id INTEGER, "
                "CONSTRAINT fk_dxc_doris_platform_platform_fdb_id FOREIGN KEY(platform_fdb_id) REFERENCES dxc_foundationdb_platform(id), "
                "CONSTRAINT fk_dxc_doris_platform_s3_storage_id FOREIGN KEY(s3_storage_id) REFERENCES dxc_s3_storage(id), "
                "CONSTRAINT fk_dxc_doris_platform_fe_backup_s3_storage_id FOREIGN KEY(fe_backup_s3_storage_id) REFERENCES dxc_s3_storage(id), "
                "CONSTRAINT fk_dxc_doris_platform_restore_fe_s3_storage_id FOREIGN KEY(restore_fe_s3_storage_id) REFERENCES dxc_s3_storage(id)"
                ")"
            )
        )
        conn.execute(
            sa.text(
                "CREATE TABLE dxc_doris_platform_state ("
                "id INTEGER PRIMARY KEY, uuid TEXT NOT NULL, created DATETIME NOT NULL, modified DATETIME NOT NULL, "
                "platform_id INTEGER NOT NULL REFERENCES dxc_doris_platform(id), "
                "status TEXT NOT NULL, active BOOLEAN NOT NULL, message TEXT, last_heartbeat DATETIME, "
                "node_ports TEXT NOT NULL, cluster_nodes TEXT NOT NULL, extra_data TEXT NOT NULL, "
                "query_uri TEXT, fe_http_uri TEXT, admin_user TEXT, admin_password TEXT, "
                "operator_user TEXT, operator_password TEXT)"
            )
        )
        conn.execute(
            sa.text(
                "CREATE TABLE dxc_dependency_tracker ("
                "id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, "
                "service_uuid TEXT, service_name TEXT, service_type TEXT, "
                "dependency_uuid TEXT, dependency_name TEXT, dependency_type TEXT, relationship TEXT)"
            )
        )
        conn.execute(
            sa.text(
                "CREATE TABLE platform_version ("
                "id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, "
                "project_id INTEGER, service_type TEXT, platform_id INTEGER, platform_uuid TEXT, "
                "version INTEGER, action TEXT, snapshot TEXT, changed_fields TEXT)"
            )
        )
        conn.execute(
            sa.text(
                "CREATE TABLE dxc_name_tracker ("
                "id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, "
                "name TEXT UNIQUE, module TEXT, last_seen DATETIME)"
            )
        )
        conn.execute(
            sa.text(
                "CREATE TABLE dxc_superset_platform ("
                "id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, "
                "name TEXT UNIQUE, title TEXT, project_id INTEGER, platform_pgsql_id INTEGER, "
                "admin_password TEXT, superset_secret_key TEXT, sqllab_enabled BOOLEAN, load_examples BOOLEAN, "
                "database_source_ids TEXT, trino_ids TEXT, doris_ids TEXT, auth_role_mapping TEXT)"
            )
        )
        conn.execute(
            sa.text(
                "CREATE TABLE dxc_data_platform ("
                "id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, "
                "name TEXT UNIQUE, title TEXT, project_id INTEGER, blueprint_id TEXT, "
                "size_preset TEXT, description TEXT, services TEXT, deploy_state TEXT)"
            )
        )

    command.stamp(cfg, "w5a9b0c1d2e3")

    now = datetime.now(timezone.utc).isoformat()
    coupled_uuid_obj = uuid.uuid4()
    decoupled_uuid_obj = uuid.uuid4()
    fdb_uuid_obj = uuid.uuid4()
    sup_uuid_obj = uuid.uuid4()
    coupled_uuid = coupled_uuid_obj.bytes
    decoupled_uuid = decoupled_uuid_obj.bytes
    decoupled_uuid_dashed = str(decoupled_uuid_obj)
    fdb_uuid = fdb_uuid_obj.bytes
    sup_uuid = sup_uuid_obj.bytes

    with engine.begin() as conn:
        proj_id = conn.execute(
            sa.text(
                "INSERT INTO dxc_project (uuid, created, modified, name, title, description, ingress_domain) "
                "VALUES (:uuid, :now, :now, 'proj1', 'Project 1', 'desc', 'apps.example.com') "
                "RETURNING id"
            ),
            {"uuid": uuid.uuid4().bytes, "now": now},
        ).scalar_one()
        s3_id = conn.execute(
            sa.text(
                "INSERT INTO dxc_s3_storage (uuid, created, modified, name, title, endpoint_url, access_key, secret_key, region, verify_ssl) "
                "VALUES (:uuid, :now, :now, 's3-main', 'S3 Main', 'https://s3.example.com', 'ak', 'sk', 'us-east-1', 1) "
                "RETURNING id"
            ),
            {"uuid": uuid.uuid4().bytes, "now": now},
        ).scalar_one()
        fdb_id = conn.execute(
            sa.text(
                "INSERT INTO dxc_foundationdb_platform (uuid, created, modified, name, title, project_id) "
                "VALUES (:uuid, :now, :now, 'fdb-main', 'FDB Main', :pid) "
                "RETURNING id"
            ),
            {"uuid": fdb_uuid, "now": now, "pid": proj_id},
        ).scalar_one()
        coupled_id = conn.execute(
            sa.text(
                "INSERT INTO dxc_doris_platform "
                "(uuid, created, modified, name, title, project_id, deployment_mode, "
                "fe_replicas, be_replicas, fe_storage_size, be_storage_size, "
                "fe_cpu_request, fe_cpu_limit, fe_mem_request, fe_mem_limit, "
                "be_cpu_request, be_cpu_limit, be_mem_request, be_mem_limit, "
                "admin_password, operator_password) "
                "VALUES (:uuid, :now, :now, 'doris-coupled', 'Doris Coupled', :pid, 'coupled', "
                "3, 3, '10Gi', '50Gi', 1.0, 2.0, 3.0, 4.0, 2.0, 4.0, 4.0, 8.0, 'adm1', 'op1') "
                "RETURNING id"
            ),
            {"uuid": coupled_uuid, "now": now, "pid": proj_id},
        ).scalar_one()
        conn.execute(
            sa.text(
                "INSERT INTO dxc_doris_platform_state "
                "(uuid, created, modified, platform_id, status, active, node_ports, cluster_nodes, extra_data) "
                "VALUES (:uuid, :now, :now, :pid, 'online', 1, '[]', '[]', '{}')"
            ),
            {"uuid": uuid.uuid4().bytes, "now": now, "pid": coupled_id},
        )
        decoupled_id = conn.execute(
            sa.text(
                "INSERT INTO dxc_doris_platform "
                "(uuid, created, modified, name, title, project_id, deployment_mode, "
                "platform_fdb_id, s3_storage_id, s3_location, storage_vault_name, compute_group_name, "
                "cloud_instance_id, ms_replicas, ms_cpu_request, ms_cpu_limit, ms_mem_request, ms_mem_limit, "
                "fe_replicas, be_replicas, fe_storage_size, be_storage_size, "
                "fe_cpu_request, fe_cpu_limit, fe_mem_request, fe_mem_limit, "
                "be_cpu_request, be_cpu_limit, be_mem_request, be_mem_limit, "
                "admin_password, operator_password) "
                "VALUES (:uuid, :now, :now, 'doris-dec', 'Doris Dec', :pid, 'decoupled', "
                ":fdb_id, :s3_id, 's3://bucket/doris', 'default_s3_vault', 'cg1', "
                "'1778483962', 1, 0.5, 1.0, 1.0, 2.0, "
                "1, 2, '10Gi', '50Gi', 1.0, 2.0, 3.0, 4.0, 2.0, 4.0, 4.0, 8.0, 'adm2', 'op2') "
                "RETURNING id"
            ),
            {
                "uuid": decoupled_uuid,
                "now": now,
                "pid": proj_id,
                "fdb_id": fdb_id,
                "s3_id": s3_id,
            },
        ).scalar_one()
        conn.execute(
            sa.text(
                "INSERT INTO dxc_doris_platform_state "
                "(uuid, created, modified, platform_id, status, active, node_ports, cluster_nodes, extra_data) "
                "VALUES (:uuid, :now, :now, :pid, 'online', 1, '[]', '[]', :extra)"
            ),
            {
                "uuid": uuid.uuid4().bytes,
                "now": now,
                "pid": decoupled_id,
                "extra": json.dumps({"dr_state": {"status": "error"}, "namespace": "p1"}),
            },
        )
        conn.execute(
            sa.text(
                "INSERT INTO dxc_dependency_tracker "
                "(uuid, created, modified, service_uuid, service_name, service_type, "
                "dependency_uuid, dependency_name, dependency_type, relationship) "
                "VALUES (:u1, :now, :now, :dec_uuid, 'doris-dec', 'doris', :fdb_uuid, 'fdb-main', 'foundationdb', 'uses'), "
                "(:u2, :now, :now, :sup_uuid, 'sup-main', 'superset', :dec_uuid, 'doris-dec', 'doris', 'uses')"
            ),
            {
                "u1": uuid.uuid4().bytes,
                "u2": uuid.uuid4().bytes,
                "now": now,
                "dec_uuid": decoupled_uuid_dashed,
                "fdb_uuid": str(fdb_uuid_obj),
                "sup_uuid": str(sup_uuid_obj),
            },
        )
        conn.execute(
            sa.text(
                "INSERT INTO platform_version "
                "(uuid, created, modified, project_id, service_type, platform_id, platform_uuid, "
                "version, action, snapshot, changed_fields) "
                "VALUES (:u, :now, :now, :proj_id, 'doris', :did, :duuid, 1, 'create', '{}', '[]')"
            ),
            {
                "u": uuid.uuid4().bytes,
                "now": now,
                "proj_id": proj_id,
                "did": decoupled_id,
                "duuid": decoupled_uuid,
            },
        )
        conn.execute(
            sa.text(
                "INSERT INTO dxc_name_tracker (uuid, created, modified, name, module, last_seen) "
                "VALUES (:u, :now, :now, 'doris-dec', 'dxc_doris_platform', :now)"
            ),
            {"u": uuid.uuid4().bytes, "now": now},
        )
        pg_id = conn.execute(
            sa.text(
                "INSERT INTO dxc_pgsql_platform (uuid, created, modified, name, title, project_id, instances, storage_size, cpu_request, cpu_limit, mem_request, mem_limit, db_name, db_user, db_pass) "
                "VALUES (:u, :now, :now, 'pg-main', 'PG Main', :pid, 1, '10Gi', 0.5, 1.0, 1.0, 2.0, 'app', 'app', 'pw') "
                "RETURNING id"
            ),
            {"u": uuid.uuid4().bytes, "now": now, "pid": proj_id},
        ).scalar_one()
        conn.execute(
            sa.text(
                "INSERT INTO dxc_superset_platform "
                "(uuid, created, modified, name, title, project_id, platform_pgsql_id, "
                "admin_password, superset_secret_key, sqllab_enabled, load_examples, "
                "database_source_ids, trino_ids, doris_ids, auth_role_mapping) "
                "VALUES (:u, :now, :now, 'sup-main', 'Sup Main', :pid, :pg_id, "
                "'adm', 'sec', 1, 0, '[]', '[]', :doris_ids, '[]')"
            ),
            {
                "u": sup_uuid,
                "now": now,
                "pid": proj_id,
                "pg_id": pg_id,
                "doris_ids": json.dumps([coupled_id, decoupled_id]),
            },
        )
        conn.execute(
            sa.text(
                "INSERT INTO dxc_data_platform "
                "(uuid, created, modified, name, title, project_id, blueprint_id, size_preset, description, services, deploy_state) "
                "VALUES (:u, :now, :now, 'dp-main', 'DP Main', :pid, 'analytical-warehouse-decoupled', 'dev', '', :services, :deploy_state)"
            ),
            {
                "u": uuid.uuid4().bytes,
                "now": now,
                "pid": proj_id,
                "services": json.dumps(
                    [
                        {
                            "step_key": "doris",
                            "service_key": "doris",
                            "label": "Apache Doris (Decoupled)",
                            "id": decoupled_id,
                            "name": "doris-dec",
                            "route": f"/platform/doris/{decoupled_id}",
                        }
                    ]
                ),
                "deploy_state": json.dumps(
                    {
                        "current_step": "doris",
                        "steps": {"doris": {"status": "online"}},
                    }
                ),
            },
        )

    command.upgrade(cfg, "x6b0c1d2e3f4")

    inspector = sa.inspect(engine)
    doris_cols = {c["name"] for c in inspector.get_columns("dxc_doris_platform")}
    for dropped in ("deployment_mode", "platform_fdb_id", "enable_fe_backup", "restore_recovery_mode"):
        assert dropped not in doris_cols

    with engine.connect() as conn:
        coupled_names = conn.execute(sa.text("SELECT name FROM dxc_doris_platform")).scalars().all()
        assert coupled_names == ["doris-coupled"]

        disagg_row = conn.execute(
            sa.text("SELECT id, name, cloud_instance_id FROM dxc_doris_disaggregated_platform")
        ).mappings().one()
        new_id = disagg_row["id"]
        assert disagg_row["name"] == "doris-dec"
        assert disagg_row["cloud_instance_id"] == "1778483962"

        extra_raw = conn.execute(
            sa.text("SELECT extra_data FROM dxc_doris_disaggregated_platform_state WHERE platform_id = :pid"),
            {"pid": new_id},
        ).scalar_one()
        extra = json.loads(extra_raw) if isinstance(extra_raw, str) else extra_raw
        assert extra == {"namespace": "p1"}

        deps = conn.execute(
            sa.text("SELECT service_name, service_type, dependency_type FROM dxc_dependency_tracker ORDER BY service_name")
        ).mappings().all()
        assert deps[0]["service_type"] == "doris_disaggregated"
        assert deps[1]["dependency_type"] == "doris_disaggregated"

        ver = conn.execute(
            sa.text("SELECT service_type, platform_id FROM platform_version")
        ).mappings().one()
        assert ver["service_type"] == "doris_disaggregated"
        assert ver["platform_id"] == new_id

        name_mod = conn.execute(
            sa.text("SELECT module FROM dxc_name_tracker WHERE name = 'doris-dec'")
        ).scalar_one()
        assert name_mod == "dxc_doris_disaggregated_platform"

        sup_row = conn.execute(
            sa.text("SELECT doris_ids, doris_disaggregated_ids FROM dxc_superset_platform")
        ).mappings().one()
        assert json.loads(sup_row["doris_ids"]) == [coupled_id]
        assert json.loads(sup_row["doris_disaggregated_ids"]) == [new_id]

        dp_row = conn.execute(
            sa.text("SELECT services, deploy_state FROM dxc_data_platform")
        ).mappings().one()
        services = json.loads(dp_row["services"])
        deploy_state = json.loads(dp_row["deploy_state"])
        assert services[0]["step_key"] == "doris_disaggregated"
        assert services[0]["service_key"] == "doris_disaggregated"
        assert services[0]["id"] == new_id
        assert services[0]["route"] == f"/platform/doris-disaggregated/{new_id}"
        assert deploy_state["current_step"] == "doris_disaggregated"
        assert "doris_disaggregated" in deploy_state["steps"]

    command.downgrade(cfg, "w5a9b0c1d2e3")

    inspector = sa.inspect(engine)
    assert "dxc_doris_disaggregated_platform" not in inspector.get_table_names()
    with engine.connect() as conn:
        restored = conn.execute(
            sa.text("SELECT id, name, deployment_mode FROM dxc_doris_platform WHERE name = 'doris-dec'")
        ).mappings().one()
        assert restored["deployment_mode"] == "decoupled"
        sup_doris_ids = json.loads(
            conn.execute(sa.text("SELECT doris_ids FROM dxc_superset_platform")).scalar_one()
        )
        assert coupled_id in sup_doris_ids
        assert restored["id"] in sup_doris_ids
    engine.dispose()

