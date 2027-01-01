# SPDX-FileCopyrightText: Copyright © 2027 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Unit and API tests for project Kubernetes NetworkPolicy isolation and whitelist rules."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import yaml
from fastapi.testclient import TestClient
from kubernetes.client.exceptions import ApiException
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.fw.model import get_engine
from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
from citadel.service.project.k8s import (
    check_project_integrations,
    render_project_integration_manifest,
)
from citadel.service.project.model import Project
from citadel.service.project.network import (
    DEFAULT_SYSTEM_NAMESPACES,
    NETWORK_POLICY_NAME,
    check_cilium_clustermesh_connectivity,
    expand_rules_for_manifest,
    validate_namespace_name,
    validate_port,
    validate_protocol,
)
from citadel.service.project.network_model import (
    ProjectNetworkConfig,
    ProjectNetworkRule,
)


class TestNetworkValidationHelpers:
    """Tests for namespace, protocol, port, and rule expansion helpers."""

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("my-namespace", "my-namespace"),
            ("  Team-Alpha  ", "team-alpha"),
            ("ns123", "ns123"),
            ("a", "a"),
        ],
    )
    def test_validate_namespace_name_valid(self, raw, expected):
        """Valid RFC 1123 DNS labels should be normalized and accepted."""
        assert validate_namespace_name(raw) == expected

    @pytest.mark.parametrize(
        "bad",
        [
            "",
            "   ",
            "-leading-dash",
            "trailing-dash-",
            "has_underscore",
            "has.dot",
            "has space",
            "a" * 64,
        ],
    )
    def test_validate_namespace_name_invalid(self, bad):
        """Invalid DNS labels must raise ValueError."""
        with pytest.raises(ValueError):
            validate_namespace_name(bad)

    @pytest.mark.parametrize("raw,expected", [("any", "ANY"), ("tcp", "TCP"), ("UDP", "UDP"), ("sctp", "SCTP")])
    def test_validate_protocol_valid(self, raw, expected):
        """Supported protocols should be uppercased and accepted."""
        assert validate_protocol(raw) == expected

    def test_validate_protocol_invalid(self):
        """Unsupported protocol names must raise ValueError."""
        with pytest.raises(ValueError):
            validate_protocol("ICMP")

    @pytest.mark.parametrize("valid_port", [None, 1, 80, 5432, 65535])
    def test_validate_port_valid(self, valid_port):
        """None or integer ports in 1..65535 should pass validation."""
        assert validate_port(valid_port) == valid_port

    @pytest.mark.parametrize("bad_port", [0, -1, 65536, 99999, True])
    def test_validate_port_invalid(self, bad_port):
        """Out-of-range or boolean ports must raise ValueError."""
        with pytest.raises(ValueError):
            validate_port(bad_port)

    def test_expand_rules_for_manifest(self):
        """Disabled rules should be skipped and ANY+port should expand to TCP and UDP."""
        rules = [
            ProjectNetworkRule(
                project_id=1,
                source_namespace="ns-all",
                protocol="ANY",
                port=None,
                enabled=True,
            ),
            ProjectNetworkRule(
                project_id=1,
                source_namespace="ns-port-any",
                protocol="ANY",
                port=5432,
                enabled=True,
                description="DB access",
            ),
            ProjectNetworkRule(
                project_id=1,
                source_namespace="ns-tcp",
                protocol="TCP",
                port=9092,
                enabled=True,
            ),
            ProjectNetworkRule(
                project_id=1,
                source_namespace="ns-disabled",
                protocol="TCP",
                port=8080,
                enabled=False,
            ),
        ]
        expanded = expand_rules_for_manifest(rules)
        assert [r["source_namespace"] for r in expanded] == [
            "ns-all",
            "ns-port-any",
            "ns-tcp",
        ]
        assert expanded[0]["ports"] == []
        assert expanded[1]["ports"] == [
            {"protocol": "TCP", "port": 5432},
            {"protocol": "UDP", "port": 5432},
        ]
        assert expanded[2]["ports"] == [{"protocol": "TCP", "port": 9092}]


