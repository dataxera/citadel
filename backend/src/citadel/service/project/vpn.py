# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Pure helper functions for project-scoped WireGuard VPN over HTTPS/WSS."""

import base64
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import logging
import secrets
from typing import Any

import yaml
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from citadel.service.project.vpn_model import ProjectVpnConfig, ProjectVpnPeer

logger = logging.getLogger(__name__)

WIREGUARD_SECRET_NAME = "citadel-wireguard-config"
WIREGUARD_LISTEN_PORT = 51820
DEFAULT_SERVICE_CIDR = "10.96.0.0/12"
DEFAULT_POD_CIDR = "10.244.0.0/16"
DEFAULT_DNS_IP = "10.96.0.10"


def generate_wireguard_keypair() -> tuple[str, str]:
    """Generate a base64-encoded X25519 (private_key, public_key) pair for WireGuard."""
    priv = X25519PrivateKey.generate()
    priv_bytes = priv.private_bytes(
        encoding=Encoding.Raw,
        format=PrivateFormat.Raw,
        encryption_algorithm=NoEncryption(),
    )
    pub_bytes = priv.public_key().public_bytes(
        encoding=Encoding.Raw,
        format=PublicFormat.Raw,
    )
    return (
        base64.b64encode(priv_bytes).decode("ascii"),
        base64.b64encode(pub_bytes).decode("ascii"),
    )


def generate_preshared_key() -> str:
    """Generate a 32-byte random WireGuard preshared key in base64."""
    return base64.b64encode(secrets.token_bytes(32)).decode("ascii")


def generate_peer_bearer_token() -> str:
    """Generate a high-entropy bearer token for WebSocket tunnel authentication."""
    return f"cvpn_{secrets.token_urlsafe(32)}"


def hash_bearer_token(token: str) -> str:
    """Return the lowercase SHA-256 hex digest of a peer bearer token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_ws_path_prefix() -> str:
    """Generate a random hex path prefix protecting a project's WebSocket endpoint."""
    return secrets.token_hex(16)


def validate_wireguard_public_key(key: str) -> str:
    """Validate that a string is a base64-encoded 32-byte WireGuard public key."""
    cleaned = (key or "").strip()
    if not cleaned:
        raise ValueError("WireGuard public key cannot be empty")
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except Exception as exc:
        raise ValueError("WireGuard public key must be valid base64") from exc
    if len(raw) != 32:
        raise ValueError("WireGuard public key must decode to exactly 32 bytes")
    return cleaned


def validate_cidr(cidr: str) -> str:
    """Validate and normalize an IPv4 CIDR string."""
    try:
        net = ipaddress.ip_network((cidr or "").strip(), strict=False)
    except ValueError as exc:
        raise ValueError(f"Invalid CIDR '{cidr}': {exc}") from exc
    if net.version != 4:
        raise ValueError(f"Only IPv4 CIDRs are supported, got '{cidr}'")
    return str(net)


def allocate_next_project_subnet(used_subnets: set[str]) -> str:
    """Allocate the first free 10.250.<slot>.0/24 subnet for a cluster project."""
    normalized = set()
    for raw in used_subnets:
        try:
            normalized.add(validate_cidr(raw))
        except ValueError:
            continue
    for slot in range(1, 255):
        candidate = f"10.250.{slot}.0/24"
        if candidate not in normalized:
            return candidate
    raise ValueError("No free VPN /24 subnet remaining in 10.250.0.0/16")


def allocate_next_peer_ip(subnet: str, used_ips: set[str]) -> str:
    """Allocate the next free host IP inside the project's VPN subnet, skipping .1."""
    net = ipaddress.ip_network(validate_cidr(subnet), strict=False)
    hosts = list(net.hosts())
    # Reserve first usable IP (.1) for the WireGuard server interface.
    for host in hosts[1:]:
        ip_str = str(host)
        if ip_str not in used_ips:
            return ip_str
    raise ValueError(f"No free IP addresses remaining in subnet {net}")


def is_peer_active(peer: ProjectVpnPeer, now: datetime | None = None) -> bool:
    """Return True when a peer is enabled and not past its expires_at timestamp."""
    if not peer.enabled:
        return False
    if peer.expires_at is None:
        return True
    ref = now or datetime.now(timezone.utc)
    expires = peer.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires > ref


