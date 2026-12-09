# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from fastapi.testclient import TestClient
from citadel.app import app
from citadel.platform_service.airflow.service import AirflowPlatformService
from citadel.platform_service.airflow.model import AirflowPlatform
from citadel.crypto import encrypt_password, decrypt_password


def test_airflow_platform_crud(client: TestClient, test_project):
    # 1. Update Project with K8s info
    project_update = {
        "name": test_project["name"],
        "title": test_project["title"],
        "description": test_project["description"],
        "k8s_cluster_id": test_project["k8s_cluster_id"],
        "k8s_cluster_type": "remote",
        "k8s_cluster_kubeconfig": 'apiVersion: v1\nkind: Config\nclusters: []\ncontexts: []\ncurrent-context: ""\nusers: []',
    }
    resp = client.put(
        f"/api/v1/projects/{test_project['id']}",
        json=project_update,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()

    # 1.1 Create pgsql platform (dependency for Airflow)
    pgsql_data = {
        "name": "airflow-db",
        "title": "Airflow PG DB",
        "project_id": test_project["id"],
    }
    resp = client.post(
        "/api/v1/platform/pgsql",
        json=pgsql_data,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()
    pgsql_id = resp.json()["data"]["id"]

    # 1.2 Create SSH Key
    ssh_data = {
        "name": "airflow-ssh",
        "title": "Airflow SSH",
        "project_id": test_project["id"],
        "algorithm": "rsa",
        "key_size": 4096,
    }
    resp = client.post(
        "/api/v1/ssh_keys",
        json=ssh_data,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()

    # 1.3 Create Git repository with SSH
    git_data = {
        "name": "dags-repo",
        "title": "DAGs Repo",
        "project_id": test_project["id"],
        "url": "git@github.com:myorg/dags.git",
        "ssh_key_id": resp.json()["data"]["id"],
    }
    resp = client.post(
        "/api/v1/git_repos",
        json=git_data,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()
    git_repo_id = resp.json()["data"]["id"]

    # 2. Create Airflow Platform referencing the Git Repo
    airflow_data = {
        "name": "my-airflow",
        "title": "My Airflow",
        "project_id": test_project["id"],
        "platform_pgsql_id": pgsql_id,
        "dags_git_sync_enabled": True,
        "git_repo_id": git_repo_id,
    }
    resp = client.post(
        "/api/v1/platform/airflow",
        json=airflow_data,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()
    airflow_id = resp.json()["data"]["id"]
    assert resp.json()["data"]["git_repo_id"] == git_repo_id

    # 3. Read
    resp = client.get(
        f"/api/v1/platform/airflow/{airflow_id}",
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()
    assert resp.json()["data"]["git_repo_id"] == git_repo_id
    assert resp.json()["data"]["redis_password"] == "__REDACTED__"

    # 4. Update
    update_data = {
        "name": "my-airflow",
        "title": "My Airflow Updated",
        "project_id": test_project["id"],
        "platform_pgsql_id": pgsql_id,
        "dags_git_sync_enabled": True,
        "git_repo_id": git_repo_id,
        "dags_git_branch": "develop",
    }
    resp = client.put(
        f"/api/v1/platform/airflow/{airflow_id}",
        json=update_data,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()
    assert resp.json()["data"]["title"] == "My Airflow Updated"
    assert resp.json()["data"]["dags_git_branch"] == "develop"

    # 5. Delete
    resp = client.delete(
        f"/api/v1/platform/airflow/{airflow_id}",
        headers={
            "X-Project-Id": str(test_project["id"]),
            "X-RESOURCE-NAME": "my-airflow",
        },
    )
    resp.raise_for_status()


def test_airflow_platform_git_repo_validation(client: TestClient, test_project):
    # 1. Update Project with K8s info
    project_update = {
        "name": test_project["name"],
        "title": test_project["title"],
        "description": test_project["description"],
        "k8s_cluster_id": test_project["k8s_cluster_id"],
        "k8s_cluster_type": "remote",
        "k8s_cluster_kubeconfig": 'apiVersion: v1\nkind: Config\nclusters: []\ncontexts: []\ncurrent-context: ""\nusers: []',
    }
    resp = client.put(
        f"/api/v1/projects/{test_project['id']}",
        json=project_update,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()

    # Create project 2 programmatically
    proj2_data = {
        "name": "project-2",
        "title": "Project 2",
        "description": "Another test project",
        "k8s_cluster_id": test_project["k8s_cluster_id"],
        "ingress_domain": "proj2.example.com",
    }
    resp = client.post("/api/v1/projects", json=proj2_data)
    resp.raise_for_status()
    project_2 = resp.json()["data"]

    # 1.1 Setup PG DB in project 1
    pgsql_data = {
        "name": "airflow-db-val",
        "title": "Airflow PG DB Validation",
        "project_id": test_project["id"],
    }
    resp = client.post(
        "/api/v1/platform/pgsql",
        json=pgsql_data,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()
    pgsql_id = resp.json()["data"]["id"]

    # 2. Setup global GitRepo
    git_data = {
        "name": "dags-repo-global",
        "title": "DAGs Repo Global",
        "url": "https://github.com/myorg/dags.git",
        "username": "user",
        "password": "pwd",
    }
    resp = client.post(
        "/api/v1/git_repos",
        json=git_data,
    )
    resp.raise_for_status()
    global_git_repo_id = resp.json()["data"]["id"]

    # 3. Create Airflow in project 1 referencing global GitRepo
    airflow_data = {
        "name": "my-airflow-global-git",
        "title": "My Airflow Global Git",
        "project_id": test_project["id"],
        "platform_pgsql_id": pgsql_id,
        "dags_git_sync_enabled": True,
        "git_repo_id": global_git_repo_id,
    }
    resp = client.post(
        "/api/v1/platform/airflow",
        json=airflow_data,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["git_repo_id"] == global_git_repo_id


@pytest.mark.asyncio
async def test_airflow_template_vars_git_sync(client: TestClient, test_project):
    # Mock services/DB calls for template_vars test
    from citadel.platform_service.airflow.service import AirflowPlatformService
    from citadel.service.git_repo.model import GitRepo
    from citadel.service.ssh_key.model import SSHKey
    from citadel.platform_service.pgsql.model import PgSqlPlatform, PgSqlPlatformState
    from citadel.service.project.model import Project

    mock_request = MagicMock()
    mock_request.headers = {"X-Project-Id": str(test_project["id"])}
    mock_session = AsyncMock()
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_exec_result.first.return_value = None
    mock_session.exec = AsyncMock(return_value=mock_exec_result)

    # Create mock pgsql service, pgsql platform, pgsql state, project
    mock_pgsql = PgSqlPlatform(id=1, name="my-pgsql", project_id=test_project["id"])
    mock_pgsql_state = PgSqlPlatformState(
        platform_id=1,
        active=True,
        db_user="app",
        db_name="app",
        db_pass=encrypt_password("secret_pass"),
        extra_data={"pgbouncer_host": "pgbouncer-host"},
    )
    mock_project = Project(id=test_project["id"], name="test-proj", ingress_domain="test.domain")

    # Mock services
    svc = AirflowPlatformService(mock_request, mock_session)
    svc._resolve_namespace = AsyncMock(return_value="airflow-ns")
    svc.project = AsyncMock(return_value=mock_project)

    # Mock foreign key resolution dependencies
    mock_pgsql_svc = MagicMock()
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql)
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)

    # Inject mock service getters
    from citadel.platform_service.pgsql.service import PgSqlPlatformService
    from citadel.service.git_repo.service import GitRepoService
    from citadel.service.ssh_key.service import SSHKeyService

    # Setup Airflow model
    airflow_model = AirflowPlatform(
        name="test-airflow",
        title="Test Airflow",
        project_id=test_project["id"],
        platform_pgsql_id=1,
        dags_git_sync_enabled=True,
        git_repo_id=10,
        dags_git_branch="main",
        dags_git_subpath="dags",
    )

    # 1. Test Git Repo with Username/Password
    mock_git_repo = GitRepo(
        id=10,
        name="my-http-repo",
        project_id=test_project["id"],
        url="https://github.com/org/repo.git",
        username="git-username",
        password=encrypt_password("git-token"),
    )
    mock_git_svc = MagicMock()
    mock_git_svc.get = AsyncMock(return_value=mock_git_repo)

    async def get_service_mock(req, sess):
        if req == mock_request and sess == mock_session:
            return mock_pgsql_svc
        return MagicMock()

    async def get_service_git_mock(req, sess):
        return mock_git_svc

    with patch.object(PgSqlPlatformService, "get_service", new=get_service_mock), \
         patch.object(GitRepoService, "get_service", new=get_service_git_mock):
        vars_res = await svc.template_vars(airflow_model)
        assert vars_res["dags_git_sync_enabled"] is True
        assert vars_res["dags_git_repo"] == "https://github.com/org/repo.git"
        assert vars_res["git_repo"]["username"] == "git-username"
        assert vars_res["git_repo"]["password"] == "git-token"
        assert vars_res["ssh_key"] is None

    # 2. Test Git Repo with SSH Key
    mock_git_repo_ssh = GitRepo(
        id=10,
        name="my-ssh-repo",
        project_id=test_project["id"],
        url="git@github.com:org/repo.git",
        ssh_key_id=20,
    )
    mock_git_svc.get = AsyncMock(return_value=mock_git_repo_ssh)

    mock_ssh_key = SSHKey(
        id=20,
        name="my-key",
        project_id=test_project["id"],
        private_key=encrypt_password("ssh-private-key-data"),
        public_key="ssh-rsa-pubkey",
    )
    mock_ssh_svc = MagicMock()
    mock_ssh_svc.get = AsyncMock(return_value=mock_ssh_key)

    async def get_service_ssh_mock(req, sess):
        return mock_ssh_svc

    with patch.object(PgSqlPlatformService, "get_service", new=get_service_mock), \
         patch.object(GitRepoService, "get_service", new=get_service_git_mock), \
         patch.object(SSHKeyService, "get_service", new=get_service_ssh_mock):
        vars_res = await svc.template_vars(airflow_model)
        assert vars_res["dags_git_sync_enabled"] is True
        assert vars_res["dags_git_repo"] == "git@github.com:org/repo.git"
        assert vars_res["ssh_key"]["private_key"] == "ssh-private-key-data"
        assert vars_res["ssh_key"]["public_key"] == "ssh-rsa-pubkey"


def test_airflow_no_oidc_fields():
    """Test that Airflow platform model, schema, widgets, and fields have no OIDC references."""
    schema = AirflowPlatformService.schema_class()
    assert "oidc_enabled" not in schema.model_fields
    assert "oidc_client_secret" not in schema.model_fields
    assert "oidc_enabled" not in AirflowPlatform.model_fields
    assert "oidc_client_secret" not in AirflowPlatform.model_fields
    assert "oidc_client_secret" not in AirflowPlatformService.redacted_fields()
    assert "oidc_client_secret" not in AirflowPlatformService.internal_fields()
    assert "oidc_enabled" not in AirflowPlatformService.widgets()


@pytest.mark.asyncio
async def test_airflow_load_examples(test_project):
    """Test that load_examples field is rendered correctly in Airflow templates"""
    from citadel.platform_service.airflow.service import AirflowPlatformService
    from citadel.platform_service.airflow.model import AirflowPlatform
    from citadel.platform_service.pgsql.model import PgSqlPlatform, PgSqlPlatformState
    from citadel.service.project.model import Project

    mock_request = MagicMock()
    mock_request.headers = {"X-Project-Id": str(test_project["id"])}
    mock_session = AsyncMock()
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_exec_result.first.return_value = None
    mock_session.exec = AsyncMock(return_value=mock_exec_result)

    mock_pgsql = PgSqlPlatform(id=1, name="my-pgsql", project_id=test_project["id"])
    mock_pgsql_state = PgSqlPlatformState(
        platform_id=1,
        active=True,
        db_user="app",
        db_name="app",
        db_pass=encrypt_password("secret_pass"),
        extra_data={"pgbouncer_host": "pgbouncer-host"},
    )
    mock_project = Project(id=test_project["id"], name="test-proj", ingress_domain="test.domain")

    svc = AirflowPlatformService(mock_request, mock_session)
    svc._resolve_namespace = AsyncMock(return_value="airflow-ns")
    svc.project = AsyncMock(return_value=mock_project)

    mock_pgsql_svc = MagicMock()
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql)
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)

    from citadel.platform_service.pgsql.service import PgSqlPlatformService

    async def get_service_mock(req, sess):
        return mock_pgsql_svc

    # 1. Test load_examples is True
    airflow_model_true = AirflowPlatform(
        name="test-airflow",
        title="Test Airflow",
        project_id=test_project["id"],
        platform_pgsql_id=1,
        load_examples=True,
    )
    with patch.object(PgSqlPlatformService, "get_service", new=get_service_mock):
        manifests = await svc.render_manifests(airflow_model_true)
        assert "AIRFLOW__CORE__LOAD_EXAMPLES" in manifests
        assert "value: \"True\"" in manifests

    # 2. Test load_examples is False
    airflow_model_false = AirflowPlatform(
        name="test-airflow",
        title="Test Airflow",
        project_id=test_project["id"],
        platform_pgsql_id=1,
        load_examples=False,
    )
    with patch.object(PgSqlPlatformService, "get_service", new=get_service_mock):
        manifests = await svc.render_manifests(airflow_model_false)
        assert "AIRFLOW__CORE__LOAD_EXAMPLES" in manifests
        assert "value: \"False\"" in manifests


def test_airflow_widgets():
    """Test that Airflow widgets are correctly configured, particularly foreign key relationships."""
    widgets = AirflowPlatformService.widgets()
    assert "git_repo_id" in widgets
    assert widgets["git_repo_id"]["type"] == "relationship"
    assert widgets["git_repo_id"]["endpoint"] == "/api/v1/git_repos"
    assert widgets["git_repo_id"]["field"] == "id"
    assert "oidc_enabled" not in widgets
    assert "redis_password" not in widgets
    assert "redis_enabled" not in widgets


def test_airflow_redis_always_enabled_in_model():
    """Test that redis_enabled is removed from AirflowPlatform as Redis is always deployed."""
    assert "redis_enabled" not in AirflowPlatform.model_fields


def test_airflow_redis_password_field_configuration():
    """Test that redis_password is registered as an internal, encrypted, redacted field."""
    assert "redis_password" in AirflowPlatform.model_fields
    assert "redis_password" in AirflowPlatformService.internal_fields()
    assert "redis_password" in AirflowPlatformService.redacted_fields()


@pytest.mark.asyncio
async def test_airflow_redis_password_persistence_in_template_vars(test_project):
    """Test that redis_password remains consistent across template_vars invocations."""
    from citadel.platform_service.pgsql.model import PgSqlPlatform, PgSqlPlatformState
    from citadel.platform_service.pgsql.service import PgSqlPlatformService
    from citadel.service.project.model import Project

    mock_request = MagicMock()
    mock_request.headers = {"X-Project-Id": str(test_project["id"])}
    mock_session = AsyncMock()

    mock_project = Project(
        id=test_project["id"],
        name="test-project",
        title="Test Project",
        k8s_cluster_id=test_project["k8s_cluster_id"],
        ingress_domain="apps.example.com",
    )
    mock_pgsql = PgSqlPlatform(id=1, name="my-pgsql", project_id=test_project["id"])
    mock_pgsql_state = PgSqlPlatformState(
        platform_id=1,
        active=True,
        db_user="app",
        db_name="app",
        db_pass=encrypt_password("secret_pass"),
    )

    svc = AirflowPlatformService(mock_request, mock_session)
    svc.project = AsyncMock(return_value=mock_project)
    svc._resolve_namespace = AsyncMock(return_value="test-project")

    mock_pgsql_svc = MagicMock()
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql)
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="test-project")

    async def get_service_mock(req, sess):
        return mock_pgsql_svc

    fixed_pass = "my-stable-redis-pwd-12345"
    airflow_model = AirflowPlatform(
        name="test-airflow-redis",
        title="Test Airflow Redis",
        project_id=test_project["id"],
        platform_pgsql_id=1,
        redis_password=encrypt_password(fixed_pass),
    )

    with patch.object(PgSqlPlatformService, "get_service", new=get_service_mock):
        vars1 = await svc.template_vars(airflow_model)
        vars2 = await svc.template_vars(airflow_model)
        assert vars1["redis_password"] == fixed_pass
        assert vars2["redis_password"] == fixed_pass
        assert vars1["redis_password"] == vars2["redis_password"]


@pytest.mark.asyncio
async def test_airflow_images_resolved_and_rendered(test_stack_session):
    """Test that Airflow resolves and renders main, redis, statsd_exporter, and git_sync images from test_stack."""
    from citadel.platform_service.pgsql.service import PgSqlPlatformService

    req = MagicMock()
    svc = AirflowPlatformService(req, test_stack_session)
    svc._resolve_namespace = AsyncMock(return_value="ns")
    mock_project = MagicMock()
    mock_project.name = "myproject"
    mock_project.ingress_domain = None
    mock_project.ldap_config_id = None
    mock_project.k8s_cluster_id = 1
    svc.project = AsyncMock(return_value=mock_project)

    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "test-pg"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)

    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "app"
    mock_pgsql_state.db_name = "app"
    mock_pgsql_state.db_pass = "pass"
    mock_pgsql_state.extra_data = {"pgbouncer_host": "test-pg-pooler.ns.svc.cluster.local"}
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="ns")

    async def get_service_mock(req, sess):
        return mock_pgsql_svc

    airflow_model = AirflowPlatform(
        name="test-airflow-imgs",
        title="Test Airflow Images",
        project_id=1,
        platform_pgsql_id=1,
        redis_password=encrypt_password("redis-pwd"),
    )

    with patch.object(PgSqlPlatformService, "get_service", new=get_service_mock):
        manifest = await svc.render_manifests(airflow_model)

    assert 'repository: "test.registry/citadel/airflow"' in manifest
    assert 'tag: "3.99.0"' in manifest
    assert 'repository: "test.registry/redis"' in manifest
    assert 'tag: "7.99-bookworm"' in manifest
    assert 'repository: "test.registry/prometheus/statsd-exporter"' in manifest
    assert 'tag: "v0.99.0"' in manifest
    assert 'repository: "test.registry/git-sync/git-sync"' in manifest
    assert 'tag: "v4.99.0"' in manifest
    assert "passwordSecretName: test-airflow-imgs-redis-password" in manifest
    assert "name: test-airflow-imgs-redis-password" in manifest
    assert "name: test-airflow-imgs-broker-url" in manifest
    assert "ignoreDifferences:" in manifest
    assert "/status" in manifest


@pytest.mark.asyncio
async def test_airflow_poller_pod_stats():
    """Test AirflowPoller reports pod statistics for core pod types (API, Scheduler, Worker)."""
    from citadel.platform_service.airflow.model import AirflowPlatformState
    from citadel.platform_service.airflow.poller import AirflowPoller

    req = MagicMock()
    session = MagicMock()
    session.add = MagicMock()
    session.flush = AsyncMock()

    svc = AirflowPlatformService(req, session)
    model = AirflowPlatform(
        id=1,
        name="my-airflow",
        title="My Airflow",
        project_id=1,
        platform_pgsql_id=1,
        admin_password=encrypt_password("secret123"),
    )
    state = AirflowPlatformState(platform_id=1, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="test-ns")
    svc.project = AsyncMock(return_value=MagicMock(ingress_domain="apps.example.com"))

    def _make_pod(name: str, phase: str = "Running", ready: bool = True):
        pod = MagicMock()
        pod.metadata.name = name
        pod.status.phase = phase
        cs = MagicMock()
        cs.ready = ready
        pod.status.container_statuses = [cs]
        return pod

    mock_pods = MagicMock()
    mock_pods.items = [
        _make_pod("my-airflow-api-server-abc123", "Running", True),
        _make_pod("my-airflow-scheduler-def456", "Running", True),
        _make_pod("my-airflow-worker-0", "Running", True),
        _make_pod("my-airflow-worker-1", "Pending", False),
        _make_pod("my-airflow-redis-0", "Running", True),
        _make_pod("my-airflow-statsd-xyz", "Running", True),
    ]

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "status": {
            "sync": {"status": "Synced"},
            "health": {"status": "Healthy"},
        }
    }

    mock_core_v1 = MagicMock()
    mock_core_v1.list_namespaced_pod.return_value = mock_pods
    mock_core_v1.list_namespaced_service.return_value = MagicMock(items=[])
    mock_core_v1.list_node.return_value = MagicMock(items=[])

    with (
        patch("citadel.platform_service.airflow.poller.config.load_incluster_config"),
        patch("citadel.platform_service.airflow.poller.client.ApiClient"),
        patch("citadel.platform_service.airflow.poller.client.CustomObjectsApi", return_value=mock_custom_api),
        patch("citadel.platform_service.airflow.poller.client.CoreV1Api", return_value=mock_core_v1),
    ):
        poller = AirflowPoller(svc, model)
        await poller.poll()

        mock_core_v1.list_namespaced_pod.assert_called_once_with(
            namespace="test-ns",
            label_selector="release=my-airflow",
        )
        assert state.status == "pending"
        assert state.message == "Sync: Synced, Health: Healthy | Pods: API 1/1, Scheduler 1/1, Worker 1/2"

        # When all core pods are running and ready, status becomes online
        mock_pods.items[3] = _make_pod("my-airflow-worker-1", "Running", True)
        await poller.poll()
        assert state.status == "online"
        assert state.message == "Sync: Synced, Health: Healthy | Pods: API 1/1, Scheduler 1/1, Worker 2/2"

        # When 0/0 pods exist for a core component, status is pending
        mock_pods.items = []
        await poller.poll()
        assert state.status == "pending"
        assert state.message == "Sync: Synced, Health: Healthy | Pods: API 0/0, Scheduler 0/0, Worker 0/0"


def test_airflow_auth_role_mapping_widget_config():
    """Test that auth_role_mapping widget uses Username as entity_label."""
    widgets = AirflowPlatformService.widgets()
    auth_widget = widgets["auth_role_mapping"]
    assert auth_widget["type"] == "auth-role-mapping"
    assert auth_widget["entity_label"] == "Username"
    assert auth_widget["roles"] == ["Admin", "User", "Op", "Viewer", "Public"]


@pytest.mark.asyncio
async def test_airflow_auth_role_mapping_case_insensitive_merge():
    """Test that auth_role_mapping usernames are normalized to lowercase and merged case-insensitively."""
    from citadel.platform_service.airflow.model import AirflowRoleMapping
    from citadel.service.ldap_config.model import LdapConfig
    import yaml

    request = MagicMock()
    session = MagicMock()
    svc = AirflowPlatformService(request, session)

    model = AirflowPlatform(
        name="my-airflow",
        title="My Airflow",
        project_id=1,
        platform_pgsql_id=10,
        auth_role_mapping=[
            AirflowRoleMapping(entity="JDoe", role="Admin"),
            AirflowRoleMapping(entity="jdoe", role="Op"),
            AirflowRoleMapping(entity="Alice", role="Viewer"),
        ],
    )

    svc._resolve_namespace = AsyncMock(return_value="airflow-ns")
    svc.resolve_image = AsyncMock(return_value=("img", "tag"))
    svc.project = AsyncMock(return_value=MagicMock(ldap_config_id=5, ingress_domain=None))

    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock(active=True, db_user="app", db_pass="pass", db_name="app", extra_data={})
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="airflow-ns")

    mock_ldap_svc = MagicMock()
    mock_ldap_svc.get = AsyncMock(
        return_value=LdapConfig(
            id=5,
            name="test-ldap",
            server_url="ldap://ldap:389",
            user_search_base="ou=users,dc=world",
            user_search_filter="(uid={0})",
            bind_dn="cn=admin,dc=world",
            bind_password="pass",
            username_attr="uid",
        )
    )

    with (
        patch("citadel.platform_service.airflow.service.PgSqlPlatformService.get_service", new=AsyncMock(return_value=mock_pgsql_svc)),
        patch("citadel.platform_service.airflow.service.LdapConfigService.get_service", new=AsyncMock(return_value=mock_ldap_svc)),
    ):
        vars = await svc.template_vars(model)
        assert vars["auth_role_mapping"] == {"jdoe": ["Admin", "Op"], "alice": ["Viewer"]}

        manifest = await svc.render_manifests(model)
        docs = [d for d in yaml.safe_load_all(manifest) if d is not None]
        app_doc = next(d for d in docs if d["kind"] == "Application")
        values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])

        api_server_cfg = values["apiServer"]["apiServerConfig"]
        assert "CITADEL_USER_ROLE_MAPPING" in api_server_cfg
        assert '"jdoe": ["Admin", "Op"]' in api_server_cfg
        assert '"alice": ["Viewer"]' in api_server_cfg
        assert "SECURITY_MANAGER_CLASS = CustomSecurityManager" in api_server_cfg
        assert "username.lower()" in api_server_cfg
        assert "self.get_session.commit()" in api_server_cfg
        assert "self.session.commit()" not in api_server_cfg
        assert "AUTH_LDAP_USE_TLS = True" not in api_server_cfg
        assert "AUTH_LDAP_ALLOW_SELF_SIGNED = False" in api_server_cfg
        assert "AIRFLOW__AUTH_ROLE_MAPPING__" not in values["extraEnv"]


