# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import base64
import json
import pytest
import yaml
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import Request
from kubernetes import client as k8s_client
from pydantic import ValidationError
from citadel.config import settings
from citadel.crypto import decrypt_password, encrypt_password, generate_fernet_key
from citadel.fw.model import AsyncSession
from citadel.platform_service.foundationdb import (
    FoundationDBPlatform,
    FoundationDBPlatformService,
    FoundationDBPlatformState,
    FoundationDBPoller,
    router as foundationdb_router,
)
from citadel.platform_service.doris_disaggregated.model import (
    DorisDisaggregatedPlatform,
    DorisDisaggregatedPlatformState,
)
from citadel.platform_service.foundationdb.actions import FoundationDBPromoteAction
from citadel.platform_service.foundationdb.service import (
    _parse_fdb_doris_instances,
    _parse_fdbdr_status,
    _rewrite_connection_string_for_cross_cluster,
)
from citadel.platform_service.foundationdb.state import FoundationDBState


@pytest.fixture
def mock_service_dependencies():
    """Provides mock request and session objects for FoundationDB service tests."""
    request = MagicMock(spec=Request)
    session = MagicMock(spec=AsyncSession)
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_exec_result.first.return_value = None
    session.exec = AsyncMock(return_value=mock_exec_result)
    session.flush = AsyncMock()
    session.add = MagicMock()
    return request, session


def test_foundationdb_defaults_and_validation():
    """Test default values and validation for FoundationDBPlatform."""
    model = FoundationDBPlatform(name="fdb-main", title="FDB Main", project_id=1)
    assert model.redundancy_mode == "double"
    assert model.cluster_controller_count == 3
    assert model.log_count == 3
    assert model.storage_count == 3
    assert model.stateless_count == 1
    assert model.storage_size == "10Gi"
    assert model.log_storage_size == "10Gi"
    assert model.controller_cpu_request == 0.25
    assert model.controller_cpu_limit == 0.5
    assert model.log_cpu_request == 0.5
    assert model.log_cpu_limit == 1.0
    assert model.storage_cpu_request == 0.5
    assert model.storage_cpu_limit == 1.0
    assert model.stateless_cpu_request == 0.5
    assert model.stateless_cpu_limit == 1.0

    # Invalid redundancy_mode == single
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "redundancy_mode": "single",
            }
        )

    # Invalid log_count < 3
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "log_count": 1,
            }
        )

    # Invalid storage_count < 2
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "storage_count": 1,
            }
        )

    # Invalid stateless_count == 0
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "stateless_count": 0,
            }
        )

    # Invalid Storage CPU request > limit
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "storage_cpu_request": 4.0,
                "storage_cpu_limit": 2.0,
            }
        )

    # Invalid Log Memory request > limit
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "log_mem_request": 8.0,
                "log_mem_limit": 4.0,
            }
        )


@pytest.mark.asyncio
async def test_foundationdb_render_manifests(mock_service_dependencies):
    """Test rendering FoundationDB ArgoCD Application manifest."""
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)

    model = FoundationDBPlatform(
        id=1,
        name="fdb-shared",
        title="FDB Shared",
        project_id=1,
        redundancy_mode="double",
        cluster_controller_count=1,
        log_count=3,
        storage_count=2,
        stateless_count=1,
        storage_size="20Gi",
    )
    mock_project = MagicMock(title="Analytics", ingress_domain="apps.example.com")
    mock_project.name = "analytics"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")

    manifests = await svc.render_manifests(model)
    assert "kind: Application" in manifests
    assert "name: fdb-shared" in manifests
    assert "chart: foundationdb" in manifests
    assert "cluster_controller: 1" in manifests
    assert "log: 3" in manifests
    assert "storage: 2" in manifests
    assert "stateless: 1" in manifests
    assert 'storageSize: "20Gi"' in manifests
    assert 'storageSize: "10Gi"' in manifests
    assert "sidecarImage:" in manifests
    assert "foundationdb-kubernetes-sidecar" in manifests


@pytest.mark.asyncio
async def test_foundationdb_render_manifests_locks_stack_versions(test_stack, test_stack_session):
    """Test FoundationDB resolves chart and main/sidecar images from test_stack."""
    request = MagicMock(spec=Request)
    svc = FoundationDBPlatformService(request, test_stack_session)

    model = FoundationDBPlatform(
        id=10,
        name="fdb-locked",
        title="FDB Locked",
        project_id=1,
    )
    mock_project = MagicMock(title="Analytics", ingress_domain="apps.example.com")
    mock_project.name = "analytics"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")
    svc._resolve_cluster_stack = AsyncMock(return_value=test_stack)
    svc._resolve_trusted_certs_pem = AsyncMock(return_value=[])

    manifests = await svc.render_manifests(model)
    assert "repoURL: https://test.example.com/foundationdb" in manifests
    assert "chart: foundationdb" in manifests
    assert "targetRevision: 0.99.0" in manifests
    assert 'repository: "test.registry/foundationdb"' in manifests
    assert 'tag: "7.1.99"' in manifests
    assert 'repository: "test.registry/foundationdb-kubernetes-sidecar"' in manifests
    assert 'tag: "7.1.99-1"' in manifests


@pytest.mark.asyncio
async def test_foundationdb_restart_service_patches_cr(mock_service_dependencies):
    """Test restart_service patches the FoundationDBCluster CR podTemplate annotation."""
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)
    model = FoundationDBPlatform(id=11, name="fdb-restart", title="FDB Restart", project_id=1)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")

    mock_custom_api = MagicMock()
    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch(
            "citadel.platform_service.foundationdb.service.client.CustomObjectsApi",
            return_value=mock_custom_api,
        ),
    ):
        result = await svc.restart_service(model)

    assert result == {"status": "success", "restarted": ["FoundationDBCluster/fdb-restart"]}
    mock_custom_api.patch_namespaced_custom_object.assert_called_once()
    call_kwargs = mock_custom_api.patch_namespaced_custom_object.call_args.kwargs
    assert call_kwargs["group"] == "apps.foundationdb.org"
    assert call_kwargs["version"] == "v1beta2"
    assert call_kwargs["plural"] == "foundationdbclusters"
    assert call_kwargs["namespace"] == "analytics-ns"
    assert call_kwargs["name"] == "fdb-restart"
    annotations = call_kwargs["body"]["spec"]["processes"]["general"]["podTemplate"]["metadata"]["annotations"]
    assert "kubectl.kubernetes.io/restartedAt" in annotations


