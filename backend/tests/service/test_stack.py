# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from unittest.mock import AsyncMock, MagicMock
from sqlmodel import select
from fastapi import Request
from citadel.fw.model import AsyncSession

from citadel.service.stack.model import Stack
from citadel.platform_service.base import PlatformService
from citadel.platform_service.trino.service import TrinoPlatformService
from citadel.platform_service.trino.model import TrinoPlatform
from citadel.service.project.model import Project


@pytest.fixture
def mock_service_dependencies():
    request = MagicMock(spec=Request)
    session = MagicMock(spec=AsyncSession)
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_exec_result.first.return_value = None
    session.exec = AsyncMock(return_value=mock_exec_result)
    return request, session


def test_stack_chart_version_resolution():
    """Test get_chart_version_for_component returns correct values from Stack configuration."""
    stack = Stack(
        name="test-stack",
        version="1.0.0",
        configuration={
            "components": {
                "trino": {
                    "chart_version": "2.0.0",
                    "images": {
                        "main": {"repository": "trinodb/trino", "tag": "400"}
                    }
                },
                "nifi": {
                    "charts": {
                        "main": {
                            "repo": "ghcr.io/konpyutaika/helm-charts",
                            "chart": "nifi-cluster",
                            "version": "1.17.0"
                        }
                    }
                }
            }
        }
    )

    assert stack.get_chart_version_for_component("trino") == "2.0.0"
    assert stack.get_chart_version_for_component("nifi") == "1.17.0"
    assert stack.get_chart_version_for_component("nonexistent") is None


def test_stack_chart_resolution():
    """Test get_chart_for_component returns correct tuple of (repo, chart, version)."""
    stack = Stack(
        name="test-stack",
        version="1.0.0",
        configuration={
            "components": {
                "nifi": {
                    "charts": {
                        "main": {
                            "repo": "ghcr.io/konpyutaika/helm-charts",
                            "chart": "nifi-cluster",
                            "version": "1.17.0"
                        },
                        "custom": {
                            "repo": "my-repo",
                            "chart": "my-chart",
                            "version": "2.0.0"
                        }
                    }
                }
            }
        }
    )

    assert stack.get_chart_for_component("nifi", "main") == ("ghcr.io/konpyutaika/helm-charts", "nifi-cluster", "1.17.0")
    assert stack.get_chart_for_component("nifi", "custom") == ("my-repo", "my-chart", "2.0.0")
    assert stack.get_chart_for_component("nifi", "nonexistent") == (None, None, None)
    assert stack.get_chart_for_component("nonexistent") == (None, None, None)


def test_stack_image_resolution():
    """Test get_image_for_component returns (repository, tag) for single and multiple images."""
    stack = Stack(
        name="test-stack",
        version="1.0.0",
        configuration={
            "components": {
                "pgsql": {
                    "package_type": "helm",
                    "images": {
                        "main": {
                            "repository": "ghcr.io/cloudnative-pg/postgresql",
                            "tag": "18.4",
                        },
                        "pgbouncer": {
                            "repository": "ghcr.io/cloudnative-pg/pgbouncer",
                            "tag": "1.25.1",
                        },
                    },
                }
            }
        },
    )

    assert stack.get_image_for_component("pgsql", "main") == (
        "ghcr.io/cloudnative-pg/postgresql",
        "18.4",
    )
    assert stack.get_image_for_component("pgsql", "pgbouncer") == (
        "ghcr.io/cloudnative-pg/pgbouncer",
        "1.25.1",
    )
    assert stack.get_image_for_component("pgsql", "nonexistent") == (None, None)
    assert stack.get_image_for_component("nonexistent") == (None, None)


def test_stack_package_type_resolution():
    """Test get_package_type_for_component handles explicit and inferred package types."""
    stack = Stack(
        name="test-stack",
        version="1.0.0",
        configuration={
            "components": {
                "explicit_helm": {"package_type": "helm"},
                "explicit_yml": {"package_type": "yml"},
                "inferred_helm": {
                    "charts": {
                        "main": {"repo": "https://example.com", "chart": "app", "version": "1.0.0"}
                    }
                },
                "inferred_yml": {
                    "images": {
                        "main": {"repository": "example/app", "tag": "1.0.0"}
                    }
                },
            }
        },
    )

    assert stack.get_package_type_for_component("explicit_helm") == "helm"
    assert stack.get_package_type_for_component("explicit_yml") == "yml"
    assert stack.get_package_type_for_component("inferred_helm") == "helm"
    assert stack.get_package_type_for_component("inferred_yml") == "yml"
    assert stack.get_package_type_for_component("nonexistent") is None


