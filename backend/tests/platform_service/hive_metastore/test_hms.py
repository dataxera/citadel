# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from fastapi import Request
from sqlmodel import Session
from citadel.platform_service.hive_metastore import HiveMetastorePlatform, HiveMetastorePlatformService
from citadel.fw.model import AsyncSession
from pydantic import ValidationError
import yaml


@pytest.fixture
def mock_service_dependencies():
    request = MagicMock(spec=Request)
    session = MagicMock(spec=AsyncSession)
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_exec_result.first.return_value = None
    session.exec = AsyncMock(return_value=mock_exec_result)
    return request, session


def test_hms_resource_defaults():
    """Test default values for HMS resource limits and JVM tuning."""
    model = HiveMetastorePlatform(name="test-hms", title="Test HMS", project_id=1, database_id=10, s3_storage_id=100)
    assert model.cpu_request == 1.0
    assert model.cpu_limit == 2.0
    assert model.mem_request == 3.0
    assert model.mem_limit == 3.0
    assert model.jvm_xms_gb == 0.5
    assert model.jvm_xmx_gb == 2.0
    assert model.jvm_max_metaspace_mb == 512
    assert "-XX:+UseG1GC" in model.jvm_extra_opts




def test_hms_validation():
    """Test validation logic for HMS"""
    # Valid case
    model = HiveMetastorePlatform.model_validate(
        {
            "name": "test-hms",
            "title": "Test HMS",
            "project_id": 1,
            "database_id": 10,
            "s3_storage_id": 100,
            "cpu_request": 1.0,
            "cpu_limit": 2.0,
        }
    )
    assert model.cpu_request == 1.0

    # Invalid CPU: request > limit
    with pytest.raises(ValidationError) as excinfo:
        HiveMetastorePlatform.model_validate(
            {
                "name": "test-hms",
                "title": "Test HMS",
                "project_id": 1,
                "database_id": 10,
                "s3_storage_id": 100,
                "cpu_request": 2.0,
                "cpu_limit": 1.0,
            }
        )
    assert "CPU request cannot be greater than CPU limit" in str(excinfo.value)

    # Missing database config
    with pytest.raises(ValidationError) as excinfo:
        HiveMetastorePlatform.model_validate(
            {
                "name": "test-hms",
                "title": "Test HMS",
                "project_id": 1,
                "s3_storage_id": 100,
            }
        )
    assert "database_id" in str(excinfo.value)

    # Missing S3 storage config
    with pytest.raises(ValidationError) as excinfo:
        HiveMetastorePlatform.model_validate(
            {
                "name": "test-hms",
                "title": "Test HMS",
                "project_id": 1,
                "database_id": 10,
            }
        )
    assert "s3_storage_id" in str(excinfo.value)

    # Invalid JVM: Xms > Xmx
    with pytest.raises(ValidationError) as excinfo:
        HiveMetastorePlatform.model_validate(
            {
                "name": "test-hms",
                "title": "Test HMS",
                "project_id": 1,
                "database_id": 10,
                "s3_storage_id": 100,
                "jvm_xms_gb": 2.5,
                "jvm_xmx_gb": 2.0,
            }
        )
    assert "JVM Xms cannot be greater than JVM Xmx" in str(excinfo.value)

    # Invalid JVM: Xms > 1.0 GB (schematool runs with HADOOP_CLIENT_OPTS=-Xmx1G)
    with pytest.raises(ValidationError) as excinfo:
        HiveMetastorePlatform.model_validate(
            {
                "name": "test-hms",
                "title": "Test HMS",
                "project_id": 1,
                "database_id": 10,
                "s3_storage_id": 100,
                "jvm_xms_gb": 1.5,
                "jvm_xmx_gb": 2.0,
            }
        )
    assert "JVM Xms cannot exceed 1.0 GB" in str(excinfo.value)

    # Valid JVM: Xms == 1.0 GB is allowed
    valid_xms = HiveMetastorePlatform.model_validate(
        {
            "name": "test-hms",
            "title": "Test HMS",
            "project_id": 1,
            "database_id": 10,
            "s3_storage_id": 100,
            "jvm_xms_gb": 1.0,
            "jvm_xmx_gb": 2.0,
        }
    )
    assert valid_xms.jvm_xms_gb == 1.0

    # Invalid JVM: Xmx + Metaspace > mem_limit
    with pytest.raises(ValidationError) as excinfo:
        HiveMetastorePlatform.model_validate(
            {
                "name": "test-hms",
                "title": "Test HMS",
                "project_id": 1,
                "database_id": 10,
                "s3_storage_id": 100,
                "mem_request": 3.0,
                "mem_limit": 3.0,
                "jvm_xmx_gb": 3.0,
                "jvm_max_metaspace_mb": 512,
            }
        )
    assert "exceed memory limit" in str(excinfo.value)