@pytest.mark.asyncio
async def test_foundationdb_poller(mock_service_dependencies, monkeypatch):
    """Test FoundationDBPoller reads FoundationDBCluster health and encrypts connectionString."""
    monkeypatch.setattr(settings, "fernet_key", generate_fernet_key())
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)

    model = FoundationDBPlatform(id=2, name="fdb-shared", title="FDB Shared", project_id=1)
    state = FoundationDBPlatformState(platform_id=2, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = [
        {"status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}}},
        {
            "status": {
                "health": {"healthy": True},
                "desiredProcessGroups": 7,
                "reconciledProcessGroups": 7,
                "connectionString": "fdb_shared:secret@fdb-shared-log:4501",
            }
        },
    ]

    with (
        patch("citadel.platform_service.foundationdb.poller.config.load_incluster_config"),
        patch("citadel.platform_service.foundationdb.poller.client.ApiClient"),
        patch(
            "citadel.platform_service.foundationdb.poller.client.CustomObjectsApi",
            return_value=mock_custom_api,
        ),
        patch("citadel.platform_service.foundationdb.poller.client.CoreV1Api"),
    ):
        poller = FoundationDBPoller(svc, model)
        await poller.poll()

    assert state.status == "online"
    assert state.config_map_name == "fdb-shared-config"
    assert state.namespace == "analytics-ns"
    assert state.connection_string is not None
    assert state.connection_string != "fdb_shared:secret@fdb-shared-log:4501"
    assert "secret" not in state.connection_string
    assert decrypt_password(state.connection_string) == "fdb_shared:secret@fdb-shared-log:4501"
    assert "ProcessGroups: 7/7" in state.message


@pytest.mark.asyncio
async def test_foundationdb_state_decrypts_connection_string(mock_service_dependencies, monkeypatch):
    """Test FoundationDBState.get decrypts connection_string and handles legacy plaintext."""
    monkeypatch.setattr(settings, "fernet_key", generate_fernet_key())
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)
    model = FoundationDBPlatform(id=2, name="fdb-shared", title="FDB Shared", project_id=1)

    encrypted = encrypt_password("fdb_shared:secret@fdb-shared-log:4501")
    state = FoundationDBPlatformState(
        platform_id=2,
        active=True,
        namespace="analytics-ns",
        config_map_name="fdb-shared-config",
        connection_string=encrypted,
    )
    svc.platform_state = AsyncMock(return_value=state)
    svc.get_argocd_url = AsyncMock(return_value=None)

    result = await FoundationDBState(model, svc).get()
    assert result["connection_string"] == "fdb_shared:secret@fdb-shared-log:4501"

    # Legacy/plaintext fallback should not raise
    state.connection_string = "legacy_plain:pw@fdb:4501"
    legacy_result = await FoundationDBState(model, svc).get()
    assert legacy_result["connection_string"] == "legacy_plain:pw@fdb:4501"


@pytest.mark.asyncio
async def test_foundationdb_per_component_placement(mock_service_dependencies):
    """Test per-component cluster_role and deployment_method generate scoped affinity."""
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)

    model = FoundationDBPlatform.model_validate(
        {
            "id": 3,
            "name": "fdb-aff",
            "title": "FDB Aff",
            "project_id": 1,
            "controller_cluster_role": "ctrl-nodes",
            "controller_deployment_method": "require_different_nodes",
            "log_cluster_role": "log-nodes",
            "log_deployment_method": "prefer_different_nodes",
            "storage_cluster_role": "storage-nodes",
            "storage_deployment_method": "prefer_different_zones",
            "stateless_cluster_role": "stateless-nodes",
            "stateless_deployment_method": "prefer_same_node",
        }
    )
    mock_project = MagicMock(title="P1", ingress_domain="apps.example.com")
    mock_project.name = "p1"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="p1-ns")

    vars_dict = await svc.template_vars(model)
    assert "node-role.kubernetes.io/ctrl-nodes" in vars_dict["controller_affinity_yaml"]
    assert "foundationdb.org/fdb-process-class: cluster_controller" in vars_dict["controller_affinity_yaml"]
    assert "node-role.kubernetes.io/log-nodes" in vars_dict["log_affinity_yaml"]
    assert "foundationdb.org/fdb-process-class: log" in vars_dict["log_affinity_yaml"]
    assert "node-role.kubernetes.io/storage-nodes" in vars_dict["storage_affinity_yaml"]
    assert "foundationdb.org/fdb-process-class: storage" in vars_dict["storage_affinity_yaml"]
    assert "node-role.kubernetes.io/stateless-nodes" in vars_dict["stateless_affinity_yaml"]
    assert "foundationdb.org/fdb-process-class: stateless" in vars_dict["stateless_affinity_yaml"]


def test_foundationdb_backup_model_validation():
    """Test backup and restore model defaults and positive/negative validation."""
    model = FoundationDBPlatform(
        name="fdb-bkp",
        title="FDB Backup",
        project_id=1,
        enable_backup=True,
        backup_destination="s3://my-bucket/fdb/prod",
        s3_storage_id=5,
        backup_snapshot_period_seconds=3600,
        backup_agent_count=3,
        backup_state="Running",
    )
    assert model.enable_backup is True
    assert model.backup_destination == "s3://my-bucket/fdb/prod"
    assert model.backup_snapshot_period_seconds == 3600
    assert model.backup_agent_count == 3
    assert model.backup_state == "Running"

    # Negative: non-s3 URI
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "backup_destination": "https://example.com/bucket",
            }
        )

    # Negative: empty bucket
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "backup_destination": "s3://",
            }
        )

    # Negative: snapshot period too small
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "backup_snapshot_period_seconds": 10,
            }
        )

    # Negative: invalid agent count
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "backup_agent_count": 0,
            }
        )

    # Negative: invalid backup state
    with pytest.raises(ValidationError):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "FDB Bad",
                "project_id": 1,
                "backup_state": "InvalidState",
            }
        )


def test_foundationdb_backup_fieldset_widgets_and_routes():
    """Test backup fieldset, S3LocationWidget config, internal fields, and routes."""
    fieldset_ids = [fs["id"] for fs in FoundationDBPlatformService.fieldsets()]
    assert "backup" in fieldset_ids

    widgets = FoundationDBPlatformService.widgets()
    assert widgets["backup_destination"]["type"] == "s3-location"
    assert widgets["backup_destination"]["storage_field"] == "s3_storage_id"
    assert widgets["backup_destination"]["merged_fields"] == ["s3_storage_id"]
    assert widgets["enable_backup"]["type"] == "boolean"
    assert widgets["backup_snapshot_period_seconds"]["fieldset"] == "backup"
    assert widgets["backup_agent_count"]["fieldset"] == "backup"

    internal = FoundationDBPlatformService.internal_fields()
    for field in (
        "backup_state",
        "restore_source_cluster",
        "restore_backup_destination",
        "restore_s3_storage_id",
        "restore_backup_name",
        "restore_key_ranges",
    ):
        assert field in internal

    route_paths = {r.path for r in foundationdb_router.routes}
    assert "/platform/foundationdb/{id}/_backups" in route_paths
    assert "/platform/foundationdb/{id}/_backups/state" in route_paths
    assert "/platform/foundationdb/{id}/_backups/{backup_name}" in route_paths
    assert "/platform/foundationdb/{id}/_restore" in route_paths


