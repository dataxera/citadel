# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import base64
import json
import yaml
import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from fastapi import Request
from pydantic import ValidationError

from citadel.config import settings
from citadel.crypto import encrypt_password, decrypt_password
from citadel.fw.model import AsyncSession
from citadel.platform_service.custom_app import (
    CustomAppPlatform,
    CustomAppPlatformService,
    CustomAppPlatformState,
    CustomAppPoller,
)

# Ensure encryption key is configured for tests
settings.fernet_key = "EFw4cCjDgHhGuZAGlwXmQhXg134ZdHjb9SeqcszWeSU="


@pytest.fixture
def mock_service_dependencies():
    """Provide mock request and session objects for service tests."""
    request = MagicMock(spec=Request)
    session = MagicMock(spec=AsyncSession)
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_exec_result.first.return_value = None
    mock_exec_result.one_or_none.return_value = None
    session.exec = AsyncMock(return_value=mock_exec_result)
    session.flush = AsyncMock()
    session.add = MagicMock()
    return request, session


def test_custom_app_defaults():
    """Test default values for CustomAppPlatform model."""
    model = CustomAppPlatform(
        name="my-app",
        title="My App",
        project_id=1,
        container_url="nginx:1.27",
    )
    assert model.container_url == "nginx:1.27"
    assert model.http_port == 8080
    assert model.replicas == 1
    assert model.env_vars == {}
    assert model.env_secrets == {}
    assert model.enable_load_balancer is False
    assert model.load_balancer_ports == []
    assert model.cpu_request == 0.25
    assert model.cpu_limit == 1.0
    assert model.mem_request == 0.5
    assert model.mem_limit == 2.0
    assert model.command is None
    assert model.args is None


def test_custom_app_invalid_container_url():
    """Test that empty or whitespace container_url is rejected."""
    with pytest.raises(ValidationError):
        CustomAppPlatform.model_validate(
            {
                "name": "my-app",
                "title": "My App",
                "project_id": 1,
                "container_url": "   ",
            }
        )


@pytest.mark.parametrize("bad_port", [0, -1, 65536])
def test_custom_app_invalid_http_port(bad_port):
    """Test that out-of-range http_port values are rejected."""
    with pytest.raises(ValidationError):
        CustomAppPlatform.model_validate(
            {
                "name": "my-app",
                "title": "My App",
                "project_id": 1,
                "container_url": "nginx:1.27",
                "http_port": bad_port,
            }
        )


def test_custom_app_invalid_replicas():
    """Test that replicas < 1 is rejected."""
    with pytest.raises(ValidationError):
        CustomAppPlatform.model_validate(
            {
                "name": "my-app",
                "title": "My App",
                "project_id": 1,
                "container_url": "nginx:1.27",
                "replicas": 0,
            }
        )


def test_custom_app_resource_limit_validation():
    """Test that CPU and memory requests cannot exceed limits."""
    with pytest.raises(ValidationError):
        CustomAppPlatform.model_validate(
            {
                "name": "my-app",
                "title": "My App",
                "project_id": 1,
                "container_url": "nginx:1.27",
                "cpu_request": 2.0,
                "cpu_limit": 1.0,
            }
        )

    with pytest.raises(ValidationError):
        CustomAppPlatform.model_validate(
            {
                "name": "my-app",
                "title": "My App",
                "project_id": 1,
                "container_url": "nginx:1.27",
                "mem_request": 4.0,
                "mem_limit": 2.0,
            }
        )


def test_custom_app_load_balancer_validation():
    """Test LoadBalancer port mapping validation rules."""
    # Enabled with no ports
    with pytest.raises(ValidationError):
        CustomAppPlatform.model_validate(
            {
                "name": "my-app",
                "title": "My App",
                "project_id": 1,
                "container_url": "nginx:1.27",
                "enable_load_balancer": True,
                "load_balancer_ports": [],
            }
        )

    # Duplicate port + protocol
    with pytest.raises(ValidationError):
        CustomAppPlatform.model_validate(
            {
                "name": "my-app",
                "title": "My App",
                "project_id": 1,
                "container_url": "nginx:1.27",
                "enable_load_balancer": True,
                "load_balancer_ports": [
                    {"port": 8080, "target_port": 8080, "protocol": "TCP"},
                    {"port": 8080, "target_port": 9090, "protocol": "TCP"},
                ],
            }
        )

    # Invalid port number
    with pytest.raises(ValidationError):
        CustomAppPlatform.model_validate(
            {
                "name": "my-app",
                "title": "My App",
                "project_id": 1,
                "container_url": "nginx:1.27",
                "enable_load_balancer": True,
                "load_balancer_ports": [
                    {"port": 70000, "target_port": 8080, "protocol": "TCP"},
                ],
            }
        )

    # Valid port mappings (same port with different protocol is allowed)
    model = CustomAppPlatform.model_validate(
        {
            "name": "my-app",
            "title": "My App",
            "project_id": 1,
            "container_url": "nginx:1.27",
            "enable_load_balancer": True,
            "load_balancer_ports": [
                {"port": 8080, "target_port": 80, "protocol": "TCP"},
                {"port": 8080, "protocol": "UDP"},
            ],
        }
    )
    assert len(model.load_balancer_ports) == 2
    assert model.load_balancer_ports[1]["target_port"] == 8080