@pytest.mark.asyncio
async def test_hms_template_rendering(mock_service_dependencies):
    """Test that the HMS templates render correctly"""
    request, session = mock_service_dependencies
    session.flush = AsyncMock()
    svc = HiveMetastorePlatformService(request, session)

    model = HiveMetastorePlatform(
        name="hms-test",
        title="HMS Test",
        project_id=1,
        database_id=10,
        iceberg_enabled=True,
    )

    # Mock _resolve_namespace
    svc._resolve_namespace = AsyncMock(return_value="hms-ns")

    # Mock PgSqlPlatformService
    mock_pgsql_svc = AsyncMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "test-pgsql"
    mock_pgsql_svc.get.return_value = mock_pgsql_model
    
    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "hms_user"
    mock_pgsql_state.db_name = "metastore"
    mock_pgsql_state.db_pass = "secret"
    mock_pgsql_svc.platform_state.return_value = mock_pgsql_state

    # Mock S3StorageService
    mock_s3_svc = AsyncMock()
    mock_s3_model = MagicMock()
    mock_s3_model.endpoint_url = "http://minio:9000"
    mock_s3_model.access_key = "access"
    mock_s3_model.secret_key = "secret"
    mock_s3_svc.get.return_value = mock_s3_model

    model.s3_storage_id = 100

    # Mock S3StorageService
    mock_s3_svc = AsyncMock()
    mock_s3_model = MagicMock()
    mock_s3_model.endpoint_url = "http://minio:9000"
    mock_s3_model.access_key = "access"
    mock_s3_model.secret_key = "secret"
    mock_s3_svc.get.return_value = mock_s3_model

    model.s3_storage_id = 100

    # Mock session.exec for S3StorageService.get
    mock_result = MagicMock()
    mock_result.first.return_value = mock_s3_model
    session.exec.return_value = mock_result

    with patch("citadel.platform_service.hive_metastore.service.PgSqlPlatformService.get_service", AsyncMock(return_value=mock_pgsql_svc)), \
         patch("citadel.platform_service.hive_metastore.service.S3StorageService.get_service", AsyncMock(return_value=mock_s3_svc)):
        # Get template variables
        vars = await svc.template_vars(model)

    assert vars["db_host"] == "test-pgsql-pooler-rw.hms-ns.svc.cluster.local"
    assert vars["db_user"] == "hms_user"
    assert vars["db_name"] == "metastore"
    assert vars["iceberg_enabled"] is True
    assert vars["namespace"] == "hms-ns"
    assert vars["s3_endpoint_url"] == "http://minio:9000"
    assert vars["aws_access_key_id"] == "access"
    assert vars["aws_secret_access_key"] == "secret"

    # Check template rendering logic (basic markers)
    import os
    app_template = os.path.join(svc.template_directory, "10-application.yml.j2")
    with open(app_template, "r") as f:
        content = f.read()
    
    assert "kind: Application" in content
    assert "repoURL: {{ chart_repo }}" in content
    assert "namespace: {{ namespace }}" in content

    sec_template = os.path.join(svc.template_directory, "01-secret.yml.j2")
    with open(sec_template, "r") as f:
        content = f.read()
    
    assert "kind: Secret" in content
    assert "user: \"{{ db_user }}\"" in content