def test_foundationdb_build_blobstore_config():
    """Test blobstore configuration builder for AWS S3 and custom HTTP/HTTPS S3 endpoints."""
    # AWS S3 (no custom endpoint)
    aws_s3 = SimpleNamespace(
        region="ap-southeast-1",
        access_key="AKIA1234",
        secret_key="supersecret",
        endpoint_url=None,
        verify_ssl=True,
    )
    cfg = FoundationDBPlatformService._build_blobstore_config(
        aws_s3, "s3://prod-backups/fdb/main", "continuous", secret_key="supersecret"
    )
    assert cfg["account_name"] == "AKIA1234@s3.ap-southeast-1.amazonaws.com:443"
    assert cfg["bucket"] == "prod-backups"
    assert cfg["backup_name"] == "fdb/main/continuous"
    assert "sc=0" not in cfg["url_parameters"]
    assert "region=ap-southeast-1" in cfg["url_parameters"]
    creds = json.loads(cfg["credentials_json"])
    assert creds["accounts"]["AKIA1234@s3.ap-southeast-1.amazonaws.com"]["secret"] == "supersecret"
    assert creds["accounts"]["AKIA1234@s3.ap-southeast-1.amazonaws.com:443"]["secret"] == "supersecret"

    # Custom HTTP MinIO/SeaweedFS endpoint
    minio_s3 = SimpleNamespace(
        region="us-east-1",
        access_key="minioadmin",
        secret_key="miniosecret",
        endpoint_url="http://seaweedfs-s3.storage.svc.cluster.local:8333",
        verify_ssl=True,
    )
    cfg_minio = FoundationDBPlatformService._build_blobstore_config(
        minio_s3, "s3://fdb-bkp", "snap-1", secret_key="miniosecret"
    )
    assert cfg_minio["account_name"] == "minioadmin@seaweedfs-s3.storage.svc.cluster.local:8333"
    assert cfg_minio["bucket"] == "fdb-bkp"
    assert cfg_minio["backup_name"] == "snap-1"
    assert "sc=0" in cfg_minio["url_parameters"]
    assert cfg_minio["blobstore_url"].startswith(
        "blobstore://minioadmin@seaweedfs-s3.storage.svc.cluster.local:8333/snap-1?"
    )


@pytest.mark.asyncio
async def test_foundationdb_sync_operator_blob_credentials(mock_service_dependencies):
    """Test merging S3 account credentials into fdb-operator/fdb-blob-credentials Secret."""
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)

    existing_payload = json.dumps(
        {"accounts": {"other@minio:9000": {"secret": "other-secret"}}}
    )
    existing_secret = MagicMock()
    existing_secret.data = {
        "credentials": base64.b64encode(existing_payload.encode("utf-8")).decode("ascii")
    }

    mock_core_v1 = MagicMock()
    mock_core_v1.read_namespaced_secret.return_value = existing_secret

    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch(
            "citadel.platform_service.foundationdb.service.client.CoreV1Api",
            return_value=mock_core_v1,
        ),
    ):
        await svc._sync_operator_blob_credentials(
            None, "ak@s3.us-east-1.amazonaws.com:443", "new-secret"
        )

    mock_core_v1.patch_namespaced_secret.assert_called_once()
    patch_body = mock_core_v1.patch_namespaced_secret.call_args.kwargs["body"]
    merged = json.loads(patch_body["stringData"]["credentials"])
    assert merged["accounts"]["other@minio:9000"]["secret"] == "other-secret"
    assert merged["accounts"]["ak@s3.us-east-1.amazonaws.com"]["secret"] == "new-secret"
    assert merged["accounts"]["ak@s3.us-east-1.amazonaws.com:443"]["secret"] == "new-secret"

    # Also test 404 -> create_namespaced_secret
    mock_core_v1_create = MagicMock()
    mock_core_v1_create.read_namespaced_secret.side_effect = k8s_client.exceptions.ApiException(
        status=404, reason="Not Found"
    )
    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch(
            "citadel.platform_service.foundationdb.service.client.CoreV1Api",
            return_value=mock_core_v1_create,
        ),
    ):
        await svc._sync_operator_blob_credentials(
            None, "ak2@minio:9000", "sec2"
        )

    mock_core_v1_create.create_namespaced_secret.assert_called_once()