@pytest.mark.asyncio
async def test_airflow_ldap_anonymous_bind_and_self_signed():
    """Test that Airflow LDAP config omits None bind_dn/bind_password and sets AUTH_LDAP_ALLOW_SELF_SIGNED when verify_ssl=False."""
    from citadel.service.ldap_config.model import LdapConfig
    import yaml

    request = MagicMock()
    session = MagicMock()
    svc = AirflowPlatformService(request, session)

    model = AirflowPlatform(
        name="my-airflow",
        title="My Airflow",
        project_id=1,
        platform_pgsql_id=10,
    )

    svc._resolve_namespace = AsyncMock(return_value="airflow-ns")
    svc.resolve_image = AsyncMock(return_value=("img", "tag"))
    svc.project = AsyncMock(return_value=MagicMock(ldap_config_id=5, ingress_domain=None))

    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock(active=True, db_user="app", db_pass="pass", db_name="app", extra_data={})
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="airflow-ns")

    mock_ldap_svc = MagicMock()
    mock_ldap_svc.get = AsyncMock(
        return_value=LdapConfig(
            id=5,
            name="test-ldap",
            server_url="ldaps://ldap:636",
            user_search_base="ou=users,dc=world",
            user_search_filter="(uid={0})",
            bind_dn=None,
            bind_password=None,
            username_attr="uid",
            verify_ssl=False,
        )
    )

    with (
        patch("citadel.platform_service.airflow.service.PgSqlPlatformService.get_service", new=AsyncMock(return_value=mock_pgsql_svc)),
        patch("citadel.platform_service.airflow.service.LdapConfigService.get_service", new=AsyncMock(return_value=mock_ldap_svc)),
    ):
        manifest = await svc.render_manifests(model)
        docs = [d for d in yaml.safe_load_all(manifest) if d is not None]
        app_doc = next(d for d in docs if d["kind"] == "Application")
        values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])

        api_server_cfg = values["apiServer"]["apiServerConfig"]
        assert "AUTH_LDAP_BIND_USER" not in api_server_cfg
        assert "AUTH_LDAP_BIND_PASSWORD" not in api_server_cfg
        assert "AUTH_LDAP_ALLOW_SELF_SIGNED = True" in api_server_cfg
        assert "AUTH_LDAP_USE_TLS = True" not in api_server_cfg