@pytest.mark.asyncio
async def test_custom_app_per_key_secret_lifecycle(mock_service_dependencies):
    """Test per-key encryption on create, redaction on read, and selective update."""
    request, session = mock_service_dependencies
    service = CustomAppPlatformService(request, session)

    model = CustomAppPlatform(
        name="my-app",
        title="My App",
        project_id=1,
        container_url="nginx:1.27",
        env_secrets={"API_KEY": "super-secret", "DB_PASS": "hunter2"},
    )

    await service._handle_secrets_create(model)
    assert model.env_secrets["API_KEY"] != "super-secret"
    assert model.env_secrets["DB_PASS"] != "hunter2"
    assert decrypt_password(model.env_secrets["API_KEY"]) == "super-secret"
    assert decrypt_password(model.env_secrets["DB_PASS"]) == "hunter2"

    # Read / post_process_model redacts all values
    redacted = await service.post_process_model(model)
    assert redacted.env_secrets == {
        "API_KEY": "__REDACTED__",
        "DB_PASS": "__REDACTED__",
    }
    # Original model remains encrypted
    assert decrypt_password(model.env_secrets["API_KEY"]) == "super-secret"

    # Selective update: keep API_KEY, clear DB_PASS, add NEW_TOKEN
    update_payload = CustomAppPlatform(
        name="my-app",
        title="My App",
        project_id=1,
        container_url="nginx:1.27",
        env_secrets={
            "API_KEY": "__REDACTED__",
            "DB_PASS": "__CLEAR__",
            "NEW_TOKEN": "tok-123",
        },
    )
    await service._handle_secrets_update(model, update_payload)
    assert decrypt_password(update_payload.env_secrets["API_KEY"]) == "super-secret"
    assert "DB_PASS" not in update_payload.env_secrets
    assert decrypt_password(update_payload.env_secrets["NEW_TOKEN"]) == "tok-123"


@pytest.mark.asyncio
async def test_custom_app_render_manifests_basic(mock_service_dependencies):
    """Test rendering basic manifests without LoadBalancer or ContainerRegistry."""
    request, session = mock_service_dependencies
    service = CustomAppPlatformService(request, session)

    mock_project = MagicMock()
    mock_project.name = "proj1"
    mock_project.title = "Project 1"
    mock_project.namespace = "proj1-ns"
    mock_project.ingress_domain = "apps.example.com"
    service.project = AsyncMock(return_value=mock_project)
    service._resolve_namespace = AsyncMock(return_value="proj1-ns")
    service._fetch_trusted_certs = AsyncMock(return_value=[])
    service.populate_scheduling_vars = MagicMock(return_value={})

    model = CustomAppPlatform(
        id=1,
        name="my-app",
        title="My App",
        project_id=1,
        container_url="ghcr.io/org/webapp:1.0.0",
        http_port=8000,
        replicas=2,
        command="/bin/sh -c",
        args="echo hello && exec app",
        env_vars={"LOG_LEVEL": "info", "PORT": 8000},
        env_secrets={"API_KEY": encrypt_password("secret-val")},
        enable_load_balancer=False,
    )

    rendered = await service.render_manifests(model)
    docs = [d for d in yaml.safe_load_all(rendered) if d]

    kinds = {d["kind"]: d for d in docs}
    assert "Secret" in kinds
    assert "Application" in kinds
    assert "HTTPRoute" in kinds

    # Secret values are base64 encoded decrypted secrets
    b64_val = kinds["Secret"]["data"]["API_KEY"]
    assert base64.b64decode(b64_val).decode("utf-8") == "secret-val"

    # ArgoCD Application checks
    app = kinds["Application"]
    assert app["apiVersion"] == "argoproj.io/v1alpha1"
    assert app["metadata"]["namespace"] == "argocd"
    assert app["spec"]["destination"]["namespace"] == "proj1-ns"
    helm_values = yaml.safe_load(app["spec"]["source"]["helm"]["values"])
    assert helm_values["fullnameOverride"] == "my-app"
    assert helm_values["replicaCount"] == 2
    assert helm_values["image"]["repository"] == "ghcr.io/org/webapp"
    assert helm_values["image"]["tag"] == "1.0.0"
    assert helm_values["httpPort"] == 8000
    assert helm_values["command"] == ["/bin/sh", "-c"]
    assert helm_values["args"] == ["echo", "hello", "&&", "exec", "app"]
    assert helm_values["env"]["LOG_LEVEL"] == "info"
    assert helm_values["env"]["PORT"] == "8000"
    assert helm_values["secretRef"] == "my-app-secret"
    assert helm_values["loadBalancer"]["enabled"] is False

    # HTTPRoute
    route = kinds["HTTPRoute"]
    assert route["spec"]["hostnames"] == ["my-app.apps.example.com"]
    assert route["spec"]["rules"][0]["backendRefs"][0]["port"] == 8000