@pytest.mark.asyncio
async def test_foundationdb_backup_and_restore_templates(mock_service_dependencies, monkeypatch):
    """Test rendering of Secret, FoundationDBBackup, and FoundationDBRestore templates."""
    monkeypatch.setattr(settings, "fernet_key", generate_fernet_key())
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)

    mock_project = MagicMock(title="Analytics", ingress_domain="apps.example.com")
    mock_project.name = "analytics"
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")

    s3_obj = SimpleNamespace(
        id=10,
        region="us-east-1",
        access_key="ak-prod",
        secret_key=encrypt_password("sk-prod"),
        endpoint_url="http://minio.storage.svc:9000",
        verify_ssl=True,
    )

    # 1) Continuous backup enabled
    model = FoundationDBPlatform(
        id=1,
        name="fdb-prod",
        title="FDB Prod",
        project_id=1,
        enable_backup=True,
        backup_destination="s3://backups/fdb",
        s3_storage_id=10,
        backup_snapshot_period_seconds=43200,
        backup_agent_count=3,
        backup_state="Running",
    )
    with patch("citadel.platform_service.foundationdb.service.S3StorageService") as mock_s3_cls:
        mock_s3_cls.return_value.get = AsyncMock(return_value=s3_obj)
        manifests = await svc.render_manifests(model)

    docs = [d for d in yaml.safe_load_all(manifests) if d]
    kinds = {d["kind"]: d for d in docs}
    assert "Secret" in kinds
    assert kinds["Secret"]["metadata"]["name"] == "fdb-prod-backup-s3-secret"
    assert "Application" in kinds
    assert "FoundationDBBackup" not in kinds
    assert "FoundationDBRestore" not in kinds

    app_spec = kinds["Application"]["spec"]
    helm_values = yaml.safe_load(app_spec["source"]["helm"]["values"])
    assert helm_values["backup"]["enabled"] is True
    assert helm_values["backup"]["backupState"] == "Running"
    assert helm_values["backup"]["agentCount"] == 3
    assert helm_values["backup"]["snapshotPeriodSeconds"] == 43200
    assert helm_values["backup"]["bucket"] == "backups"
    assert helm_values["backup"]["secretName"] == "fdb-prod-backup-s3-secret"
    assert "sk-prod" not in app_spec["source"]["helm"]["values"]
    assert "restore" not in helm_values
    assert any(
        d["kind"] == "FoundationDBBackup"
        and "/spec/backupState" in d["jsonPointers"]
        and "/spec/agentCount" in d["jsonPointers"]
        for d in app_spec["ignoreDifferences"]
    )

    # 2) Restored cluster passes Stopped backup agent + restore Helm values into ArgoCD Application
    restore_model = FoundationDBPlatform(
        id=2,
        name="fdb-rst",
        title="FDB Restored",
        project_id=1,
        enable_backup=False,
        restore_source_cluster="fdb-prod",
        restore_backup_destination="s3://backups/fdb",
        restore_s3_storage_id=10,
        restore_backup_name="fdb/fdb-prod-continuous",
        restore_key_ranges=json.dumps([{"start": "a", "end": "z"}]),
    )
    with patch("citadel.platform_service.foundationdb.service.S3StorageService") as mock_s3_cls:
        mock_s3_cls.return_value.get = AsyncMock(return_value=s3_obj)
        restore_manifests = await svc.render_manifests(restore_model)

    rdocs = [d for d in yaml.safe_load_all(restore_manifests) if d]
    rkinds = {d["kind"]: d for d in rdocs}
    assert rkinds["Secret"]["metadata"]["name"] == "fdb-rst-restore-s3-secret"
    r_values = yaml.safe_load(rkinds["Application"]["spec"]["source"]["helm"]["values"])
    assert r_values["backup"]["enabled"] is True
    assert r_values["backup"]["backupState"] == "Stopped"
    assert r_values["backup"]["secretName"] == "fdb-rst-restore-s3-secret"
    assert r_values["restore"]["enabled"] is True
    assert r_values["restore"]["backupName"] == "fdb/fdb-prod-continuous"
    assert r_values["restore"]["keyRanges"] == [{"start": "a", "end": "z"}]


@pytest.mark.asyncio
async def test_foundationdb_backup_lifecycle_and_restore_methods(
    mock_service_dependencies, monkeypatch
):
    """Test list_backups, trigger_backup, update_backup_state, delete_backup, and restore_from_backup."""
    monkeypatch.setattr(settings, "fernet_key", generate_fernet_key())
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="analytics-ns")
    svc.resolve_image = AsyncMock(return_value=("foundationdb/foundationdb", "7.1.38"))

    model = FoundationDBPlatform(
        id=1,
        name="fdb-prod",
        title="FDB Prod",
        project_id=1,
        enable_backup=True,
        backup_destination="s3://backups/fdb",
        s3_storage_id=10,
        backup_snapshot_period_seconds=86400,
        backup_agent_count=2,
        backup_state="Running",
    )
    s3_obj = SimpleNamespace(
        id=10,
        region="us-east-1",
        access_key="ak-prod",
        secret_key=encrypt_password("sk-prod"),
        endpoint_url="http://minio.storage.svc:9000",
        verify_ssl=True,
    )

    # 1) list_backups
    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "metadata": {"name": "fdb-prod-backup", "namespace": "analytics-ns", "creationTimestamp": "2026-12-20T00:00:00Z"},
        "spec": {
            "clusterName": "fdb-prod",
            "backupState": "Running",
            "agentCount": 2,
            "snapshotPeriodSeconds": 86400,
            "blobStoreConfiguration": {"bucket": "backups", "backupName": "fdb/fdb-prod-continuous"},
        },
        "status": {
            "agentCount": 2,
            "deploymentConfigured": True,
            "backupDetails": {
                "running": True,
                "paused": False,
                "snapshotTime": 86400,
                "url": "blobstore://ak-prod@minio.storage.svc:9000/fdb/fdb-prod-continuous?bucket=backups&sc=0",
            },
        },
    }
    mock_custom_api.list_namespaced_custom_object.return_value = {"items": []}

    mock_job = MagicMock()
    mock_job.metadata = MagicMock(
        name="fdb-prod-bkp-20261220-120000",
        namespace="analytics-ns",
        creation_timestamp=None,
        labels={
            "citadel.dataxera.com/fdb-backup-cluster": "fdb-prod",
            "citadel.dataxera.com/fdb-backup-name": "fdb/fdb-prod-bkp-20261220-120000",
        },
        annotations={
            "citadel.dataxera.com/fdb-backup-url": "blobstore://ak-prod@minio.storage.svc:9000/fdb/fdb-prod-bkp-20261220-120000?bucket=backups&sc=0",
        },
    )
    mock_job.status = MagicMock(
        succeeded=1,
        failed=0,
        active=0,
        start_time=None,
        completion_time=None,
        conditions=[],
    )
    mock_batch_api = MagicMock()
    mock_batch_api.list_namespaced_job.return_value = MagicMock(items=[mock_job])

    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("citadel.platform_service.foundationdb.service.client.CustomObjectsApi", return_value=mock_custom_api),
        patch("citadel.platform_service.foundationdb.service.client.BatchV1Api", return_value=mock_batch_api),
    ):
        listed = await svc.list_backups(model)
        assert listed["continuous_backup"]["backup_state"] == "Running"
        assert listed["continuous_backup"]["running"] is True
        assert len(listed["backups"]) == 2
        assert listed["backups"][0]["trigger_type"] == "continuous"
        assert listed["backups"][1]["trigger_type"] == "manual"
        assert listed["backups"][1]["phase"] == "completed"

    # 2) trigger_backup
    mock_batch_create = MagicMock()
    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch.object(svc, "_sync_operator_blob_credentials", new_callable=AsyncMock),
        patch.object(svc, "_ensure_namespace_backup_secret", new_callable=AsyncMock),
        patch("citadel.platform_service.foundationdb.service.S3StorageService") as mock_s3_cls,
        patch("citadel.platform_service.foundationdb.service.client.BatchV1Api", return_value=mock_batch_create),
    ):
        mock_s3_cls.return_value.get = AsyncMock(return_value=s3_obj)
        res = await svc.trigger_backup(model, backup_name="my-snap")
        assert res["status"] == "success"
        assert res["backup_name"] == "my-snap"
        mock_batch_create.create_namespaced_job.assert_called_once()
        job_body = mock_batch_create.create_namespaced_job.call_args.kwargs["body"]
        cmd = job_body["spec"]["template"]["spec"]["containers"][0]["command"]
        assert "-t" in cmd
        assert cmd[cmd.index("-t") + 1] == "my-snap"

    # Negative: trigger_backup without backup_destination
    no_bkp_model = FoundationDBPlatform(id=9, name="fdb-nobkp", title="No Bkp", project_id=1)
    with pytest.raises(ValueError, match="S3 backup destination"):
        await svc.trigger_backup(no_bkp_model)

    # 3) update_backup_state
    mock_custom_patch = MagicMock()
    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("citadel.platform_service.foundationdb.service.client.CustomObjectsApi", return_value=mock_custom_patch),
    ):
        updated = await svc.update_backup_state(model, "Paused")
        assert updated["backup_state"] == "Paused"
        assert model.backup_state == "Paused"
        assert mock_custom_patch.patch_namespaced_custom_object.call_args.kwargs["body"] == {
            "spec": {"backupState": "Paused", "agentCount": 2}
        }

        stopped = await svc.update_backup_state(model, "Stopped")
        assert stopped["backup_state"] == "Stopped"
        assert model.backup_state == "Stopped"
        assert mock_custom_patch.patch_namespaced_custom_object.call_args.kwargs["body"] == {
            "spec": {"backupState": "Stopped", "agentCount": 0}
        }

    # Negative: invalid backup_state
    with pytest.raises(ValueError, match="backup_state"):
        await svc.update_backup_state(model, "Broken")

    # 4) delete_backup
    mock_batch_del = MagicMock()
    mock_batch_del.read_namespaced_job.return_value = mock_job
    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("citadel.platform_service.foundationdb.service.client.BatchV1Api", return_value=mock_batch_del),
    ):
        del_res = await svc.delete_backup(model, "fdb-prod-bkp-20261220-120000")
        assert del_res["status"] == "deleted"
        mock_batch_del.delete_namespaced_job.assert_called_once()

    # Negative: deleting continuous backup CR via delete_backup is rejected
    with pytest.raises(ValueError, match="continuous"):
        await svc.delete_backup(model, "fdb-prod-backup")

    # 5) restore_from_backup
    svc.create = AsyncMock(
        side_effect=lambda obj: setattr(obj, "id", 42) or obj
    )
    svc.deploy = AsyncMock()
    created = await svc.restore_from_backup(
        model,
        target_name="fdb-prod-rst",
        target_title="FDB Prod (Restored)",
        target_project_id=1,
        backup_name="fdb/fdb-prod-continuous",
        deploy=True,
    )
    assert created.name == "fdb-prod-rst"
    assert created.restore_source_cluster == "fdb-prod"
    assert created.restore_backup_destination == "s3://backups/fdb"
    assert created.restore_s3_storage_id == 10
    assert created.restore_backup_name == "fdb/fdb-prod-continuous"
    assert created.enable_backup is False
    svc.deploy.assert_awaited_once_with(created)