def test_airflow_default_fernet_key_is_valid():
    """Test that AirflowPlatform generates a valid padded Fernet key by default."""
    from cryptography.fernet import Fernet

    model = AirflowPlatform(
        name="my-airflow",
        title="My Airflow",
        project_id=1,
        platform_pgsql_id=10,
    )
    # Must not raise ValueError / binascii.Error
    Fernet(model.fernet_key.encode("utf-8"))


@pytest.mark.asyncio
async def test_airflow_smtp_config_starttls_with_credentials(monkeypatch):
    """Test that project SMTP config (STARTTLS with credentials) is rendered into Airflow Secret and extraEnv."""
    import json
    import yaml
    from citadel.config import settings
    from citadel.crypto import generate_fernet_key
    from citadel.service.smtp_config.model import SmtpConfig

    monkeypatch.setattr(settings, "fernet_key", generate_fernet_key())

    request = MagicMock()
    session = MagicMock()
    svc = AirflowPlatformService(request, session)

    model = AirflowPlatform(
        name="my-airflow",
        title="My Airflow",
        project_id=1,
        platform_pgsql_id=10,
    )

    svc._resolve_namespace = AsyncMock(return_value="airflow-ns")
    svc.resolve_image = AsyncMock(return_value=("img", "tag"))
    svc.project = AsyncMock(
        return_value=MagicMock(ldap_config_id=None, smtp_config_id=7, ingress_domain=None)
    )

    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock(
        active=True, db_user="app", db_pass="pass", db_name="app", extra_data={}
    )
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="airflow-ns")

    mock_smtp_svc = MagicMock()
    mock_smtp_svc.get = AsyncMock(
        return_value=SmtpConfig(
            id=7,
            name="proj-smtp",
            title="Project SMTP",
            host="smtp.example.com",
            port=587,
            username="mailer@example.com",
            password=encrypt_password("s3cr3t-pass"),
            from_email="noreply@example.com",
            from_name="Citadel Airflow",
            encryption="starttls",
            verify_ssl=True,
        )
    )

    with (
        patch(
            "citadel.platform_service.airflow.service.PgSqlPlatformService.get_service",
            new=AsyncMock(return_value=mock_pgsql_svc),
        ),
        patch(
            "citadel.platform_service.airflow.service.SmtpConfigService.get_service",
            new=AsyncMock(return_value=mock_smtp_svc),
        ),
    ):
        manifest = await svc.render_manifests(model)
        docs = [d for d in yaml.safe_load_all(manifest) if d is not None]

        smtp_secret = next(
            d for d in docs if d["kind"] == "Secret" and d["metadata"]["name"] == "my-airflow-smtp"
        )
        assert smtp_secret["metadata"]["namespace"] == "airflow-ns"
        assert smtp_secret["stringData"]["SMTP_USER"] == "mailer@example.com"
        assert smtp_secret["stringData"]["SMTP_PASSWORD"] == "s3cr3t-pass"

        conn = json.loads(smtp_secret["stringData"]["AIRFLOW_CONN_SMTP_DEFAULT"])
        assert conn["conn_type"] == "smtp"
        assert conn["host"] == "smtp.example.com"
        assert conn["port"] == 587
        assert conn["login"] == "mailer@example.com"
        assert conn["password"] == "s3cr3t-pass"
        assert conn["extra"]["from_email"] == "Citadel Airflow <noreply@example.com>"
        assert conn["extra"]["disable_tls"] is False
        assert conn["extra"]["disable_ssl"] is True
        assert conn["extra"]["ssl_context"] == "default"

        app_doc = next(d for d in docs if d["kind"] == "Application")
        values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])
        extra_env = {item["name"]: item for item in yaml.safe_load(values["extraEnv"])}

        assert extra_env["AIRFLOW__SMTP__SMTP_HOST"]["value"] == "smtp.example.com"
        assert extra_env["AIRFLOW__SMTP__SMTP_PORT"]["value"] == "587"
        assert extra_env["AIRFLOW__SMTP__SMTP_MAIL_FROM"]["value"] == "Citadel Airflow <noreply@example.com>"
        assert extra_env["AIRFLOW__SMTP__SMTP_STARTTLS"]["value"] == "True"
        assert extra_env["AIRFLOW__SMTP__SMTP_SSL"]["value"] == "False"
        assert extra_env["AIRFLOW__SMTP_PROVIDER__SSL_CONTEXT"]["value"] == "default"
        assert extra_env["AIRFLOW__SMTP__SMTP_USER"]["valueFrom"]["secretKeyRef"] == {
            "name": "my-airflow-smtp",
            "key": "SMTP_USER",
        }
        assert extra_env["AIRFLOW__SMTP__SMTP_PASSWORD"]["valueFrom"]["secretKeyRef"] == {
            "name": "my-airflow-smtp",
            "key": "SMTP_PASSWORD",
        }
        assert extra_env["AIRFLOW_CONN_SMTP_DEFAULT"]["valueFrom"]["secretKeyRef"] == {
            "name": "my-airflow-smtp",
            "key": "AIRFLOW_CONN_SMTP_DEFAULT",
        }