@pytest.mark.asyncio
async def test_custom_app_render_manifests_lb(mock_service_dependencies):
    """Test rendering LoadBalancer values when enable_load_balancer is enabled."""
    request, session = mock_service_dependencies
    service = CustomAppPlatformService(request, session)

    mock_project = MagicMock()
    mock_project.name = "proj1"
    mock_project.title = "Project 1"
    mock_project.namespace = "proj1-ns"
    mock_project.ingress_domain = None
    service.project = AsyncMock(return_value=mock_project)
    service._resolve_namespace = AsyncMock(return_value="proj1-ns")
    service._fetch_trusted_certs = AsyncMock(return_value=[])
    service.populate_scheduling_vars = MagicMock(return_value={})

    model = CustomAppPlatform(
        id=1,
        name="my-app",
        title="My App",
        project_id=1,
        container_url="registry.example.com/team/app:2.1.0",
        http_port=8080,
        enable_load_balancer=True,
        load_balancer_ports=[
            {"name": "http", "port": 80, "target_port": 8080, "protocol": "TCP"},
            {"port": 9090, "target_port": 9090, "protocol": "UDP"},
        ],
    )

    rendered = await service.render_manifests(model)

    docs = [d for d in yaml.safe_load_all(rendered) if d]
    apps = [d for d in docs if d["kind"] == "Application"]
    routes = [d for d in docs if d["kind"] == "HTTPRoute"]

    # No HTTPRoute when ingress_domain is None
    assert len(routes) == 0
    assert len(apps) == 1

    helm_values = yaml.safe_load(apps[0]["spec"]["source"]["helm"]["values"])
    assert helm_values["loadBalancer"]["enabled"] is True
    assert len(helm_values["loadBalancer"]["ports"]) == 2
    assert helm_values["loadBalancer"]["ports"][0]["port"] == 80
    assert helm_values["loadBalancer"]["ports"][0]["target_port"] == 8080
    assert helm_values["loadBalancer"]["ports"][1]["protocol"] == "UDP"


@pytest.mark.asyncio
async def test_custom_app_poller_online_with_lb(mock_service_dependencies):
    """Test CustomAppPoller sets online status, app_uri, and load_balancer_ips."""
    request, session = mock_service_dependencies
    service = CustomAppPlatformService(request, session)

    model = CustomAppPlatform(
        id=1,
        name="my-app",
        title="My App",
        project_id=1,
        container_url="nginx:1.27",
        http_port=80,
        replicas=1,
        enable_load_balancer=True,
        load_balancer_ports=[{"port": 80, "target_port": 80, "protocol": "TCP"}],
    )

    state = CustomAppPlatformState(platform_id=1, active=True, status="pending")
    service.platform_state = AsyncMock(return_value=state)
    service.kubeconfig = AsyncMock(return_value=None)
    service._resolve_namespace = AsyncMock(return_value="proj1-ns")

    mock_project = MagicMock()
    mock_project.ingress_domain = "apps.example.com"
    service.project = AsyncMock(return_value=mock_project)

    mock_argo_app = {
        "status": {
            "sync": {"status": "Synced"},
            "health": {"status": "Healthy"},
        }
    }

    mock_pod = MagicMock()
    mock_pod.status.phase = "Running"
    mock_cond = MagicMock()
    mock_cond.ready = True
    mock_pod.status.container_statuses = [mock_cond]

    mock_lb_svc = MagicMock()
    mock_lb_svc.spec.type = "LoadBalancer"
    mock_ing = MagicMock()
    mock_ing.ip = "203.0.113.10"
    mock_ing.hostname = None
    mock_lb_svc.status.load_balancer.ingress = [mock_ing]

    with (
        patch("citadel.platform_service.custom_app.poller.config.load_incluster_config"),
        patch("citadel.platform_service.custom_app.poller.client.ApiClient"),
        patch("citadel.platform_service.custom_app.poller.client.CustomObjectsApi") as mock_custom_api,
        patch("citadel.platform_service.custom_app.poller.client.CoreV1Api") as mock_core_v1,
    ):
        mock_custom_api.return_value.get_namespaced_custom_object.return_value = mock_argo_app
        mock_core_v1.return_value.list_namespaced_pod.return_value = MagicMock(
            items=[mock_pod]
        )
        mock_core_v1.return_value.read_namespaced_service.return_value = mock_lb_svc
        mock_core_v1.return_value.list_node.return_value = MagicMock(items=[])

        poller = CustomAppPoller(service, model)
        await poller.poll()

    assert state.status == "online"
    assert state.app_uri == "https://my-app.apps.example.com"
    assert state.load_balancer_ips == ["203.0.113.10"]