def test_foundationdb_dr_model_validation():
    """Test FoundationDB DR replica validation rules and security allow-lists."""
    # Valid replica linked to source cluster
    replica = FoundationDBPlatform.model_validate(
        {
            "name": "fdb-dr",
            "title": "FDB DR",
            "project_id": 2,
            "is_replica": True,
            "replica_source_id": 1,
            "dr_tag": "site-b_01",
            "dr_agent_count": 3,
        }
    )
    assert replica.is_replica is True
    assert replica.dr_tag == "site-b_01"
    assert replica.dr_agent_count == 3

    # Valid replica with explicit connection string override
    conn_replica = FoundationDBPlatform.model_validate(
        {
            "name": "fdb-dr-ext",
            "title": "FDB DR Ext",
            "project_id": 2,
            "is_replica": True,
            "replica_source_connection_string": "fdb:abc123@10.0.1.10:4500,10.0.1.11:4500",
        }
    )
    assert conn_replica.replica_source_connection_string == "fdb:abc123@10.0.1.10:4500,10.0.1.11:4500"

    # Negative: replica without source id or connection string
    with pytest.raises(ValidationError, match="replica_source_id"):
        FoundationDBPlatform.model_validate(
            {"name": "fdb-bad", "title": "Bad", "project_id": 2, "is_replica": True}
        )

    # Negative: self-replication
    with pytest.raises(ValidationError, match="cannot replicate from itself"):
        FoundationDBPlatform.model_validate(
            {
                "id": 7,
                "name": "fdb-self",
                "title": "Self",
                "project_id": 1,
                "is_replica": True,
                "replica_source_id": 7,
            }
        )

    # Negative: continuous backups enabled on replica
    with pytest.raises(ValidationError, match="Continuous backups must be disabled"):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bkp-rep",
                "title": "Bad",
                "project_id": 1,
                "is_replica": True,
                "replica_source_id": 1,
                "enable_backup": True,
            }
        )

    # Negative: dr_tag shell injection characters
    with pytest.raises(ValidationError, match="dr_tag"):
        FoundationDBPlatform.model_validate(
            {"name": "fdb-bad", "title": "Bad", "project_id": 1, "dr_tag": "tag;rm -rf /"}
        )

    # Negative: dr_agent_count out of bounds
    with pytest.raises(ValidationError, match="dr_agent_count"):
        FoundationDBPlatform.model_validate(
            {"name": "fdb-bad", "title": "Bad", "project_id": 1, "dr_agent_count": 9}
        )

    # Negative: connection string with shell injection / newline
    with pytest.raises(ValidationError, match="replica_source_connection_string"):
        FoundationDBPlatform.model_validate(
            {
                "name": "fdb-bad",
                "title": "Bad",
                "project_id": 1,
                "replica_source_connection_string": "fdb:id@10.0.0.1:4500$(id)",
            }
        )


def test_foundationdb_dr_fieldset_widgets_and_routes():
    """Test DR fieldset, widgets, internal fields, and custom DR routes."""
    fieldset_ids = [fs["id"] for fs in FoundationDBPlatformService.fieldsets()]
    assert "replication" in fieldset_ids

    widgets = FoundationDBPlatformService.widgets()
    assert widgets["is_replica"]["type"] == "boolean"
    assert widgets["is_replica"]["fieldset"] == "replication"
    assert widgets["replica_source_id"]["type"] == "relationship"
    assert widgets["replica_source_id"]["endpoint"] == "/api/v1/platform/foundationdb"
    assert widgets["dr_tag"]["fieldset"] == "replication"
    assert widgets["dr_agent_count"]["fieldset"] == "replication"
    assert widgets["replica_source_connection_string"]["fieldset"] == "replication"

    internal = FoundationDBPlatformService.internal_fields()
    assert "promoted_from_id" in internal
    assert "is_replica" not in internal
    assert "replica_source_id" not in internal

    route_paths = {r.path for r in foundationdb_router.routes}
    assert "/platform/foundationdb/{id}/_create-replica" in route_paths
    assert "/platform/foundationdb/{id}/_promote" in route_paths
    assert "/platform/foundationdb/{id}/_dr-resume" in route_paths
    assert "/platform/foundationdb/{id}/_replication-status" in route_paths


