# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Unit tests for project-scoped WireGuard VPN helpers and configuration rendering."""

import base64
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from kubernetes.client.exceptions import ApiException

from citadel.service.project.vpn import (
    WIREGUARD_SECRET_NAME,
    allocate_next_peer_ip,
    allocate_next_project_subnet,
    detect_cluster_network,
    generate_peer_bearer_token,
    generate_preshared_key,
    generate_wireguard_keypair,
    generate_ws_path_prefix,
    hash_bearer_token,
    render_client_profile_yaml,
    render_server_config_bundle,
    sync_wireguard_secret,
    validate_cidr,
    validate_wireguard_public_key,
)
from citadel.service.project.vpn_model import ProjectVpnConfig, ProjectVpnPeer


class TestWireGuardKeyHelpers:
    """Tests for WireGuard keypair, PSK, and bearer token helpers."""

    def test_generate_wireguard_keypair_valid_x25519(self):
        """Generated private key should derive the exact returned public key."""
        priv_b64, pub_b64 = generate_wireguard_keypair()
        priv_raw = base64.b64decode(priv_b64)
        pub_raw = base64.b64decode(pub_b64)

        assert len(priv_raw) == 32
        assert len(pub_raw) == 32

        derived = (
            X25519PrivateKey.from_private_bytes(priv_raw)
            .public_key()
            .public_bytes(Encoding.Raw, PublicFormat.Raw)
        )
        assert derived == pub_raw

    def test_generate_preshared_key_32_bytes(self):
        """Generated preshared key should decode to 32 random bytes."""
        psk = generate_preshared_key()
        assert len(base64.b64decode(psk)) == 32

    def test_generate_peer_bearer_token_and_hash(self):
        """Bearer tokens should start with cvpn_ and hash deterministically with SHA-256."""
        token = generate_peer_bearer_token()
        assert token.startswith("cvpn_")
        digest = hash_bearer_token(token)
        assert len(digest) == 64
        assert digest == hash_bearer_token(token)
        assert digest != hash_bearer_token(generate_peer_bearer_token())

    def test_generate_ws_path_prefix_hex(self):
        """WS path prefix should be URL-safe non-empty hex."""
        prefix = generate_ws_path_prefix()
        assert len(prefix) >= 24
        int(prefix, 16)

    def test_validate_wireguard_public_key_accepts_valid(self):
        """Valid 32-byte base64 key should pass validation."""
        _, pub = generate_wireguard_keypair()
        assert validate_wireguard_public_key(pub) == pub

    @pytest.mark.parametrize(
        "bad_key",
        [
            "",
            "not-a-valid-key",
            base64.b64encode(b"short").decode("ascii"),
            base64.b64encode(b"x" * 64).decode("ascii"),
        ],
    )
    def test_validate_wireguard_public_key_rejects_invalid(self, bad_key):
        """Invalid or wrong-length keys must raise ValueError."""
        with pytest.raises(ValueError):
            validate_wireguard_public_key(bad_key)

    def test_validate_cidr_valid_and_invalid(self):
        """CIDR validator should normalize valid networks and reject malformed ones."""
        assert validate_cidr("10.250.1.0/24") == "10.250.1.0/24"
        assert validate_cidr("10.250.1.5/24") == "10.250.1.0/24"
        with pytest.raises(ValueError):
            validate_cidr("999.0.0.0/24")
        with pytest.raises(ValueError):
            validate_cidr("not-a-cidr")