class TestCiliumClusterMeshValidation:
    """Tests for Cilium ClusterMesh connectivity validation helper."""

    @pytest.mark.asyncio
    async def test_same_cluster_short_circuits_true(self):
        """Same cluster ID should immediately report connected=True."""
        cluster = K8sCluster(id=1, name="c1", type=K8sClusterType.REMOTE)
        result = await check_cilium_clustermesh_connectivity(cluster, cluster)
        assert result["connected"] is True

    @pytest.mark.asyncio
    async def test_peered_clusters_return_true(self):
        """Two clusters peered via cilium-clustermesh Secret should return connected=True."""
        c1 = K8sCluster(id=1, name="c1", type=K8sClusterType.REMOTE, kubeconfig="kc1")
        c2 = K8sCluster(id=2, name="c2", type=K8sClusterType.REMOTE, kubeconfig="kc2")

        def _fake_client(cluster):
            v1 = MagicMock()
            if cluster.id == 1:
                v1.read_namespaced_config_map.return_value = SimpleNamespace(
                    data={"cluster-name": "cluster-a", "cluster-id": "1"}
                )
                v1.read_namespaced_secret.return_value = SimpleNamespace(
                    data={"cluster-b": "e30="}
                )
            else:
                v1.read_namespaced_config_map.return_value = SimpleNamespace(
                    data={"cluster-name": "cluster-b", "cluster-id": "2"}
                )
                v1.read_namespaced_secret.return_value = SimpleNamespace(
                    data={"cluster-a": "e30="}
                )
            return v1

        with patch(
            "citadel.service.project.network._build_core_v1_client",
            side_effect=_fake_client,
        ):
            result = await check_cilium_clustermesh_connectivity(c1, c2)
        assert result["connected"] is True
        assert result["current_mesh_name"] == "cluster-a"
        assert result["source_mesh_name"] == "cluster-b"

    @pytest.mark.asyncio
    async def test_unpeered_clusters_return_false(self):
        """Two Cilium clusters not peering each other must return connected=False."""
        c1 = K8sCluster(id=1, name="c1", type=K8sClusterType.REMOTE, kubeconfig="kc1")
        c2 = K8sCluster(id=2, name="c2", type=K8sClusterType.REMOTE, kubeconfig="kc2")

        def _fake_client(cluster):
            v1 = MagicMock()
            name = "cluster-a" if cluster.id == 1 else "cluster-b"
            v1.read_namespaced_config_map.return_value = SimpleNamespace(
                data={"cluster-name": name}
            )
            v1.read_namespaced_secret.side_effect = ApiException(status=404)
            return v1

        with patch(
            "citadel.service.project.network._build_core_v1_client",
            side_effect=_fake_client,
        ):
            result = await check_cilium_clustermesh_connectivity(c1, c2)
        assert result["connected"] is False
        assert "not in the same Cilium ClusterMesh" in result["reason"]

    @pytest.mark.asyncio
    async def test_missing_cilium_config_returns_false(self):
        """If cilium-config ConfigMap is missing, return connected=False."""
        c1 = K8sCluster(id=1, name="c1", type=K8sClusterType.REMOTE, kubeconfig="kc1")
        c2 = K8sCluster(id=2, name="c2", type=K8sClusterType.REMOTE, kubeconfig="kc2")

        def _fake_client(cluster):
            v1 = MagicMock()
            v1.read_namespaced_config_map.side_effect = ApiException(status=404)
            v1.read_namespaced_secret.side_effect = ApiException(status=404)
            return v1

        with patch(
            "citadel.service.project.network._build_core_v1_client",
            side_effect=_fake_client,
        ):
            result = await check_cilium_clustermesh_connectivity(c1, c2)
        assert result["connected"] is False
        assert "Cilium is not detected" in result["reason"]

    @pytest.mark.asyncio
    async def test_unreachable_cluster_returns_none(self):
        """Connection errors should return connected=None (unverified)."""
        c1 = K8sCluster(id=1, name="c1", type=K8sClusterType.REMOTE, kubeconfig="kc1")
        c2 = K8sCluster(id=2, name="c2", type=K8sClusterType.REMOTE, kubeconfig="kc2")

        with patch(
            "citadel.service.project.network._build_core_v1_client",
            side_effect=RuntimeError("connection refused"),
        ):
            result = await check_cilium_clustermesh_connectivity(c1, c2)
        assert result["connected"] is None
        assert "Could not verify" in result["reason"]