@pytest.mark.asyncio
async def test_foundationdb_dr_templates_replica_vs_primary_and_legacy_nulls(
    mock_service_dependencies,
):
    """Test DR secret/deployment rendering for replicas, omission for primaries, and legacy NULL safety."""
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)
    svc.resolve_image = AsyncMock(
        side_effect=lambda model, comp, default_img, default_tag, image_key="main": (
            ("test.reg/foundationdb", "7.1.99")
            if image_key == "main"
            else ("test.reg/fdb-sidecar", "7.1.99-1")
        )
    )
    svc.resolve_chart = AsyncMock(
        return_value=("https://charts.example.com", "foundationdb", "0.1.2")
    )
    svc._resolve_namespace = AsyncMock(return_value="ns-dr")
    svc.project = AsyncMock(return_value=SimpleNamespace(name="dr-proj", title="DR Proj", k8s_cluster_id=2))
    svc.kubeconfig = AsyncMock(return_value=None)

    # Primary omits DR secret & dr-agent deployment
    primary = FoundationDBPlatform(id=1, name="fdb-pri", title="Primary", project_id=1)
    pri_manifest = await svc.render_manifests(primary)
    assert "fdb-pri-dr-source-cluster" not in pri_manifest
    assert "fdb-pri-dr-agent" not in pri_manifest

    # Legacy ORM-hydrated row with NULL DR columns renders safely
    legacy = FoundationDBPlatform.model_construct(
        **{
            **primary.model_dump(),
            "is_replica": None,
            "dr_tag": None,
            "dr_agent_count": None,
            "replica_source_id": None,
            "replica_source_connection_string": None,
        }
    )
    legacy_manifest = await svc.render_manifests(legacy)
    assert "kind: Application" in legacy_manifest
    assert "chart: foundationdb" in legacy_manifest
    assert "dr-agent" not in legacy_manifest

    # Replica with explicit connection string renders Secret & dr-agent Deployment
    replica = FoundationDBPlatform(
        id=2,
        name="fdb-dr",
        title="Replica",
        project_id=2,
        is_replica=True,
        replica_source_id=1,
        dr_tag="dr-west",
        dr_agent_count=3,
        replica_source_connection_string="fdb:cluster123@10.244.1.5:4500,10.244.1.6:4500",
    )
    rep_manifest = await svc.render_manifests(replica)
    docs = [d for d in yaml.safe_load_all(rep_manifest) if isinstance(d, dict)]
    by_kind_name = {(d["kind"], d["metadata"]["name"]): d for d in docs}

    assert ("Secret", "fdb-dr-dr-source-cluster") in by_kind_name
    secret_doc = by_kind_name[("Secret", "fdb-dr-dr-source-cluster")]
    assert secret_doc["stringData"]["cluster-file"] == "fdb:cluster123@10.244.1.5:4500,10.244.1.6:4500"
    assert "foundationdb.org/fdb-cluster-name" not in secret_doc["metadata"]["labels"]
    assert secret_doc["metadata"]["labels"]["app.kubernetes.io/instance"] == "fdb-dr"

    assert ("Deployment", "fdb-dr-dr-agent") in by_kind_name
    dep_doc = by_kind_name[("Deployment", "fdb-dr-dr-agent")]
    assert dep_doc["spec"]["replicas"] == 3
    assert "foundationdb.org/fdb-cluster-name" not in dep_doc["metadata"]["labels"]
    assert "foundationdb.org/fdb-cluster-name" not in dep_doc["spec"]["selector"]["matchLabels"]
    assert "foundationdb.org/fdb-cluster-name" not in dep_doc["spec"]["template"]["metadata"]["labels"]
    assert dep_doc["metadata"]["labels"]["app.kubernetes.io/instance"] == "fdb-dr"
    assert dep_doc["metadata"]["labels"]["citadel.dataxera.com/fdb-dr-agent"] == "fdb-dr"
    assert dep_doc["spec"]["selector"]["matchLabels"]["app.kubernetes.io/instance"] == "fdb-dr"
    assert dep_doc["spec"]["selector"]["matchLabels"]["citadel.dataxera.com/fdb-dr-agent"] == "fdb-dr"
    assert dep_doc["spec"]["template"]["metadata"]["labels"]["app.kubernetes.io/instance"] == "fdb-dr"
    assert dep_doc["spec"]["template"]["metadata"]["labels"]["citadel.dataxera.com/fdb-dr-agent"] == "fdb-dr"
    container = dep_doc["spec"]["template"]["spec"]["containers"][0]
    assert container["image"] == "test.reg/foundationdb:7.1.99"
    env_map = {e["name"]: e["value"] for e in container["env"]}
    assert env_map["DR_TAG"] == "dr-west"
    assert env_map["FDB_SOURCE_CLUSTER_FILE"] == "/var/fdb-source/cluster-file"
    assert "dr-west" not in container["args"][0]  # no direct template injection into shell script
    assert "is a complete copy" in container["args"][0]

    overview = await svc.overview_spec(replica)
    assert "citadel.dataxera.com/fdb-dr-agent=fdb-dr" in overview.pod_label_selectors


def test_rewrite_connection_string_for_cross_cluster():
    """Test rewriting cluster-local DNS coordinator names to Pod IPs across Cilium ClusterMesh."""
    core_v1 = MagicMock()
    pod1 = SimpleNamespace(
        metadata=SimpleNamespace(name="fdb-src-log-1"),
        status=SimpleNamespace(pod_ip="10.244.1.11"),
    )
    pod2 = SimpleNamespace(
        metadata=SimpleNamespace(name="fdb-src-log-2"),
        status=SimpleNamespace(pod_ip="10.244.1.12"),
    )
    core_v1.list_namespaced_pod.return_value = SimpleNamespace(items=[pod1, pod2])

    raw = (
        "fdb:abc@fdb-src-log-1.fdb-src.ns-a.svc.cluster.local:4500,"
        "fdb-src-log-2.fdb-src.ns-a.svc.cluster.local:4500,"
        "10.244.1.99:4500"
    )
    rewritten = _rewrite_connection_string_for_cross_cluster(core_v1, "ns-a", raw)
    assert rewritten == "fdb:abc@10.244.1.11:4500,10.244.1.12:4500,10.244.1.99:4500"