@pytest.mark.asyncio
async def test_hms_manifest_parsing(mock_service_dependencies):
    """Replicate YAML parsing error by rendering and parsing manifests"""
    request, session = mock_service_dependencies
    session.flush = AsyncMock()
    svc = HiveMetastorePlatformService(request, session)

    model = HiveMetastorePlatform(
        name="hms-test",
        title="HMS Test",
        project_id=1,
        database_id=10,
        iceberg_enabled=True,
    )

    # Mock _resolve_namespace
    svc._resolve_namespace = AsyncMock(return_value="hms-ns")

    # Mock PgSqlPlatformService
    mock_pgsql_svc = AsyncMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "test-pgsql"
    mock_pgsql_svc.get.return_value = mock_pgsql_model
    
    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "hms_user"
    mock_pgsql_state.db_name = "metastore"
    mock_pgsql_state.db_pass = "secret-token-123"
    mock_pgsql_svc.platform_state.return_value = mock_pgsql_state

    with patch("citadel.platform_service.hive_metastore.service.PgSqlPlatformService.get_service", AsyncMock(return_value=mock_pgsql_svc)):
        # Render manifest
        full_manifest = await svc.render_manifests(model)
    
    # Try to parse all documents - this should fail if joined incorrectly
    try:
        docs = list(yaml.safe_load_all(full_manifest))
        assert len(docs) >= 2
    except yaml.parser.ParserError as e:
        pytest.fail(f"YAML parsing failed: {e}")




@pytest.mark.asyncio
async def test_hms_fullname_override(mock_service_dependencies):
    """Test that fullnameOverride is present in the rendered manifest"""
    request, session = mock_service_dependencies
    session.flush = AsyncMock()
    svc = HiveMetastorePlatformService(request, session)

    model = HiveMetastorePlatform(
        name="my-custom-hms",
        title="Custom HMS",
        project_id=1,
        database_id=10,
    )

    # Mock _resolve_namespace
    svc._resolve_namespace = AsyncMock(return_value="hms-ns")

    # Mock PgSqlPlatformService
    mock_pgsql_svc = AsyncMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "test-pgsql"
    mock_pgsql_svc.get.return_value = mock_pgsql_model
    
    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "hms_user"
    mock_pgsql_state.db_name = "metastore"
    mock_pgsql_state.db_pass = "secret"
    mock_pgsql_svc.platform_state.return_value = mock_pgsql_state

    with patch("citadel.platform_service.hive_metastore.service.PgSqlPlatformService.get_service", AsyncMock(return_value=mock_pgsql_svc)):
        # Render manifest
        manifest = await svc.render_manifests(model)

    assert "fullnameOverride: my-custom-hms" in manifest


@pytest.mark.asyncio
async def test_hms_image_tag_preserved(mock_service_dependencies):
    """Test that HiveMetastorePlatformService preserves the resolved image tag in manifests."""
    request, session = mock_service_dependencies
    session.flush = AsyncMock()
    svc = HiveMetastorePlatformService(request, session)

    model = HiveMetastorePlatform(
        name="hms-tag-test",
        title="HMS Tag Test",
        project_id=1,
        database_id=10,
    )

    svc._resolve_namespace = AsyncMock(return_value="hms-ns")
    svc.resolve_image = AsyncMock(
        return_value=("ghcr.io/kagesenshi/citadel/hive-metastore", "4.2.0-rev.6")
    )

    mock_pgsql_svc = AsyncMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "test-pgsql"
    mock_pgsql_svc.get.return_value = mock_pgsql_model

    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "hms_user"
    mock_pgsql_state.db_name = "metastore"
    mock_pgsql_state.db_pass = "secret"
    mock_pgsql_svc.platform_state.return_value = mock_pgsql_state

    with patch("citadel.platform_service.hive_metastore.service.PgSqlPlatformService.get_service", AsyncMock(return_value=mock_pgsql_svc)):
        manifest = await svc.render_manifests(model)

    assert 'tag: "4.2.0-rev.6"' in manifest
    assert 'repository: "ghcr.io/kagesenshi/citadel/hive-metastore"' in manifest
    assert 'tag: "latest"' not in manifest