class TestAllocationHelpers:
    """Tests for cluster subnet and peer IP allocation."""

    def test_allocate_next_project_subnet_picks_first_free(self):
        """Allocator should start at 10.250.1.0/24 and skip already-assigned subnets."""
        assert allocate_next_project_subnet(set()) == "10.250.1.0/24"
        assert (
            allocate_next_project_subnet({"10.250.1.0/24", "10.250.2.0/24"})
            == "10.250.3.0/24"
        )
        assert (
            allocate_next_project_subnet({"10.250.1.0/24", "10.250.3.0/24"})
            == "10.250.2.0/24"
        )

    def test_allocate_next_project_subnet_exhausted(self):
        """Allocator should raise ValueError when all 1..254 slots are occupied."""
        full = {f"10.250.{i}.0/24" for i in range(1, 255)}
        with pytest.raises(ValueError, match="No free VPN /24 subnet"):
            allocate_next_project_subnet(full)

    def test_allocate_next_peer_ip_skips_server_and_reserved(self):
        """Peer allocator should skip .0, .1 (server), and .255 (broadcast)."""
        assert allocate_next_peer_ip("10.250.1.0/24", set()) == "10.250.1.2"
        assert (
            allocate_next_peer_ip("10.250.1.0/24", {"10.250.1.2", "10.250.1.3"})
            == "10.250.1.4"
        )

    def test_allocate_next_peer_ip_exhausted(self):
        """Peer allocator should raise ValueError when subnet has no free host IPs."""
        used = {f"10.250.1.{i}" for i in range(2, 255)}
        with pytest.raises(ValueError, match="No free IP addresses"):
            allocate_next_peer_ip("10.250.1.0/24", used)


class TestConfigRendering:
    """Tests for server config bundle and client YAML profile rendering."""

    def test_render_server_config_bundle_filters_disabled_and_expired(self):
        """Only enabled and non-expired peers should appear in wg0.conf and token hashes."""
        server_priv, server_pub = generate_wireguard_keypair()
        _, active_pub = generate_wireguard_keypair()
        _, disabled_pub = generate_wireguard_keypair()
        _, expired_pub = generate_wireguard_keypair()

        now = datetime.now(timezone.utc)
        raw_active_token = generate_peer_bearer_token()
        active_hash = hash_bearer_token(raw_active_token)
        disabled_hash = hash_bearer_token(generate_peer_bearer_token())
        expired_hash = hash_bearer_token(generate_peer_bearer_token())

        cfg = ProjectVpnConfig(
            project_id=1,
            enabled=True,
            vpn_subnet="10.250.1.0/24",
            server_public_key=server_pub,
        )
        peers = [
            ProjectVpnPeer(
                project_id=1,
                name="active-laptop",
                assigned_ip="10.250.1.2",
                public_key=active_pub,
                bearer_token_hash=active_hash,
                enabled=True,
                expires_at=now + timedelta(days=7),
            ),
            ProjectVpnPeer(
                project_id=1,
                name="disabled-laptop",
                assigned_ip="10.250.1.3",
                public_key=disabled_pub,
                bearer_token_hash=disabled_hash,
                enabled=False,
                expires_at=now + timedelta(days=7),
            ),
            ProjectVpnPeer(
                project_id=1,
                name="expired-laptop",
                assigned_ip="10.250.1.4",
                public_key=expired_pub,
                bearer_token_hash=expired_hash,
                enabled=True,
                expires_at=now - timedelta(minutes=5),
            ),
        ]

        bundle = render_server_config_bundle(
            config=cfg,
            server_private_key=server_priv,
            ws_path_prefix="abc123def456",
            peers=peers,
            peer_psks={},
            now=now,
        )

        wg_conf = bundle["wg0.conf"]
        assert f"PrivateKey = {server_priv}" in wg_conf
        assert "Address = 10.250.1.1/24" in wg_conf
        assert active_pub in wg_conf
        assert "10.250.1.2/32" in wg_conf
        assert disabled_pub not in wg_conf
        assert expired_pub not in wg_conf

        tokens = bundle["tokens"]
        assert active_hash in tokens
        assert disabled_hash not in tokens
        assert expired_hash not in tokens
        assert raw_active_token not in str(bundle)
        assert bundle["ws_path_prefix"] == "abc123def456"

    def test_render_client_profile_yaml_contains_ca_and_wss_url(self):
        """Client profile YAML should be self-contained and valid YAML."""
        client_priv, _ = generate_wireguard_keypair()
        _, server_pub = generate_wireguard_keypair()
        ca_pem = "-----BEGIN CERTIFICATE-----\nTESTCA\n-----END CERTIFICATE-----\n"

        raw_yaml = render_client_profile_yaml(
            project_name="demo",
            namespace="demo",
            peer_name="dev-laptop",
            wss_url="wss://vpn.demo.example.com/a1b2c3/ws",
            ca_cert_pem=ca_pem,
            peer_token="cvpn_secret_once",
            client_private_key=client_priv,
            assigned_ip="10.250.1.2",
            server_public_key=server_pub,
            preshared_key=None,
            allowed_ips=["10.96.0.0/12", "10.244.0.0/16"],
            dns_ips=["10.96.0.10"],
        )

        parsed = yaml.safe_load(raw_yaml)
        assert parsed["version"] == 1
        assert parsed["project"] == "demo"
        assert parsed["peer"] == "dev-laptop"
        assert parsed["server"]["url"] == "wss://vpn.demo.example.com/a1b2c3/ws"
        assert parsed["server"]["peer_token"] == "cvpn_secret_once"
        assert "TESTCA" in parsed["server"]["ca_cert_pem"]
        assert parsed["wireguard"]["private_key"] == client_priv
        assert parsed["wireguard"]["address"] == "10.250.1.2/32"
        assert parsed["wireguard"]["server_public_key"] == server_pub
        assert "demo.svc.cluster.local" in parsed["wireguard"]["search_domains"]
        assert parsed["wireguard"]["allowed_ips"] == ["10.96.0.0/12", "10.244.0.0/16"]