@pytest.mark.asyncio
async def test_airflow_smtp_config_tls_no_auth_unverified():
    """Test Airflow SMTP config with implicit TLS, no auth, and verify_ssl=False, and omitted when unset."""
    import json
    import yaml
    from citadel.service.smtp_config.model import SmtpConfig

    request = MagicMock()
    session = MagicMock()
    svc = AirflowPlatformService(request, session)

    model = AirflowPlatform(
        name="my-airflow",
        title="My Airflow",
        project_id=1,
        platform_pgsql_id=10,
    )

    svc._resolve_namespace = AsyncMock(return_value="airflow-ns")
    svc.resolve_image = AsyncMock(return_value=("img", "tag"))
    svc.project = AsyncMock(
        return_value=MagicMock(ldap_config_id=None, smtp_config_id=8, ingress_domain=None)
    )

    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock(
        active=True, db_user="app", db_pass="pass", db_name="app", extra_data={}
    )
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="airflow-ns")

    mock_smtp_svc = MagicMock()
    mock_smtp_svc.get = AsyncMock(
        return_value=SmtpConfig(
            id=8,
            name="relay-smtp",
            title="Relay SMTP",
            host="relay.internal",
            port=465,
            username=None,
            password=None,
            from_email="airflow@internal.local",
            from_name=None,
            encryption="tls",
            verify_ssl=False,
        )
    )

    with (
        patch(
            "citadel.platform_service.airflow.service.PgSqlPlatformService.get_service",
            new=AsyncMock(return_value=mock_pgsql_svc),
        ),
        patch(
            "citadel.platform_service.airflow.service.SmtpConfigService.get_service",
            new=AsyncMock(return_value=mock_smtp_svc),
        ),
    ):
        manifest = await svc.render_manifests(model)
        docs = [d for d in yaml.safe_load_all(manifest) if d is not None]

        smtp_secret = next(
            d for d in docs if d["kind"] == "Secret" and d["metadata"]["name"] == "my-airflow-smtp"
        )
        assert "SMTP_USER" not in smtp_secret["stringData"]
        assert "SMTP_PASSWORD" not in smtp_secret["stringData"]

        conn = json.loads(smtp_secret["stringData"]["AIRFLOW_CONN_SMTP_DEFAULT"])
        assert "login" not in conn
        assert "password" not in conn
        assert conn["extra"]["from_email"] == "airflow@internal.local"
        assert conn["extra"]["disable_tls"] is True
        assert conn["extra"]["disable_ssl"] is False
        assert conn["extra"]["ssl_context"] == "none"

        app_doc = next(d for d in docs if d["kind"] == "Application")
        values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])
        extra_env = {item["name"]: item for item in yaml.safe_load(values["extraEnv"])}

        assert extra_env["AIRFLOW__SMTP__SMTP_STARTTLS"]["value"] == "False"
        assert extra_env["AIRFLOW__SMTP__SMTP_SSL"]["value"] == "True"
        assert extra_env["AIRFLOW__SMTP_PROVIDER__SSL_CONTEXT"]["value"] == "none"
        assert "AIRFLOW__SMTP__SMTP_USER" not in extra_env
        assert "AIRFLOW__SMTP__SMTP_PASSWORD" not in extra_env

    # When project has no smtp_config_id, no SMTP secret or env vars are rendered
    svc.project = AsyncMock(
        return_value=MagicMock(ldap_config_id=None, smtp_config_id=None, ingress_domain=None)
    )
    with patch(
        "citadel.platform_service.airflow.service.PgSqlPlatformService.get_service",
        new=AsyncMock(return_value=mock_pgsql_svc),
    ):
        manifest = await svc.render_manifests(model)
        docs = [d for d in yaml.safe_load_all(manifest) if d is not None]
        assert not any(
            d["kind"] == "Secret" and d["metadata"]["name"] == "my-airflow-smtp" for d in docs
        )
        app_doc = next(d for d in docs if d["kind"] == "Application")
        values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])
        extra_env = {item["name"]: item for item in yaml.safe_load(values["extraEnv"])}
        assert "AIRFLOW__SMTP__SMTP_HOST" not in extra_env
        assert "AIRFLOW_CONN_SMTP_DEFAULT" not in extra_env