def test_parse_fdbdr_status():
    """Test parsing fdbdr status output for synchronized, catching_up, paused, not_running, and error."""
    synced = _parse_fdbdr_status(
        "The DR on tag 'default' is running and is restorable.\nThe DR is 1.25 seconds behind."
    )
    assert synced["is_running"] is True
    assert synced["is_paused"] is False
    assert synced["restorable"] is True
    assert synced["lag_seconds"] == pytest.approx(1.25)

    paused = _parse_fdbdr_status("The DR on tag 'default' is paused.")
    assert paused["is_paused"] is True
    assert paused["is_running"] is False

    not_running = _parse_fdbdr_status("The DR on tag 'default' is not running.")
    assert not_running["not_running"] is True
    assert not_running["is_running"] is False

    errored = _parse_fdbdr_status("ERROR: Could not connect to source database.")
    assert errored["error"] == "ERROR: Could not connect to source database."

    complete_copy = _parse_fdbdr_status(
        "The DR on tag `default' is a complete copy of the primary database. Last log version is 20086783453.\n\nThe DR is 0.055858 seconds behind."
    )
    assert complete_copy["is_complete"] is True
    assert complete_copy["is_running"] is True
    assert complete_copy["restorable"] is True
    assert complete_copy["lag_seconds"] == pytest.approx(0.055858)

    differential = _parse_fdbdr_status(
        "The DR on tag `default' is a differential copy of the primary database.\nThe DR is 12.5 seconds behind."
    )
    assert differential["is_running"] is True
    assert differential["is_complete"] is False
    assert differential["lag_seconds"] == pytest.approx(12.5)


@pytest.mark.asyncio
async def test_foundationdb_poller_preserves_dr_state(mock_service_dependencies):
    """Test FoundationDBPoller preserves extra_data['dr_state'] across polls."""
    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)
    model = FoundationDBPlatform(id=2, name="fdb-dr", title="FDB DR", project_id=1)
    existing_dr = {"status": "in_progress", "run_id": 55}
    state = FoundationDBPlatformState(
        platform_id=2, active=True, status="online", extra_data={"dr_state": existing_dr}
    )

    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns-a")
    svc.platform_state = AsyncMock(return_value=state)
    svc.refresh_state_before_poll_write = AsyncMock(return_value=(state, True))

    mock_custom = MagicMock()
    mock_custom.get_namespaced_custom_object.side_effect = [
        {"status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}}},
        {
            "status": {
                "health": {"healthy": True},
                "desiredProcessGroups": 3,
                "reconciledProcessGroups": 3,
            }
        },
    ]

    with (
        patch("citadel.platform_service.foundationdb.poller.config.load_incluster_config"),
        patch("citadel.platform_service.foundationdb.poller.client.ApiClient"),
        patch("citadel.platform_service.foundationdb.poller.client.CustomObjectsApi", return_value=mock_custom),
        patch("citadel.platform_service.foundationdb.poller.client.CoreV1Api"),
    ):
        poller = FoundationDBPoller(svc, model)
        await poller.poll()

    assert state.extra_data["dr_state"] == existing_dr


@pytest.mark.asyncio
async def test_foundationdb_dr_service_methods_and_promote_action(mock_service_dependencies):
    """Test create_replica, promote action availability, trigger_backup guard, start_promote, resume_dr, and replication status."""
    request, session = mock_service_dependencies
    request.state = SimpleNamespace(user=SimpleNamespace(email="ops@example.com"))
    svc = FoundationDBPlatformService(request, session)

    primary = FoundationDBPlatform(
        id=1,
        name="fdb-primary",
        title="FDB Primary",
        project_id=10,
        enable_backup=True,
        backup_destination="s3://backups/fdb",
        s3_storage_id=3,
    )
    svc.create = AsyncMock(side_effect=lambda obj: setattr(obj, "id", 2) or obj)
    svc.deploy = AsyncMock()

    # create_replica copies topology and disables backups
    replica = await svc.create_replica(
        primary,
        target_name="fdb-dr",
        target_title="FDB DR",
        target_project_id=20,
        dr_tag="dr1",
        dr_agent_count=2,
        deploy=True,
    )
    assert replica.is_replica is True
    assert replica.replica_source_id == 1
    assert replica.enable_backup is False
    assert replica.dr_tag == "dr1"
    svc.deploy.assert_awaited_once_with(replica)

    # Negative: cannot create replica from another replica
    with pytest.raises(ValueError, match="another DR replica"):
        await svc.create_replica(replica, target_name="fdb-dr-2")

    # Negative: cannot trigger backup on DR replica
    with pytest.raises(ValueError, match="DR replica"):
        await svc.trigger_backup(replica)

    # Promote action availability
    active_state = FoundationDBPlatformState(platform_id=2, active=True, status="online", extra_data={})
    inactive_state = FoundationDBPlatformState(platform_id=2, active=False, status="offline", extra_data={})

    svc.platform_state = AsyncMock(return_value=active_state)
    assert await FoundationDBPromoteAction(replica, svc).available() is True
    assert await FoundationDBPromoteAction(primary, svc).available() is False
    svc.platform_state = AsyncMock(return_value=inactive_state)
    assert await FoundationDBPromoteAction(replica, svc).available() is False

    # start_promote creates BackgroundTaskRun and enqueues Celery task
    svc.platform_state = AsyncMock(return_value=active_state)
    session.get = AsyncMock(return_value=None)
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    mock_run = SimpleNamespace(id=101)
    with (
        patch("citadel.platform_service.foundationdb.service.create_task_run", new=AsyncMock(return_value=mock_run)),
        patch("citadel.platform_service.foundationdb.service.celery_app.send_task") as mock_send,
    ):
        dr_state = await svc.start_promote(replica)
    assert dr_state["status"] == "in_progress"
    assert dr_state["run_id"] == 101
    mock_send.assert_called_once_with(
        "citadel.tasks.foundationdb_dr_tasks.execute_foundationdb_dr_task",
        args=[2],
    )

    # resume_dr resets failed steps to pending and re-enqueues task
    active_state.extra_data["dr_state"]["status"] = "error"
    active_state.extra_data["dr_state"]["steps"][1]["status"] = "failed"
    with (
        patch("citadel.platform_service.foundationdb.service.sync_task_run", new=AsyncMock()),
        patch("citadel.platform_service.foundationdb.service.celery_app.send_task") as mock_send_resume,
    ):
        resumed = await svc.resume_dr(replica)
    assert resumed["status"] == "in_progress"
    assert resumed["steps"][1]["status"] == "pending"
    mock_send_resume.assert_called_once()

    # get_replication_status returns normalized synchronized status
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns-dr")
    svc.get = AsyncMock(return_value=primary)
    svc._is_cross_cluster_pair = AsyncMock(return_value=True)
    mock_dep = SimpleNamespace(
        status=SimpleNamespace(ready_replicas=2),
        spec=SimpleNamespace(replicas=2),
    )
    mock_apps = MagicMock()
    mock_apps.read_namespaced_deployment.return_value = mock_dep
    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("citadel.platform_service.foundationdb.service.client.CustomObjectsApi"),
        patch("citadel.platform_service.foundationdb.service.client.AppsV1Api", return_value=mock_apps),
        patch("citadel.platform_service.foundationdb.service.client.CoreV1Api"),
        patch(
            "citadel.platform_service.foundationdb.service._inspect_fdb_cluster_cr",
            side_effect=[
                {"healthy": True, "reconciled_process_groups": 10, "desired_process_groups": 10},
                {"healthy": True, "reconciled_process_groups": 10, "desired_process_groups": 10},
            ],
        ),
        patch(
            "citadel.platform_service.foundationdb.service._exec_in_dr_agent_pod",
            return_value="The DR on tag 'dr1' is running and is restorable.\nThe DR is 1.5 seconds behind.",
        ),
    ):
        rep_status = await svc.get_replication_status(replica)

    assert rep_status["sync_state"] == "synchronized"
    assert rep_status["lag_seconds"] == pytest.approx(1.5)
    assert rep_status["is_cross_cluster"] is True
    assert rep_status["dr_agents_ready"] == 2
    assert rep_status["dr_agents_desired"] == 2
    assert rep_status["source"]["healthy"] is True