class TestK8sHelpers:
    """Tests for cluster network detection and Kubernetes Secret syncing."""

    def test_detect_cluster_network_from_k8s_api(self):
        """Should discover kube-dns IP, pod CIDRs, and infer service CIDR."""
        core_v1 = MagicMock()
        core_v1.read_namespaced_service.side_effect = [
            SimpleNamespace(spec=SimpleNamespace(cluster_ip="10.96.0.10")),
            SimpleNamespace(spec=SimpleNamespace(cluster_ip="10.96.0.1")),
        ]
        core_v1.list_node.return_value = SimpleNamespace(
            items=[SimpleNamespace(spec=SimpleNamespace(pod_cidr="10.244.0.0/24"))]
        )

        info = detect_cluster_network(core_v1)
        assert info["dns_ip"] == "10.96.0.10"
        assert info["pod_cidr"] == "10.244.0.0/16"
        assert info["service_cidr"] == "10.96.0.0/12"

    def test_sync_wireguard_secret_creates_when_missing(self):
        """Should create Secret when Kubernetes returns 404."""
        core_v1 = MagicMock()
        core_v1.read_namespaced_secret.side_effect = ApiException(status=404)

        sync_wireguard_secret(
            core_v1,
            namespace="demo",
            bundle={"wg0.conf": "[Interface]", "tokens": {}},
        )
        core_v1.create_namespaced_secret.assert_called_once()
        args, kwargs = core_v1.create_namespaced_secret.call_args
        assert kwargs["namespace"] == "demo"
        assert kwargs["body"].metadata.name == WIREGUARD_SECRET_NAME

    def test_sync_wireguard_secret_replaces_when_existing(self):
        """Should replace Secret when it already exists."""
        core_v1 = MagicMock()
        core_v1.read_namespaced_secret.return_value = MagicMock()

        sync_wireguard_secret(
            core_v1,
            namespace="demo",
            bundle={"wg0.conf": "[Interface]", "tokens": {}},
        )
        core_v1.replace_namespaced_secret.assert_called_once()
        args, kwargs = core_v1.replace_namespaced_secret.call_args
        assert kwargs["name"] == WIREGUARD_SECRET_NAME
        assert kwargs["namespace"] == "demo"