def render_server_config_bundle(
    *,
    config: ProjectVpnConfig,
    server_private_key: str,
    ws_path_prefix: str,
    peers: list[ProjectVpnPeer],
    peer_psks: dict[int, str],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Render the wg0.conf and peer token hash bundle stored in the project K8s Secret."""
    ref = now or datetime.now(timezone.utc)
    net = ipaddress.ip_network(validate_cidr(config.vpn_subnet), strict=False)
    server_ip = str(next(net.hosts()))

    lines = [
        "[Interface]",
        f"Address = {server_ip}/{net.prefixlen}",
        f"ListenPort = {WIREGUARD_LISTEN_PORT}",
        f"PrivateKey = {server_private_key}",
    ]

    tokens: dict[str, dict[str, Any]] = {}
    for peer in peers:
        if not is_peer_active(peer, now=ref):
            continue
        lines.extend(
            [
                "",
                f"# peer: {peer.name}",
                "[Peer]",
                f"PublicKey = {peer.public_key}",
                f"AllowedIPs = {peer.assigned_ip}/32",
            ]
        )
        psk = peer_psks.get(peer.id) if peer.id is not None else None
        if psk:
            lines.append(f"PresharedKey = {psk}")

        tokens[peer.bearer_token_hash] = {
            "peer_name": peer.name,
            "assigned_ip": peer.assigned_ip,
            "expires_at": peer.expires_at.isoformat() if peer.expires_at else None,
        }

    return {
        "wg0.conf": "\n".join(lines) + "\n",
        "ws_path_prefix": ws_path_prefix,
        "tokens": tokens,
        "updated_at": ref.isoformat(),
    }


def render_client_profile_yaml(
    *,
    project_name: str,
    namespace: str,
    peer_name: str,
    wss_url: str,
    ca_cert_pem: str | None,
    peer_token: str,
    client_private_key: str | None,
    assigned_ip: str,
    server_public_key: str,
    preshared_key: str | None,
    allowed_ips: list[str],
    dns_ips: list[str],
) -> str:
    """Render a self-contained YAML profile for the citadel-vpn single-binary client."""
    profile: dict[str, Any] = {
        "version": 1,
        "project": project_name,
        "peer": peer_name,
        "server": {
            "url": wss_url,
            "peer_token": peer_token,
            "ca_cert_pem": ca_cert_pem or "",
        },
        "wireguard": {
            "private_key": client_private_key or "",
            "address": f"{assigned_ip}/32",
            "server_public_key": server_public_key,
            "preshared_key": preshared_key or "",
            "allowed_ips": allowed_ips,
            "dns": dns_ips,
            "search_domains": [
                f"{namespace}.svc.cluster.local",
                "svc.cluster.local",
                "cluster.local",
            ],
            "persistent_keepalive": 25,
        },
    }
    return yaml.safe_dump(profile, sort_keys=False)


def detect_cluster_network(core_v1) -> dict[str, str]:
    """Best-effort discovery of CoreDNS ClusterIP, Pod CIDR, and Service CIDR."""
    dns_ip = DEFAULT_DNS_IP
    service_cidr = DEFAULT_SERVICE_CIDR
    pod_cidr = DEFAULT_POD_CIDR

    try:
        dns_svc = core_v1.read_namespaced_service(
            name="kube-dns", namespace="kube-system"
        )
        if getattr(dns_svc.spec, "cluster_ip", None):
            dns_ip = dns_svc.spec.cluster_ip
    except Exception as exc:
        logger.debug("Could not read kube-dns service ClusterIP: %s", exc)

    try:
        api_svc = core_v1.read_namespaced_service(
            name="kubernetes", namespace="default"
        )
        k8s_ip = getattr(api_svc.spec, "cluster_ip", None)
        if k8s_ip:
            service_cidr = str(
                ipaddress.ip_network(f"{k8s_ip}/12", strict=False)
            )
    except Exception as exc:
        logger.debug("Could not infer service CIDR from kubernetes service: %s", exc)

    try:
        nodes = core_v1.list_node()
        for node in getattr(nodes, "items", []) or []:
            node_pod_cidr = getattr(node.spec, "pod_cidr", None)
            if node_pod_cidr:
                pod_cidr = str(
                    ipaddress.ip_network(
                        f"{node_pod_cidr.split('/')[0]}/16", strict=False
                    )
                )
                break
    except Exception as exc:
        logger.debug("Could not detect pod CIDR from cluster nodes: %s", exc)

    return {
        "dns_ip": dns_ip,
        "service_cidr": service_cidr,
        "pod_cidr": pod_cidr,
    }


def read_project_ca_cert_pem(core_v1, namespace: str, project_name: str) -> str | None:
    """Read the project's Envoy TLS CA/certificate PEM from Kubernetes Secrets if present."""
    secret_name = f"envoy-{project_name}"
    try:
        secret = core_v1.read_namespaced_secret(name=secret_name, namespace=namespace)
        data = secret.data or {}
        ca_b64 = data.get("ca.crt") or data.get("tls.crt")
        if ca_b64:
            return base64.b64decode(ca_b64).decode("utf-8")
    except Exception as exc:
        logger.debug(
            "Could not read CA cert from secret %s/%s: %s",
            namespace,
            secret_name,
            exc,
        )
    return None


def sync_wireguard_secret(
    core_v1,
    *,
    namespace: str,
    bundle: dict[str, Any],
    secret_name: str = WIREGUARD_SECRET_NAME,
) -> None:
    """Create or replace the Citadel-managed WireGuard configuration Secret."""
    string_data = {
        "config.json": json.dumps(bundle, indent=2),
        "wg0.conf": bundle["wg0.conf"],
    }
    body = client.V1Secret(
        api_version="v1",
        kind="Secret",
        metadata=client.V1ObjectMeta(
            name=secret_name,
            namespace=namespace,
            labels={"manager": "citadel", "app": "citadel-wireguard"},
        ),
        type="Opaque",
        string_data=string_data,
    )
    try:
        core_v1.read_namespaced_secret(name=secret_name, namespace=namespace)
        core_v1.replace_namespaced_secret(
            name=secret_name, namespace=namespace, body=body
        )
    except ApiException as exc:
        if exc.status == 404:
            core_v1.create_namespaced_secret(namespace=namespace, body=body)
        else:
            raise