def _make_hms_mock_pod(name: str, phase: str = "Running", ready: bool = True) -> MagicMock:
    """Create a mock Kubernetes pod object for Hive Metastore poller tests."""
    pod = MagicMock()
    pod.metadata.name = name
    pod.status.phase = phase
    cs = MagicMock()
    cs.ready = ready
    pod.status.container_statuses = [cs]
    return pod


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "argo_health,replica_count,ready_count,expected_status",
    [
        ("Healthy", 1, 0, "pending"),
        ("Healthy", 2, 1, "pending"),
        ("Healthy", 2, 2, "online"),
        ("Degraded", 1, 1, "error"),
    ],
)
async def test_hms_poller_instance_counts(
    mock_service_dependencies,
    argo_health,
    replica_count,
    ready_count,
    expected_status,
):
    """Test HiveMetastorePoller compares running pods against configured replica_count."""
    from citadel.platform_service.hive_metastore.model import HiveMetastorePlatformState
    from citadel.platform_service.hive_metastore.poller import HiveMetastorePoller

    request, session = mock_service_dependencies
    session.flush = AsyncMock()
    svc = HiveMetastorePlatformService(request, session)
    model = HiveMetastorePlatform(
        id=21,
        name="hms-test",
        title="HMS Test",
        project_id=1,
        database_id=10,
        replica_count=replica_count,
    )
    state = HiveMetastorePlatformState(platform_id=21, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns")

    pods = [
        _make_hms_mock_pod(f"hms-test-{i}", phase="Running", ready=(i < ready_count))
        for i in range(replica_count)
    ]

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "status": {"sync": {"status": "Synced"}, "health": {"status": argo_health}}
    }
    mock_core_v1 = MagicMock()
    mock_core_v1.list_namespaced_pod.return_value = MagicMock(items=pods)
    mock_core_v1.list_namespaced_service.return_value = MagicMock(items=[])
    mock_core_v1.list_node.return_value = MagicMock(items=[])

    with (
        patch("citadel.platform_service.hive_metastore.poller.config.load_incluster_config"),
        patch("citadel.platform_service.hive_metastore.poller.client.ApiClient"),
        patch("citadel.platform_service.hive_metastore.poller.client.CustomObjectsApi", return_value=mock_custom_api),
        patch("citadel.platform_service.hive_metastore.poller.client.AppsV1Api"),
        patch("citadel.platform_service.hive_metastore.poller.client.CoreV1Api", return_value=mock_core_v1),
    ):
        poller = HiveMetastorePoller(svc, model)
        await poller.poll()

    assert state.status == expected_status
    if expected_status != "error":
        assert f"Pods: {ready_count}/{replica_count}" in state.message