class TestNetworkPolicyManifestRendering:
    """Tests for Jinja2 rendering of the default NetworkPolicy."""

    @pytest.mark.asyncio
    async def test_default_manifest_isolates_ingress_only(self, client: TestClient):
        """Without a config row, project defaults to Ingress-only namespace isolation."""
        async with AsyncSession(get_engine()) as session:
            cluster = K8sCluster(
                name="net-c1",
                title="Net C1",
                type=K8sClusterType.REMOTE,
                kubeconfig="apiVersion: v1\nkind: Config\n",
            )
            session.add(cluster)
            await session.flush()

            project = Project(
                name="proj-alpha",
                title="Alpha",
                k8s_namespace="proj-alpha",
                k8s_cluster_id=cluster.id,
            )
            session.add(project)
            await session.flush()

            manifest, note = await render_project_integration_manifest(
                session, project, "network_policy"
            )
            assert note is None
            assert all(line.strip() for line in manifest.splitlines())
            doc = yaml.safe_load(manifest)
            assert doc["kind"] == "NetworkPolicy"
            assert doc["metadata"]["name"] == NETWORK_POLICY_NAME
            assert doc["metadata"]["namespace"] == "proj-alpha"
            assert doc["spec"]["podSelector"] == {}
            assert doc["spec"]["policyTypes"] == ["Ingress"]

            ingress_rules = doc["spec"]["ingress"]
            # First rule allows same namespace pods
            assert ingress_rules[0] == {"from": [{"podSelector": {}}]}
            # Second rule allows core system namespaces
            sys_selectors = ingress_rules[1]["from"]
            sys_names = [
                s["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"]
                for s in sys_selectors
            ]
            for expected_sys in DEFAULT_SYSTEM_NAMESPACES:
                assert expected_sys in sys_names

    @pytest.mark.asyncio
    async def test_manifest_disabled_returns_empty(self, client: TestClient):
        """When isolate_namespaces is False, render_project_integration_manifest returns empty."""
        async with AsyncSession(get_engine()) as session:
            cluster = K8sCluster(
                name="net-c2",
                title="Net C2",
                type=K8sClusterType.REMOTE,
                kubeconfig="apiVersion: v1\nkind: Config\n",
            )
            session.add(cluster)
            await session.flush()

            project = Project(
                name="proj-open",
                title="Open",
                k8s_namespace="proj-open",
                k8s_cluster_id=cluster.id,
            )
            session.add(project)
            await session.flush()

            cfg = ProjectNetworkConfig(
                project_id=project.id, isolate_namespaces=False
            )
            session.add(cfg)
            await session.flush()

            manifest, note = await render_project_integration_manifest(
                session, project, "network_policy"
            )
            assert manifest == ""
            assert "disabled" in (note or "").lower()

    def test_check_project_integrations_reports_network_policy_status(self):
        """check_project_integrations should report online/offline for network_policy."""
        core_v1 = MagicMock()
        core_v1.read_namespace.return_value = SimpleNamespace(
            status=SimpleNamespace(phase="Active")
        )
        custom_api = MagicMock()
        custom_api.get_namespaced_custom_object.return_value = {
            "metadata": {},
            "status": {"conditions": [{"type": "Ready", "status": "True"}]},
        }
        networking_v1 = MagicMock()
        networking_v1.read_namespaced_network_policy.return_value = SimpleNamespace()

        res = check_project_integrations(
            core_v1,
            custom_api,
            project_name="demo",
            namespace="demo",
            ingress_domain=None,
            secret_names=set(),
            ports_info=[],
            networking_v1=networking_v1,
        )
        assert res["network_policy"]["status"] == "online"

        networking_v1.read_namespaced_network_policy.side_effect = ApiException(
            status=404
        )
        res_missing = check_project_integrations(
            core_v1,
            custom_api,
            project_name="demo",
            namespace="demo",
            ingress_domain=None,
            secret_names=set(),
            ports_info=[],
            networking_v1=networking_v1,
        )
        assert res_missing["network_policy"]["status"] == "offline"