def test_airflow_component_resources_and_replicas_validation():
    """Test per-component CPU/RAM, worker storage, and web/worker replica validation."""
    model = AirflowPlatform(
        name="af-res",
        title="Airflow Resources",
        project_id=1,
        platform_pgsql_id=1,
        web_replicas=2,
        worker_replicas=4,
        worker_storage_size="25Gi",
        web_cpu_request=0.5,
        web_cpu_limit=2.0,
        web_mem_request=1.5,
        web_mem_limit=3.0,
        worker_cpu_request=1.0,
        worker_cpu_limit=4.0,
        worker_mem_request=4.0,
        worker_mem_limit=8.0,
        scheduler_cpu_request=0.25,
        scheduler_cpu_limit=1.0,
        scheduler_mem_request=1.0,
        scheduler_mem_limit=2.0,
    )
    assert model.web_replicas == 2
    assert model.worker_replicas == 4
    assert model.worker_storage_size == "25Gi"

    with pytest.raises(ValueError, match="Web Replicas must be at least 1"):
        AirflowPlatform(
            name="af-bad-web-rep",
            title="Bad",
            project_id=1,
            platform_pgsql_id=1,
            web_replicas=0,
        )

    with pytest.raises(ValueError, match="Worker Replicas must be at least 1"):
        AirflowPlatform(
            name="af-bad-worker-rep",
            title="Bad",
            project_id=1,
            platform_pgsql_id=1,
            worker_replicas=0,
        )

    for prefix, label in [("web", "Web"), ("worker", "Worker"), ("scheduler", "Scheduler")]:
        with pytest.raises(ValueError, match=f"{label} CPU request cannot be greater than {label} CPU limit"):
            AirflowPlatform(
                name=f"af-bad-{prefix}-cpu",
                title="Bad",
                project_id=1,
                platform_pgsql_id=1,
                **{f"{prefix}_cpu_request": 4.0, f"{prefix}_cpu_limit": 2.0},
            )
        with pytest.raises(ValueError, match=f"{label} Memory request cannot be greater than {label} Memory limit"):
            AirflowPlatform(
                name=f"af-bad-{prefix}-mem",
                title="Bad",
                project_id=1,
                platform_pgsql_id=1,
                **{f"{prefix}_mem_request": 8.0, f"{prefix}_mem_limit": 4.0},
            )