@pytest.mark.asyncio
async def test_hms_poller_reports_argocd_comparison_error(mock_service_dependencies):
    """ArgoCD ComparisonError with Healthy/Unknown must report error, not online/pending."""
    from citadel.platform_service.hive_metastore.model import HiveMetastorePlatformState
    from citadel.platform_service.hive_metastore.poller import HiveMetastorePoller

    request, session = mock_service_dependencies
    session.flush = AsyncMock()
    svc = HiveMetastorePlatformService(request, session)
    model = HiveMetastorePlatform(
        id=22,
        name="hms-err",
        title="HMS Err",
        project_id=1,
        database_id=10,
        replica_count=1,
    )
    state = HiveMetastorePlatformState(platform_id=22, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns")

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "status": {
            "sync": {"status": "Unknown"},
            "health": {"status": "Healthy"},
            "conditions": [
                {
                    "type": "ComparisonError",
                    "message": "Failed to load target state: failed to fetch chart",
                }
            ],
        }
    }
    mock_core_v1 = MagicMock()
    mock_core_v1.list_namespaced_pod.return_value = MagicMock(items=[])
    mock_core_v1.list_namespaced_service.return_value = MagicMock(items=[])
    mock_core_v1.list_node.return_value = MagicMock(items=[])

    with (
        patch("citadel.platform_service.hive_metastore.poller.config.load_incluster_config"),
        patch("citadel.platform_service.hive_metastore.poller.client.ApiClient"),
        patch("citadel.platform_service.hive_metastore.poller.client.CustomObjectsApi", return_value=mock_custom_api),
        patch("citadel.platform_service.hive_metastore.poller.client.AppsV1Api"),
        patch("citadel.platform_service.hive_metastore.poller.client.CoreV1Api", return_value=mock_core_v1),
    ):
        poller = HiveMetastorePoller(svc, model)
        await poller.poll()

    assert state.status == "error"
    assert "ComparisonError" in state.message


def test_hms_warehouse_composite_widget(client):
    """Verify Hive Metastore form exposes composite s3-location widget with s3a scheme for warehouse_dir."""
    for endpoint in (
        "/api/v1/platform/hive-metastore/_create-form",
        "/api/v1/platform/hive-metastore/_edit-form",
    ):
        resp = client.get(endpoint)
        assert resp.status_code == 200
        data = resp.json()["data"]
        widgets = data["widgets"]

        assert widgets["warehouse_dir"]["type"] == "s3-location"
        assert widgets["warehouse_dir"]["scheme"] == "s3a"
        assert widgets["warehouse_dir"]["storage_field"] == "s3_storage_id"
        assert widgets["warehouse_dir"]["merged_fields"] == ["s3_storage_id"]
        assert widgets["s3_storage_id"]["type"] == "relationship"
        assert widgets["s3_storage_id"]["endpoint"] == "/api/v1/s3_storages"


def test_hms_get_and_list_with_invalid_saved_jvm_values(client, test_project):
    """Saved rows with invalid/NULL JVM values should still be returned by GET list and detail endpoints."""
    from sqlalchemy import create_engine, text
    from citadel.config import settings

    project_id = test_project["id"]
    headers = {"X-Project-Id": str(project_id)}

    pg_resp = client.post(
        "/api/v1/platform/pgsql",
        json={
            "name": "hms-test-pg",
            "title": "HMS Test PG",
            "project_id": project_id,
        },
        headers=headers,
    )
    assert pg_resp.status_code == 200, pg_resp.text
    db_id = pg_resp.json()["data"]["id"]

    s3_resp = client.post(
        "/api/v1/s3_storages",
        json={
            "name": "hms-test-s3",
            "title": "HMS Test S3",
            "project_id": project_id,
            "endpoint": "http://s3.example.com",
            "access_key": "ak",
            "secret_key": "sk",
            "region": "us-east-1",
        },
        headers=headers,
    )
    assert s3_resp.status_code == 200, s3_resp.text
    s3_id = s3_resp.json()["data"]["id"]

    hms_resp = client.post(
        "/api/v1/platform/hive-metastore",
        json={
            "name": "starter-s4u1-hms",
            "title": "STARTER-S4U1 Hive Metastore",
            "project_id": project_id,
            "database_id": db_id,
            "s3_storage_id": s3_id,
        },
        headers=headers,
    )
    assert hms_resp.status_code == 200, hms_resp.text
    hms_id = hms_resp.json()["data"]["id"]

    # Simulate legacy/invalid saved data in the database
    engine = create_engine(settings.db_uri)
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE dxc_hive_metastore_platform "
                "SET jvm_xms_gb = NULL, jvm_xmx_gb = NULL "
                "WHERE id = :id"
            ),
            {"id": hms_id},
        )

    list_resp = client.get("/api/v1/platform/hive-metastore", headers=headers)
    assert list_resp.status_code == 200, list_resp.text
    items = list_resp.json()["data"]
    assert len(items) == 1
    assert items[0]["id"] == hms_id
    assert items[0]["jvm_xms_gb"] is None
    assert items[0]["jvm_xmx_gb"] is None

    get_resp = client.get(f"/api/v1/platform/hive-metastore/{hms_id}", headers=headers)
    assert get_resp.status_code == 200, get_resp.text
    item = get_resp.json()["data"]
    assert item["id"] == hms_id
    assert item["jvm_xms_gb"] is None
    assert item["jvm_xmx_gb"] is None

    # POST and PUT with invalid JVM values must still be rejected
    bad_post = client.post(
        "/api/v1/platform/hive-metastore",
        json={
            "name": "bad-hms",
            "title": "Bad HMS",
            "project_id": project_id,
            "database_id": db_id,
            "s3_storage_id": s3_id,
            "jvm_xms_gb": 0,
            "jvm_xmx_gb": 1.0,
        },
        headers=headers,
    )
    assert bad_post.status_code == 422

    bad_put = client.put(
        f"/api/v1/platform/hive-metastore/{hms_id}",
        json={
            "name": "starter-s4u1-hms",
            "title": "STARTER-S4U1 Hive Metastore",
            "project_id": project_id,
            "database_id": db_id,
            "s3_storage_id": s3_id,
            "jvm_xms_gb": 0,
            "jvm_xmx_gb": 1.0,
        },
        headers=headers,
    )
    assert bad_put.status_code == 422