@pytest.fixture
def network_env(client: TestClient):
    """Create two clusters and three projects for network rule API tests."""
    c1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "mesh-c1",
            "title": "Mesh Cluster 1",
            "type": "remote",
            "kubeconfig": "apiVersion: v1\nkind: Config\n",
        },
    ).json()["data"]
    c2 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "mesh-c2",
            "title": "Mesh Cluster 2",
            "type": "remote",
            "kubeconfig": "apiVersion: v1\nkind: Config\n",
        },
    ).json()["data"]
    p1 = client.post(
        "/api/v1/projects",
        json={
            "name": "alpha",
            "title": "Alpha Project",
            "k8s_cluster_id": c1["id"],
            "ingress_domain": "alpha.local",
        },
    ).json()["data"]
    p2 = client.post(
        "/api/v1/projects",
        json={
            "name": "beta",
            "title": "Beta Project",
            "k8s_cluster_id": c1["id"],
            "ingress_domain": "beta.local",
        },
    ).json()["data"]
    p3 = client.post(
        "/api/v1/projects",
        json={
            "name": "gamma",
            "title": "Gamma Remote",
            "k8s_cluster_id": c2["id"],
            "ingress_domain": "gamma.local",
        },
    ).json()["data"]
    return {"c1": c1, "c2": c2, "p1": p1, "p2": p2, "p3": p3}