def test_airflow_service_widgets_and_fieldsets():
    """Test AirflowPlatformService exposes per-component widgets, fieldsets, and storage fields."""
    assert AirflowPlatformService.storage_size_fields() == ["worker_storage_size"]

    widgets = AirflowPlatformService.widgets()
    expected_widgets = [
        "web_replicas",
        "worker_replicas",
        "worker_storage_size",
        "web_cpu_request",
        "web_cpu_limit",
        "web_mem_request",
        "web_mem_limit",
        "worker_cpu_request",
        "worker_cpu_limit",
        "worker_mem_request",
        "worker_mem_limit",
        "scheduler_cpu_request",
        "scheduler_cpu_limit",
        "scheduler_mem_request",
        "scheduler_mem_limit",
    ]
    for key in expected_widgets:
        assert key in widgets, f"Missing widget: {key}"

    fieldsets = {fs["id"]: fs["fields"] for fs in AirflowPlatformService.fieldsets()}
    assert "web_replicas" in fieldsets["web_resources"]
    assert "worker_replicas" in fieldsets["worker_resources"]
    assert "worker_storage_size" in fieldsets["worker_resources"]
    assert "worker_concurrency" in fieldsets["worker_resources"]
    assert "parallelism" in fieldsets["worker_resources"]
    for prefix in ("web", "worker", "scheduler"):
        for suffix in ("cpu_request", "cpu_limit", "mem_request", "mem_limit"):
            assert f"{prefix}_{suffix}" in fieldsets[f"{prefix}_resources"]