def test_hms_decommission_handles_null_jvm_fields(client, test_project):
    """Decommissioning an HMS row with NULL jvm_xms_gb/jvm_xmx_gb does not fail template rendering."""
    from sqlalchemy import create_engine, text
    from citadel.config import settings

    project_id = test_project["id"]
    headers = {"X-Project-Id": str(project_id)}

    pg_resp = client.post(
        "/api/v1/platform/pgsql",
        json={
            "name": "null-jvm-pg",
            "title": "Null JVM PG",
            "project_id": project_id,
        },
        headers=headers,
    )
    assert pg_resp.status_code == 200, pg_resp.text
    db_id = pg_resp.json()["data"]["id"]

    s3_resp = client.post(
        "/api/v1/s3_storages",
        json={
            "name": "null-jvm-s3",
            "title": "Null JVM S3",
            "project_id": project_id,
            "endpoint": "http://s3.example.com",
            "access_key": "ak",
            "secret_key": "sk",
            "region": "us-east-1",
        },
        headers=headers,
    )
    assert s3_resp.status_code == 200, s3_resp.text
    s3_id = s3_resp.json()["data"]["id"]

    hms_resp = client.post(
        "/api/v1/platform/hive-metastore",
        json={
            "name": "null-jvm-hms",
            "title": "Null JVM HMS",
            "project_id": project_id,
            "database_id": db_id,
            "s3_storage_id": s3_id,
        },
        headers=headers,
    )
    assert hms_resp.status_code == 200, hms_resp.text
    hms_id = hms_resp.json()["data"]["id"]

    engine = create_engine(settings.db_uri)
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE dxc_hive_metastore_platform "
                "SET jvm_xms_gb = NULL, jvm_xmx_gb = NULL "
                "WHERE id = :id"
            ),
            {"id": hms_id},
        )

    with patch(
        "citadel.platform_service.hive_metastore.service.HiveMetastorePlatformService._decommission_from_cluster",
        new_callable=AsyncMock,
    ) as mock_decomm_cluster, patch(
        "citadel.platform_service.hive_metastore.service.HiveMetastorePlatformService._check_decommission_remaining",
        new_callable=AsyncMock,
        return_value=[],
    ):
        decomm_resp = client.post(
            f"/api/v1/platform/hive-metastore/{hms_id}/_decommission",
            headers={**headers, "X-RESOURCE-NAME": "null-jvm-hms"},
        )
        assert decomm_resp.status_code == 200, decomm_resp.text
        mock_decomm_cluster.assert_awaited_once()