class TestNetworkRulesAPI:
    """API tests for /api/v1/projects/{id}/_network-rules endpoints."""

    def test_get_default_network_rules(self, client: TestClient, network_env):
        """GET /_network-rules returns default isolated config, available projects, and YAML."""
        p1 = network_env["p1"]
        with patch(
            "citadel.service.project.network_views.read_live_network_policy_status",
            new=AsyncMock(return_value={"status": "online", "message": "Applied"}),
        ):
            res = client.get(f"/api/v1/projects/{p1['id']}/_network-rules")
        assert res.status_code == 200
        body = res.json()
        assert body["config"]["isolate_namespaces"] is True
        assert body["config"]["policy_name"] == NETWORK_POLICY_NAME
        assert body["rules"] == []
        available_names = {p["name"] for p in body["available_projects"]}
        assert available_names == {"beta", "gamma"}
        assert "citadel-project-network-isolation" in body["effective_policy_yaml"]

    def test_create_update_delete_project_and_custom_rules(
        self, client: TestClient, network_env
    ):
        """Full lifecycle for same-cluster project rule and custom namespace rule."""
        p1, p2 = network_env["p1"], network_env["p2"]
        with patch(
            "citadel.service.project.network_views.apply_manifest_to_cluster",
            new=AsyncMock(return_value=None),
        ):
            # Add same-cluster project rule
            r1 = client.post(
                f"/api/v1/projects/{p1['id']}/_network-rules",
                json={
                    "source_project_id": p2["id"],
                    "protocol": "TCP",
                    "port": 5432,
                    "description": "Allow Beta to Postgres",
                },
            )
            assert r1.status_code == 200
            rule_data = r1.json()["rule"]
            assert rule_data["source_namespace"] == "beta"
            assert rule_data["source_type"] == "project"
            assert rule_data["is_cross_cluster"] is False
            assert r1.json()["applied"] is True

            # Duplicate rule rejected
            dup = client.post(
                f"/api/v1/projects/{p1['id']}/_network-rules",
                json={
                    "source_project_id": p2["id"],
                    "protocol": "TCP",
                    "port": 5432,
                },
            )
            assert dup.status_code == 409

            # Add custom arbitrary namespace rule
            r2 = client.post(
                f"/api/v1/projects/{p1['id']}/_network-rules",
                json={
                    "source_namespace": "external-bi",
                    "protocol": "ANY",
                    "description": "External BI namespace",
                },
            )
            assert r2.status_code == 200
            custom_rule = r2.json()["rule"]
            assert custom_rule["source_type"] == "custom"
            assert custom_rule["source_namespace"] == "external-bi"

            # Patch rule (disable + update description)
            upd = client.patch(
                f"/api/v1/projects/{p1['id']}/_network-rules/{rule_data['id']}",
                json={"enabled": False, "description": "Temporarily paused"},
            )
            assert upd.status_code == 200
            assert upd.json()["rule"]["enabled"] is False
            assert upd.json()["rule"]["description"] == "Temporarily paused"

            # Delete custom rule
            dele = client.delete(
                f"/api/v1/projects/{p1['id']}/_network-rules/{custom_rule['id']}"
            )
            assert dele.status_code == 200
            assert dele.json()["deleted"] is True

    def test_cross_cluster_mesh_validation_blocks_when_not_peered(
        self, client: TestClient, network_env
    ):
        """Cross-cluster rule must be rejected with 400 when clusters are not in same Cilium mesh."""
        p1, p3 = network_env["p1"], network_env["p3"]
        with patch(
            "citadel.service.project.network_views.check_cilium_clustermesh_connectivity",
            new=AsyncMock(
                return_value={
                    "connected": False,
                    "reason": "Cluster 'mesh-c2' is not in the same Cilium ClusterMesh as 'mesh-c1'.",
                    "current_mesh_name": "c1",
                    "source_mesh_name": "c2",
                }
            ),
        ):
            res = client.post(
                f"/api/v1/projects/{p1['id']}/_network-rules",
                json={"source_project_id": p3["id"], "protocol": "ANY"},
            )
        assert res.status_code == 400
        assert "ClusterMesh" in res.json()["detail"]

    def test_cross_cluster_mesh_validation_allows_when_peered(
        self, client: TestClient, network_env
    ):
        """Cross-cluster rule succeeds when Cilium ClusterMesh peering is confirmed."""
        p1, p3 = network_env["p1"], network_env["p3"]
        with (
            patch(
                "citadel.service.project.network_views.check_cilium_clustermesh_connectivity",
                new=AsyncMock(
                    return_value={
                        "connected": True,
                        "reason": "Connected via Cilium ClusterMesh.",
                        "current_mesh_name": "c1",
                        "source_mesh_name": "c2",
                    }
                ),
            ),
            patch(
                "citadel.service.project.network_views.apply_manifest_to_cluster",
                new=AsyncMock(return_value=None),
            ),
        ):
            res = client.post(
                f"/api/v1/projects/{p1['id']}/_network-rules",
                json={"source_project_id": p3["id"], "protocol": "TCP", "port": 9092},
            )
        assert res.status_code == 200
        body = res.json()
        assert body["rule"]["is_cross_cluster"] is True
        assert body["rule"]["source_cluster_name"] == "mesh-c2"
        assert body["mesh_validation"]["connected"] is True

    def test_negative_validations(self, client: TestClient, network_env):
        """Self-whitelist, invalid namespace, invalid protocol, and invalid port are rejected."""
        p1 = network_env["p1"]
        # Self project
        assert (
            client.post(
                f"/api/v1/projects/{p1['id']}/_network-rules",
                json={"source_project_id": p1["id"]},
            ).status_code
            == 400
        )
        # Self namespace
        assert (
            client.post(
                f"/api/v1/projects/{p1['id']}/_network-rules",
                json={"source_namespace": "alpha"},
            ).status_code
            == 400
        )
        # Invalid namespace label
        assert (
            client.post(
                f"/api/v1/projects/{p1['id']}/_network-rules",
                json={"source_namespace": "BAD_NAMESPACE!"},
            ).status_code
            == 400
        )
        # Invalid protocol
        assert (
            client.post(
                f"/api/v1/projects/{p1['id']}/_network-rules",
                json={"source_namespace": "valid-ns", "protocol": "ICMP"},
            ).status_code
            == 400
        )
        # Out-of-range port
        assert (
            client.post(
                f"/api/v1/projects/{p1['id']}/_network-rules",
                json={"source_namespace": "valid-ns", "protocol": "TCP", "port": 70000},
            ).status_code
            == 400
        )

    def test_toggle_isolation_config(self, client: TestClient, network_env):
        """PUT /_network-rules/config toggles isolation and calls delete when disabling."""
        p1 = network_env["p1"]
        with patch(
            "citadel.service.project.network_views.delete_network_policy_from_cluster",
            new=AsyncMock(return_value=None),
        ) as mock_del:
            res = client.put(
                f"/api/v1/projects/{p1['id']}/_network-rules/config",
                json={"isolate_namespaces": False},
            )
        assert res.status_code == 200
        assert res.json()["config"]["isolate_namespaces"] is False
        assert res.json()["applied"] is True
        mock_del.assert_awaited_once()