@pytest.mark.asyncio
async def test_airflow_manifest_component_resources_replicas_and_storage():
    """Test rendered Helm values reflect distinct web/scheduler/worker resources, replicas, and worker storage."""
    import yaml

    request = MagicMock()
    session = MagicMock()
    svc = AirflowPlatformService(request, session)

    model = AirflowPlatform(
        name="my-airflow",
        title="My Airflow",
        project_id=1,
        platform_pgsql_id=10,
        web_replicas=2,
        worker_replicas=3,
        worker_storage_size="30Gi",
        web_cpu_request=0.5,
        web_cpu_limit=1.5,
        web_mem_request=1.0,
        web_mem_limit=2.5,
        worker_cpu_request=1.0,
        worker_cpu_limit=4.0,
        worker_mem_request=4.0,
        worker_mem_limit=8.0,
        scheduler_cpu_request=0.25,
        scheduler_cpu_limit=1.0,
        scheduler_mem_request=1.5,
        scheduler_mem_limit=3.0,
    )

    svc._resolve_namespace = AsyncMock(return_value="airflow-ns")
    svc.resolve_image = AsyncMock(return_value=("img", "tag"))
    svc.project = AsyncMock(
        return_value=MagicMock(ldap_config_id=None, smtp_config_id=None, ingress_domain=None)
    )

    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock(
        active=True, db_user="app", db_pass="pass", db_name="app", extra_data={}
    )
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="airflow-ns")

    with patch(
        "citadel.platform_service.airflow.service.PgSqlPlatformService.get_service",
        new=AsyncMock(return_value=mock_pgsql_svc),
    ):
        manifest = await svc.render_manifests(model)
        docs = [d for d in yaml.safe_load_all(manifest) if d is not None]
        app_doc = next(d for d in docs if d["kind"] == "Application")
        values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])

        assert values["apiServer"]["replicas"] == 2
        assert values["apiServer"]["resources"] == {
            "requests": {"cpu": 0.5, "memory": "1.0Gi"},
            "limits": {"cpu": 1.5, "memory": "2.5Gi"},
        }

        assert values["workers"]["celery"]["replicas"] == 3
        assert values["workers"]["celery"]["persistence"] == {
            "enabled": True,
            "size": "30Gi",
        }
        assert values["workers"]["celery"]["resources"] == {
            "requests": {"cpu": 1.0, "memory": "4.0Gi"},
            "limits": {"cpu": 4.0, "memory": "8.0Gi"},
        }

        assert values["scheduler"]["resources"] == {
            "requests": {"cpu": 0.25, "memory": "1.5Gi"},
            "limits": {"cpu": 1.0, "memory": "3.0Gi"},
        }