@pytest.mark.asyncio
async def test_resolve_chart_version(mock_service_dependencies):
    """Test resolve_chart_version fallback behavior and stack resolution."""
    request, _ = mock_service_dependencies
    
    class DummySession:
        pass
        
    session = DummySession()
    svc = TrinoPlatformService(request, session)

    from citadel.service.k8s_cluster.model import K8sCluster

    # 1. Test fallback when no stack is linked on the cluster
    model = TrinoPlatform(
        name="trino-test",
        title="Trino Test",
        project_id=1,
    )
    project = Project(id=1, name="proj", title="Proj", k8s_cluster_id=1)
    cluster = K8sCluster(id=1, name="cls", title="Cls", stack_id=None)
    svc.project = AsyncMock(return_value=project)
    svc.k8s_cluster = AsyncMock(return_value=cluster)

    resolved_version = await svc.resolve_chart_version(model, "trino", "1.41.0")
    assert resolved_version == "1.41.0"

    # 2. Test resolution when stack is linked on the cluster
    stack = Stack(
        id=5,
        name="my-stack",
        version="0.1.0",
        configuration={
            "components": {
                "trino": {
                    "charts": {
                        "main": {
                            "repo": "https://trinodb.github.io/charts",
                            "chart": "trino",
                            "version": "9.9.9",
                        }
                    }
                }
            }
        }
    )
    cluster.stack_id = 5

    # Mock session.exec(select(Stack)...)
    mock_result = MagicMock()
    mock_result.one_or_none.return_value = stack
    session.exec = AsyncMock(return_value=mock_result)

    resolved_version = await svc.resolve_chart_version(model, "trino", "1.41.0")
    assert resolved_version == "9.9.9"

    # 3. Test resolve_chart directly
    repo, chart, version = await svc.resolve_chart(
        model, "trino", "main", "https://default-repo", "default-chart", "1.0.0"
    )
    assert repo == "https://trinodb.github.io/charts"
    assert chart == "trino"
    assert version == "9.9.9"


@pytest.mark.asyncio
async def test_resolve_integration_version(mock_service_dependencies):
    """Test resolve_integration_version behaves correctly for cluster integrations."""
    from citadel.service.k8s_cluster.actions import InstallArgoCDAction
    from citadel.service.k8s_cluster.model import K8sCluster
    from citadel.service.k8s_cluster.service import K8sClusterService
    
    request, _ = mock_service_dependencies
    
    class DummySession:
        pass
        
    session = DummySession()
    cluster = K8sCluster(id=1, name="test-cluster")
    svc = K8sClusterService(request, session)
    action = InstallArgoCDAction(cluster, svc)
    action.session = session

    # 1. Test fallback when no stack exists
    mock_result = MagicMock()
    mock_result.first.return_value = None
    session.exec = AsyncMock(return_value=mock_result)
    
    version = await action.resolve_integration_version("cert-manager", "v1.20.0")
    assert version == "v1.20.0"

    # 2. Test resolution from the cluster stack
    stack = Stack(
        id=5,
        name="my-stack",
        version="0.1.0",
        configuration={
            "components": {
                "cert-manager": {
                    "charts": {
                        "main": {
                            "repo": "https://charts.jetstack.io",
                            "chart": "cert-manager",
                            "version": "v1.99.0",
                        }
                    }
                }
            }
        }
    )
    cluster.stack_id = 5

    mock_result_stack = MagicMock()
    mock_result_stack.one_or_none.return_value = stack

    session.exec = AsyncMock(return_value=mock_result_stack)

    version = await action.resolve_integration_version("cert-manager", "v1.20.0")
    assert version == "v1.99.0"