@pytest.mark.asyncio
async def test_parse_fdb_doris_instances_and_check_exists(mock_service_dependencies):
    """Test parsing fdbcli instance keys and locked/missing states for Doris pre-flight checks."""
    multi = (
        "Range limited to 100 keys\n"
        r"`\x01\x10instance\x00\x01\x101778483962\x00\x01' is `\x0a\x00'" + "\n"
        r"`\x01\x10instance\x00\x01\x101459009266\x00\x01' is `\x0a\x00'" + "\n"
    )
    parsed = _parse_fdb_doris_instances(multi)
    assert parsed["locked"] is False
    assert parsed["instances"] == ["1778483962", "1459009266"]

    locked = _parse_fdb_doris_instances("The database is available.\n\nERROR: Database is locked (1038)\n")
    assert locked["locked"] is True
    assert locked["instances"] == []

    empty = _parse_fdb_doris_instances("Range limited to 100 keys\n")
    assert empty["locked"] is False
    assert empty["instances"] == []

    request, session = mock_service_dependencies
    svc = FoundationDBPlatformService(request, session)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns-a")
    model = FoundationDBPlatform(id=5, name="fdb-dr", title="FDB DR", project_id=1)

    pod = MagicMock()
    pod.metadata.name = "fdb-dr-cluster-controller-1"
    pod.status.phase = "Running"
    pod.status.container_statuses = [MagicMock(ready=True)]
    mock_core = MagicMock()
    mock_core.list_namespaced_pod.return_value = MagicMock(items=[pod])

    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("citadel.platform_service.foundationdb.service.client.CoreV1Api", return_value=mock_core),
        patch("citadel.platform_service.foundationdb.service.k8s_stream", return_value=multi),
    ):
        found = await svc.check_doris_instance_exists(model, "1778483962")
        missing = await svc.check_doris_instance_exists(model, "9999999999")

    assert found["available"] is True
    assert found["locked"] is False
    assert found["exists"] is True
    assert missing["available"] is True
    assert missing["exists"] is False


@pytest.mark.asyncio
async def test_list_dependent_doris_and_promote_repoint_flag(mock_service_dependencies):
    """Test dependent Doris discovery, route registration, and repoint_dependents flag in start_promote."""
    request, session = mock_service_dependencies
    request.state = SimpleNamespace(user=SimpleNamespace(email="ops@example.com"))
    svc = FoundationDBPlatformService(request, session)

    route_paths = {route.path for route in foundationdb_router.routes}
    assert "/platform/foundationdb/{id}/_doris-dependents" in route_paths

    replica = FoundationDBPlatform(
        id=5,
        name="fdb-dr",
        title="FDB DR",
        project_id=2,
        is_replica=True,
        replica_source_id=2,
    )
    doris_online = DorisDisaggregatedPlatform(
        id=15,
        name="doris-1",
        title="Doris 1",
        project_id=1,
        platform_fdb_id=2,
        s3_storage_id=1,
        s3_location="s3://b/d1",
        cloud_instance_id="1778483962",
    )
    doris_decomm = DorisDisaggregatedPlatform(
        id=16,
        name="doris-2",
        title="Doris 2",
        project_id=1,
        platform_fdb_id=2,
        s3_storage_id=1,
        s3_location="s3://b/d2",
    )
    st_online = DorisDisaggregatedPlatformState(platform_id=15, active=True, status="online")
    st_decomm = DorisDisaggregatedPlatformState(platform_id=16, active=True, status="decommissioning")

    mock_exec = MagicMock()
    mock_exec.all.return_value = [(doris_online, st_online), (doris_decomm, st_decomm)]
    session.exec = AsyncMock(return_value=mock_exec)

    p1 = SimpleNamespace(id=1, k8s_cluster_id=10)
    p2 = SimpleNamespace(id=2, k8s_cluster_id=20)
    session.get = AsyncMock(side_effect=lambda cls, pk: p1 if pk == 1 else p2)

    deps = await svc.list_dependent_doris(replica)
    assert len(deps) == 1
    assert deps[0]["id"] == 15
    assert deps[0]["name"] == "doris-1"
    assert deps[0]["cloud_instance_id"] == "1778483962"
    assert deps[0]["same_k8s_cluster"] is False

    # start_promote stores repoint_dependents=False in dr_state context
    active_state = FoundationDBPlatformState(platform_id=5, active=True, status="online", extra_data={})
    svc.platform_state = AsyncMock(return_value=active_state)
    session.get = AsyncMock(return_value=None)
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    mock_run = SimpleNamespace(id=202)
    with (
        patch("citadel.platform_service.foundationdb.service.create_task_run", new=AsyncMock(return_value=mock_run)),
        patch("citadel.platform_service.foundationdb.service.celery_app.send_task"),
    ):
        dr_state = await svc.start_promote(replica, repoint_dependents=False)
    assert dr_state["context"]["repoint_dependents"] is False
    assert dr_state["context"]["repointed_doris"] == []
    assert any(s["key"] == "repoint_dependent_doris" for s in dr_state["steps"])