def test_airflow_worker_storage_cannot_shrink(client: TestClient, test_project):
    """Test that decreasing worker_storage_size on update returns 422."""
    project_update = {
        "name": test_project["name"],
        "title": test_project["title"],
        "description": test_project["description"],
        "k8s_cluster_id": test_project["k8s_cluster_id"],
        "k8s_cluster_type": "remote",
        "k8s_cluster_kubeconfig": 'apiVersion: v1\nkind: Config\nclusters: []\ncontexts: []\ncurrent-context: ""\nusers: []',
    }
    resp = client.put(
        f"/api/v1/projects/{test_project['id']}",
        json=project_update,
        headers={"X-Project-Id": str(test_project["id"])},
    )
    resp.raise_for_status()

    pgsql_resp = client.post(
        "/api/v1/platform/pgsql",
        json={"name": "af-pg-shrink", "title": "AF PG", "project_id": test_project["id"]},
        headers={"X-Project-Id": str(test_project["id"])},
    )
    pgsql_resp.raise_for_status()
    pgsql_id = pgsql_resp.json()["data"]["id"]

    af_resp = client.post(
        "/api/v1/platform/airflow",
        json={
            "name": "af-shrink-test",
            "title": "AF Shrink",
            "project_id": test_project["id"],
            "platform_pgsql_id": pgsql_id,
            "worker_storage_size": "20Gi",
        },
        headers={"X-Project-Id": str(test_project["id"])},
    )
    af_resp.raise_for_status()
    af_id = af_resp.json()["data"]["id"]

    shrink_resp = client.put(
        f"/api/v1/platform/airflow/{af_id}",
        json={
            "name": "af-shrink-test",
            "title": "AF Shrink",
            "project_id": test_project["id"],
            "platform_pgsql_id": pgsql_id,
            "worker_storage_size": "10Gi",
        },
        headers={"X-Project-Id": str(test_project["id"])},
    )
    assert shrink_resp.status_code == 422