def test_default_stack_file_versions_locked():
    """Verify the unit-test stack YAML locks chart and image versions for all components."""
    from pathlib import Path
    import yaml

    stack_path = (
        Path(__file__).resolve().parents[1]
        / "resources"
        / "test-stack.yml"
    )
    data = yaml.safe_load(stack_path.read_text())
    components = data["configuration"]["components"]

    expected_components = [
        "pgsql",
        "nifi",
        "airflow",
        "kafka",
        "superset",
        "hive_metastore",
        "trino",
        "doris",
        "foundationdb",
        "custom_app",
        "argocd",
        "cert-manager",
        "cnpg",
        "envoy-gateway",
        "kafka-operator",
        "nifikop-operator",
        "doris-operator",
        "fdb-operator",
        "kube-prometheus-stack",
        "citadel_project_integrations",
    ]
    for comp_name in expected_components:
        assert comp_name in components, f"Missing component {comp_name} in stack"
        comp = components[comp_name]
        assert comp.get("package_type") in ("helm", "yml"), (
            f"{comp_name} missing or invalid package_type"
        )
        if comp["package_type"] == "helm":
            assert "charts" in comp and "main" in comp["charts"], f"{comp_name} missing charts.main"
            assert comp["charts"]["main"].get("repo"), f"{comp_name} chart repo is empty"
            assert comp["charts"]["main"].get("chart"), f"{comp_name} chart name is empty"
            assert comp["charts"]["main"].get("version"), f"{comp_name} chart version is empty"
        assert "images" in comp and comp["images"], f"{comp_name} missing images"
        for img_key, img_cfg in comp["images"].items():
            assert img_cfg.get("repository"), f"{comp_name}.images.{img_key} missing repository"
            assert img_cfg.get("tag"), f"{comp_name}.images.{img_key} missing tag"
            assert img_cfg["tag"] != "latest", f"{comp_name}.images.{img_key} uses unpinned latest tag"
            assert not img_cfg["tag"].endswith("-latest"), (
                f"{comp_name}.images.{img_key} uses unpinned -latest tag"
            )

    assert components["doris-operator"]["images"]["main"]["tag"] == "operator-26.99.1"
    assert components["fdb-operator"]["images"]["main"]["tag"] == "v2.99.0"
    assert components["fdb-operator"]["images"]["sidecar"]["tag"] == "7.1.99-1"
    assert components["foundationdb"]["images"]["sidecar"]["tag"] == "7.1.99-1"
    assert components["doris"]["images"]["fe"]["repository"] == "test.registry/doris.fe-ubuntu"
    assert components["doris"]["images"]["fe"]["tag"] == "2.99.8"
    assert components["doris"]["images"]["be"]["repository"] == "test.registry/doris.be-ubuntu"
    assert components["doris"]["images"]["be"]["tag"] == "2.99.8"
    assert components["cert-manager"]["images"]["main"]["tag"] == "v1.99.0"
    assert components["cert-manager"]["images"]["cainjector"]["tag"] == "v1.99.0"
    assert components["cert-manager"]["images"]["webhook"]["tag"] == "v1.99.0"


def test_stack_k8s_version_compatibility():
    """Verify Stack.is_k8s_version_compatible handles empty, minor, exact patch, and distro suffixes."""
    unconstrained = Stack(name="unconstrained", version="0.1.0", supported_k8s_versions=[])
    assert unconstrained.is_k8s_version_compatible("v1.31.2") is True
    assert unconstrained.is_k8s_version_compatible(None) is True
    assert unconstrained.is_k8s_version_compatible("") is True

    minor_locked = Stack(name="minor-locked", version="0.2.0", supported_k8s_versions=["1.31"])
    assert minor_locked.is_k8s_version_compatible("v1.31.0") is True
    assert minor_locked.is_k8s_version_compatible("v1.31.2") is True
    assert minor_locked.is_k8s_version_compatible("1.31.4+k3s1") is True
    assert minor_locked.is_k8s_version_compatible("v1.31.8-eks-a1b2c3") is True
    assert minor_locked.is_k8s_version_compatible(None) is True
    assert minor_locked.is_k8s_version_compatible("v1.30.9") is False
    assert minor_locked.is_k8s_version_compatible("v1.32.0") is False
    assert minor_locked.is_k8s_version_compatible("not-a-version") is False

    mixed_locked = Stack(
        name="mixed-locked",
        version="0.3.0",
        supported_k8s_versions=["1.31.2", "v1.32"],
    )
    assert mixed_locked.is_k8s_version_compatible("v1.31.2") is True
    assert mixed_locked.is_k8s_version_compatible("v1.31.2+k3s1") is True
    assert mixed_locked.is_k8s_version_compatible("v1.31.3") is False
    assert mixed_locked.is_k8s_version_compatible("v1.32.5") is True
    assert mixed_locked.is_k8s_version_compatible("v1.30.1") is False


def test_stack_service_supported_k8s_versions_validation(client):
    """Verify StackService validates supported_k8s_versions format on create and update."""
    resp_ok = client.post(
        "/api/v1/stacks",
        json={
            "name": "valid-k8s-stack",
            "title": "Valid K8s Stack",
            "version": "1.2.3-test",
            "supported_k8s_versions": ["1.31", "v1.32.1"],
            "configuration": {},
        },
    )
    assert resp_ok.status_code == 200, resp_ok.text
    stack_id = resp_ok.json()["data"]["id"]
    assert resp_ok.json()["data"]["supported_k8s_versions"] == ["1.31", "v1.32.1"]

    for bad_versions in [["1.31.x"], ["invalid"], [""]]:
        resp_bad = client.put(
            f"/api/v1/stacks/{stack_id}",
            json={"supported_k8s_versions": bad_versions},
        )
        assert resp_bad.status_code == 422, f"Expected 422 for {bad_versions}, got {resp_bad.text}"


def test_stack_listing_sorted_new_to_old(client):
    """Verify GET /api/v1/stacks returns stacks sorted from newest to oldest."""
    stacks_to_create = [
        {"name": "stack-0-1-0", "title": "Stack 0.1.0", "version": "0.1.0"},
        {"name": "stack-0-10-0", "title": "Stack 0.10.0", "version": "0.10.0"},
        {"name": "stack-0-2-0", "title": "Stack 0.2.0", "version": "0.2.0"},
        {"name": "stack-0-1-1", "title": "Stack 0.1.1", "version": "0.1.1"},
        {"name": "stack-1-0-0-rc1", "title": "Stack 1.0.0 RC1", "version": "1.0.0-rc.1"},
        {"name": "stack-1-0-0", "title": "Stack 1.0.0", "version": "1.0.0"},
    ]
    for payload in stacks_to_create:
        resp = client.post(
            "/api/v1/stacks",
            json={**payload, "supported_k8s_versions": [], "configuration": {}},
        )
        assert resp.status_code == 200, resp.text

    list_resp = client.get("/api/v1/stacks")
    assert list_resp.status_code == 200, list_resp.text
    returned_versions = [
        item["version"]
        for item in list_resp.json()["data"]
        if item["name"].startswith("stack-")
    ]
    assert returned_versions == [
        "1.0.0",
        "1.0.0-rc.1",
        "0.10.0",
        "0.2.0",
        "0.1.1",
        "0.1.0",
    ]


def test_stack_integration_metadata_and_inference():
    """Verify explicit integration lists, legacy component inference, and empty defaults on Stack."""
    explicit_stack = Stack(
        name="explicit",
        title="Explicit",
        version="0.3.0",
        configuration={
            "cluster_integrations": ["argocd", "cnpg", "fdb_operator"],
            "project_integrations": ["namespace", "argocd_project"],
        },
    )
    assert explicit_stack.get_cluster_integrations() == ["argocd", "cnpg", "fdb_operator"]
    assert explicit_stack.supports_cluster_integration("fdb_operator") is True
    assert explicit_stack.supports_cluster_integration("doris_operator") is False
    assert explicit_stack.get_project_integrations() == ["namespace", "argocd_project"]
    assert explicit_stack.supports_project_integration("namespace") is True
    assert explicit_stack.supports_project_integration("envoy_gateway") is False

    # Legacy stack without explicit cluster_integrations infers from components
    legacy_stack = Stack(
        name="legacy-021",
        title="Legacy 0.2.1",
        version="0.2.1",
        configuration={
            "components": {
                "argocd": {},
                "cnpg": {},
                "doris-operator": {},
            }
        },
    )
    assert legacy_stack.get_cluster_integrations() == ["argocd", "cnpg", "doris_operator"]
    assert legacy_stack.supports_cluster_integration("doris_operator") is True
    assert legacy_stack.supports_cluster_integration("fdb_operator") is False
    assert legacy_stack.get_project_integrations() == []
    assert legacy_stack.supports_project_integration("namespace") is True

    # Empty configuration falls back gracefully
    empty_stack = Stack(name="empty", title="Empty", version="0.0.1", configuration={})
    assert empty_stack.get_cluster_integrations() == []
    assert empty_stack.supports_cluster_integration("argocd") is True
    assert empty_stack.supports_cluster_integration("fdb_operator") is False


def test_stack_integration_metadata_validation(client):
    """Verify invalid configuration.cluster_integrations / project_integrations are rejected."""
    resp_bad_cluster = client.post(
        "/api/v1/stacks",
        json={
            "name": "bad-cluster-ints",
            "title": "Bad Cluster Ints",
            "version": "9.1.0",
            "supported_k8s_versions": [],
            "configuration": {"cluster_integrations": "argocd"},
        },
    )
    assert resp_bad_cluster.status_code == 422

    resp_bad_project = client.post(
        "/api/v1/stacks",
        json={
            "name": "bad-project-ints",
            "title": "Bad Project Ints",
            "version": "9.1.1",
            "supported_k8s_versions": [],
            "configuration": {"project_integrations": [123]},
        },
    )
    assert resp_bad_project.status_code == 422




