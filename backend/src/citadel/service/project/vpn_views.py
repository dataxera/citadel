# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Custom API views for project-scoped WireGuard VPN over HTTPS/WSS."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import tempfile
from typing import Any, Optional

from fastapi import Depends, HTTPException
from kubernetes import client, config as k8s_config
from pydantic import BaseModel, Field
from sqlmodel import select

from citadel.crypto import EncryptionError, decrypt_password, encrypt_password
from citadel.fw.model import ts_now
from citadel.fw.permission import has_permission, require
from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterType
from citadel.service.k8s_cluster.service import resolve_effective_cluster_domain
from citadel.service.project.model import Project
from citadel.service.project.permission import View, VpnManage
from citadel.service.project.service import ProjectService
from citadel.service.project.vpn import (
    DEFAULT_DNS_IP,
    DEFAULT_POD_CIDR,
    DEFAULT_SERVICE_CIDR,
    WIREGUARD_SECRET_NAME,
    allocate_next_peer_ip,
    allocate_next_project_subnet,
    detect_cluster_network,
    generate_peer_bearer_token,
    generate_preshared_key,
    generate_wireguard_keypair,
    generate_ws_path_prefix,
    hash_bearer_token,
    is_peer_active,
    read_project_ca_cert_pem,
    render_client_profile_yaml,
    render_server_config_bundle,
    sync_wireguard_secret,
    validate_cidr,
    validate_wireguard_public_key,
)
from citadel.service.project.vpn_model import ProjectVpnConfig, ProjectVpnPeer

logger = logging.getLogger(__name__)

TTL_PRESETS_HOURS: dict[str, int | None] = {
    "24h": 24,
    "7d": 24 * 7,
    "30d": 24 * 30,
    "90d": 24 * 90,
    "never": None,
}

VPN_CLIENT_BINARIES = [
    {"os": "linux", "arch": "amd64", "filename": "citadel-vpn-linux-amd64.tar.gz", "label": "Linux (x86_64)"},
    {"os": "linux", "arch": "arm64", "filename": "citadel-vpn-linux-arm64.tar.gz", "label": "Linux (ARM64)"},
    {"os": "darwin", "arch": "amd64", "filename": "citadel-vpn-darwin-amd64.tar.gz", "label": "macOS (Intel)"},
    {"os": "darwin", "arch": "arm64", "filename": "citadel-vpn-darwin-arm64.tar.gz", "label": "macOS (Apple Silicon)"},
    {"os": "windows", "arch": "amd64", "filename": "citadel-vpn-windows-amd64.zip", "label": "Windows (x86_64)"},
]


class VpnConfigUpdatePayload(BaseModel):
    """Payload for enabling/disabling or updating project VPN settings."""

    enabled: Optional[bool] = None
    vpn_subnet: Optional[str] = None
    service_cidr: Optional[str] = None
    pod_cidr: Optional[str] = None
    dns_ip: Optional[str] = None
    isolate_namespace: Optional[bool] = None
    extra_allowed_ips: Optional[list[str]] = None


class VpnPeerCreatePayload(BaseModel):
    """Payload for registering a new VPN peer device."""

    name: str = Field(..., min_length=1, max_length=128)
    public_key: Optional[str] = None
    ttl: str = Field(default="30d")
    use_preshared_key: bool = Field(default=True)


class VpnPeerUpdatePayload(BaseModel):
    """Payload for updating an existing VPN peer."""

    enabled: Optional[bool] = None
    ttl: Optional[str] = None


def _get_request_user(svc: ProjectService) -> Any | None:
    """Return the authenticated user attached to the FastAPI request state."""
    return getattr(getattr(svc, "request", None), "state", None) and getattr(
        svc.request.state, "user", None
    )


def _load_core_v1(cluster: K8sCluster):
    """Instantiate a Kubernetes CoreV1Api client for the given cluster."""
    if cluster.type == K8sClusterType.IN_CLUSTER:
        k8s_config.load_incluster_config()
        return client.CoreV1Api()
    if not cluster.kubeconfig:
        raise ValueError(f"Cluster '{cluster.name}' has no kubeconfig")
    with tempfile.NamedTemporaryFile(mode="w", delete=False) as kf:
        kf.write(cluster.kubeconfig)
        kf.flush()
        api_client = k8s_config.new_client_from_config(config_file=kf.name)
    return client.CoreV1Api(api_client=api_client)


def _resolve_expires_at(ttl: str) -> datetime | None:
    """Convert a TTL preset string into a timezone-aware UTC datetime or None."""
    key = (ttl or "30d").strip().lower()
    if key not in TTL_PRESETS_HOURS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid TTL '{ttl}'. Allowed presets: {', '.join(TTL_PRESETS_HOURS)}",
        )
    hours = TTL_PRESETS_HOURS[key]
    if hours is None:
        return None
    return datetime.now(timezone.utc) + timedelta(hours=hours)


async def _get_or_init_vpn_config(
    svc: ProjectService, project: Project, *, create_keys: bool = False
) -> ProjectVpnConfig | None:
    """Fetch existing ProjectVpnConfig or optionally create a new one with unique subnet."""
    res = await svc.session.exec(
        select(ProjectVpnConfig).where(ProjectVpnConfig.project_id == project.id)
    )
    cfg = res.first()
    if cfg is not None or not create_keys:
        return cfg

    # Collect existing VPN subnets used by other projects in the same cluster.
    cluster_projects_res = await svc.session.exec(
        select(Project.id).where(Project.k8s_cluster_id == project.k8s_cluster_id)
    )
    cluster_project_ids = list(cluster_projects_res.all())
    used_subnets: set[str] = set()
    if cluster_project_ids:
        subnet_res = await svc.session.exec(
            select(ProjectVpnConfig.vpn_subnet).where(
                ProjectVpnConfig.project_id.in_(cluster_project_ids)
            )
        )
        used_subnets = set(subnet_res.all())

    subnet = allocate_next_project_subnet(used_subnets)
    priv_key, pub_key = generate_wireguard_keypair()
    ws_prefix = generate_ws_path_prefix()

    cfg = ProjectVpnConfig(
        project_id=project.id,
        enabled=False,
        transport_mode="wss",
        ws_path_prefix=encrypt_password(ws_prefix),
        vpn_subnet=subnet,
        isolate_namespace=True,
        extra_allowed_ips=[],
        server_public_key=pub_key,
        server_private_key=encrypt_password(priv_key),
    )
    svc.session.add(cfg)
    await svc.session.flush()
    return cfg


def _decrypt_secret_field(value: str | None) -> str:
    """Decrypt a Fernet-encrypted config value safely."""
    if not value:
        return ""
    try:
        return decrypt_password(value)
    except EncryptionError:
        return value


async def _resolve_effective_vpn_domain(svc: ProjectService, project: Project) -> str | None:
    """Resolve the project's effective ingress domain for constructing vpn.<domain>."""
    if project.ingress_domain:
        return project.ingress_domain
    if not project.k8s_cluster_id:
        return None
    cluster = await svc.session.get(K8sCluster, project.k8s_cluster_id)
    if not cluster:
        return None
    return await resolve_effective_cluster_domain(svc.session, cluster)


async def _sync_project_vpn_secret(svc: ProjectService, project: Project, cfg: ProjectVpnConfig) -> bool:
    """Push the rendered WireGuard config and token hashes to Kubernetes Secret."""
    if not project.k8s_cluster_id:
        return False
    cluster = await svc.session.get(K8sCluster, project.k8s_cluster_id)
    if not cluster:
        return False
    namespace = project.k8s_namespace or project.name

    peers_res = await svc.session.exec(
        select(ProjectVpnPeer).where(ProjectVpnPeer.project_id == project.id)
    )
    peers = list(peers_res.all())
    peer_psks = {
        p.id: _decrypt_secret_field(p.preshared_key)
        for p in peers
        if p.id is not None and p.preshared_key
    }
    bundle = render_server_config_bundle(
        config=cfg,
        server_private_key=_decrypt_secret_field(cfg.server_private_key),
        ws_path_prefix=_decrypt_secret_field(cfg.ws_path_prefix),
        peers=peers,
        peer_psks=peer_psks,
    )

    def _apply() -> None:
        core_v1 = _load_core_v1(cluster)
        sync_wireguard_secret(
            core_v1,
            namespace=namespace,
            bundle=bundle,
            secret_name=WIREGUARD_SECRET_NAME,
        )

    try:
        await asyncio.to_thread(_apply)
        return True
    except Exception as exc:
        logger.warning("Failed to sync WireGuard secret for project %s: %s", project.name, exc)
        return False


def _serialize_peer(peer: ProjectVpnPeer, now: datetime) -> dict[str, Any]:
    """Serialize a ProjectVpnPeer without exposing any secret material."""
    status = "active"
    if not peer.enabled:
        status = "disabled"
    elif not is_peer_active(peer, now=now):
        status = "expired"
    return {
        "id": peer.id,
        "name": peer.name,
        "user_id": peer.user_id,
        "owner_username": peer.owner_username,
        "assigned_ip": peer.assigned_ip,
        "public_key": peer.public_key,
        "has_preshared_key": bool(peer.preshared_key),
        "enabled": peer.enabled,
        "status": status,
        "expires_at": peer.expires_at.isoformat() if peer.expires_at else None,
        "last_handshake_at": (
            peer.last_handshake_at.isoformat() if peer.last_handshake_at else None
        ),
        "created_at": peer.created_at.isoformat() if peer.created_at else None,
    }


def _serialize_config(
    cfg: ProjectVpnConfig | None,
    *,
    effective_domain: str | None,
    pod_status: dict[str, Any],
    detected_network: dict[str, str],
) -> dict[str, Any]:
    """Serialize VPN configuration with private keys and path prefix redacted."""
    ingress_host = f"vpn.{effective_domain}" if effective_domain else None
    if cfg is None:
        return {
            "enabled": False,
            "transport_mode": "wss",
            "ingress_host": ingress_host,
            "vpn_subnet": None,
            "service_cidr": None,
            "pod_cidr": None,
            "dns_ip": None,
            "isolate_namespace": True,
            "extra_allowed_ips": [],
            "server_public_key": None,
            "server_private_key": None,
            "ws_path_prefix": None,
            "detected_network": detected_network,
            "pod_status": pod_status,
        }
    return {
        "enabled": cfg.enabled,
        "transport_mode": cfg.transport_mode,
        "ingress_host": ingress_host,
        "vpn_subnet": cfg.vpn_subnet,
        "service_cidr": cfg.service_cidr,
        "pod_cidr": cfg.pod_cidr,
        "dns_ip": cfg.dns_ip,
        "isolate_namespace": cfg.isolate_namespace,
        "extra_allowed_ips": cfg.extra_allowed_ips or [],
        "server_public_key": cfg.server_public_key,
        "server_private_key": "__REDACTED__" if cfg.server_private_key else None,
        "ws_path_prefix": "__REDACTED__" if cfg.ws_path_prefix else None,
        "detected_network": detected_network,
        "pod_status": pod_status,
    }


@ProjectService.model_view("GET", "/_vpn", dependencies=[require(View)])
async def get_project_vpn_view(
    id: int,
    svc: ProjectService = Depends(ProjectService.get_service),
):
    """Return project VPN configuration (redacted), status, client downloads, and peers."""
    project = await svc.get(id)
    cfg = await _get_or_init_vpn_config(svc, project, create_keys=False)
    effective_domain = await _resolve_effective_vpn_domain(svc, project)

    is_vpn_admin = await has_permission(
        svc.request, VpnManage, context=project, session=svc.session
    )
    user = _get_request_user(svc)
    user_id = getattr(user, "id", None)

    stmt = select(ProjectVpnPeer).where(ProjectVpnPeer.project_id == project.id)
    if not is_vpn_admin and user_id is not None:
        stmt = stmt.where(ProjectVpnPeer.user_id == user_id)
    peers_res = await svc.session.exec(stmt.order_by(ProjectVpnPeer.created_at.desc()))
    now = datetime.now(timezone.utc)
    peers = [_serialize_peer(p, now) for p in peers_res.all()]

    pod_status: dict[str, Any] = {"status": "offline", "ready_replicas": 0}
    detected_network = {
        "dns_ip": DEFAULT_DNS_IP,
        "service_cidr": DEFAULT_SERVICE_CIDR,
        "pod_cidr": DEFAULT_POD_CIDR,
    }

    if cfg and cfg.enabled and project.k8s_cluster_id:
        cluster = await svc.session.get(K8sCluster, project.k8s_cluster_id)
        if cluster:
            namespace = project.k8s_namespace or project.name

            def _probe() -> tuple[dict[str, Any], dict[str, str]]:
                core_v1 = _load_core_v1(cluster)
                net = detect_cluster_network(core_v1)
                pods = core_v1.list_namespaced_pod(
                    namespace=namespace,
                    label_selector="app.kubernetes.io/component=citadel-wireguard",
                )
                ready = sum(
                    1
                    for pod in pods.items or []
                    if any(
                        cs.ready
                        for cs in (pod.status.container_statuses or [])
                    )
                )
                status = "online" if ready > 0 else ("pending" if pods.items else "offline")
                return ({"status": status, "ready_replicas": ready}, net)

            try:
                pod_status, detected_network = await asyncio.to_thread(_probe)
            except Exception as exc:
                logger.debug("Could not probe WireGuard pod status: %s", exc)
                pod_status = {"status": "unknown", "ready_replicas": 0}

    return {
        "config": _serialize_config(
            cfg,
            effective_domain=effective_domain,
            pod_status=pod_status,
            detected_network=detected_network,
        ),
        "peers": peers,
        "can_manage": is_vpn_admin,
        "downloads": VPN_CLIENT_BINARIES,
        "ttl_presets": list(TTL_PRESETS_HOURS.keys()),
    }


@ProjectService.model_view("PUT", "/_vpn", dependencies=[require(VpnManage)])
async def update_project_vpn_view(
    id: int,
    payload: VpnConfigUpdatePayload,
    svc: ProjectService = Depends(ProjectService.get_service),
):
    """Enable/disable or update project VPN settings and sync Kubernetes Secret."""
    project = await svc.get(id)
    cfg = await _get_or_init_vpn_config(svc, project, create_keys=True)

    if payload.vpn_subnet is not None:
        try:
            cfg.vpn_subnet = validate_cidr(payload.vpn_subnet)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload.service_cidr is not None:
        try:
            cfg.service_cidr = validate_cidr(payload.service_cidr) if payload.service_cidr else None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload.pod_cidr is not None:
        try:
            cfg.pod_cidr = validate_cidr(payload.pod_cidr) if payload.pod_cidr else None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if payload.dns_ip is not None:
        cfg.dns_ip = payload.dns_ip.strip() or None
    if payload.isolate_namespace is not None:
        cfg.isolate_namespace = payload.isolate_namespace
    if payload.extra_allowed_ips is not None:
        validated = []
        for cidr in payload.extra_allowed_ips:
            if cidr.strip():
                try:
                    validated.append(validate_cidr(cidr))
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
        cfg.extra_allowed_ips = validated
    if payload.enabled is not None:
        cfg.enabled = payload.enabled

    cfg.updated_at = ts_now()
    svc.session.add(cfg)
    await svc.session.flush()

    secret_synced = False
    if cfg.enabled:
        secret_synced = await _sync_project_vpn_secret(svc, project, cfg)

    effective_domain = await _resolve_effective_vpn_domain(svc, project)
    return {
        "status": "success",
        "secret_synced": secret_synced,
        "config": _serialize_config(
            cfg,
            effective_domain=effective_domain,
            pod_status={"status": "pending" if cfg.enabled else "offline", "ready_replicas": 0},
            detected_network={},
        ),
    }


@ProjectService.model_view("POST", "/_vpn/peers", dependencies=[require(View)])
async def create_project_vpn_peer_view(
    id: int,
    payload: VpnPeerCreatePayload,
    svc: ProjectService = Depends(ProjectService.get_service),
):
    """Create a VPN peer device and return its one-time self-contained YAML profile."""
    project = await svc.get(id)
    cfg = await _get_or_init_vpn_config(svc, project, create_keys=False)
    if cfg is None or not cfg.enabled:
        raise HTTPException(
            status_code=400,
            detail="VPN is not enabled for this project.",
        )

    existing_res = await svc.session.exec(
        select(ProjectVpnPeer).where(ProjectVpnPeer.project_id == project.id)
    )
    existing_peers = list(existing_res.all())
    peer_name = payload.name.strip()
    if any(p.name == peer_name for p in existing_peers):
        raise HTTPException(
            status_code=409,
            detail=f"VPN peer '{peer_name}' already exists in this project.",
        )

    if payload.public_key:
        try:
            client_pub = validate_wireguard_public_key(payload.public_key)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        client_priv = None
    else:
        client_priv, client_pub = generate_wireguard_keypair()

    try:
        assigned_ip = allocate_next_peer_ip(
            cfg.vpn_subnet, {p.assigned_ip for p in existing_peers}
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    raw_psk = generate_preshared_key() if payload.use_preshared_key else None
    raw_token = generate_peer_bearer_token()
    expires_at = _resolve_expires_at(payload.ttl)

    user = _get_request_user(svc)
    peer = ProjectVpnPeer(
        project_id=project.id,
        name=peer_name,
        user_id=getattr(user, "id", None),
        owner_username=getattr(user, "username", None) or getattr(user, "email", None),
        assigned_ip=assigned_ip,
        public_key=client_pub,
        preshared_key=encrypt_password(raw_psk) if raw_psk else None,
        bearer_token_hash=hash_bearer_token(raw_token),
        enabled=True,
        expires_at=expires_at,
    )
    svc.session.add(peer)
    await svc.session.flush()

    await _sync_project_vpn_secret(svc, project, cfg)

    effective_domain = await _resolve_effective_vpn_domain(svc, project)
    ws_prefix = _decrypt_secret_field(cfg.ws_path_prefix)
    wss_url = (
        f"wss://vpn.{effective_domain}/{ws_prefix}/ws"
        if effective_domain
        else f"wss://vpn.<project-domain>/{ws_prefix}/ws"
    )

    ca_pem = None
    detected_net = {
        "dns_ip": DEFAULT_DNS_IP,
        "service_cidr": DEFAULT_SERVICE_CIDR,
        "pod_cidr": DEFAULT_POD_CIDR,
    }
    if project.k8s_cluster_id:
        cluster = await svc.session.get(K8sCluster, project.k8s_cluster_id)
        if cluster:
            namespace = project.k8s_namespace or project.name

            def _fetch_k8s_meta() -> tuple[str | None, dict[str, str]]:
                core_v1 = _load_core_v1(cluster)
                return (
                    read_project_ca_cert_pem(core_v1, namespace, project.name),
                    detect_cluster_network(core_v1),
                )

            try:
                ca_pem, detected_net = await asyncio.to_thread(_fetch_k8s_meta)
            except Exception as exc:
                logger.debug("Could not read CA/network info for profile: %s", exc)

    allowed_ips = [
        cfg.service_cidr or detected_net["service_cidr"],
        cfg.pod_cidr or detected_net["pod_cidr"],
    ] + list(cfg.extra_allowed_ips or [])
    dns_ips = [cfg.dns_ip or detected_net["dns_ip"]]

    profile_yaml = render_client_profile_yaml(
        project_name=project.name,
        namespace=project.k8s_namespace or project.name,
        peer_name=peer.name,
        wss_url=wss_url,
        ca_cert_pem=ca_pem,
        peer_token=raw_token,
        client_private_key=client_priv,
        assigned_ip=assigned_ip,
        server_public_key=cfg.server_public_key or "",
        preshared_key=raw_psk,
        allowed_ips=allowed_ips,
        dns_ips=dns_ips,
    )

    return {
        "peer": _serialize_peer(peer, datetime.now(timezone.utc)),
        "profile_yaml": profile_yaml,
        "filename": f"{project.name}-{peer.name}.citadel-vpn.yaml",
    }


@ProjectService.model_view("PATCH", "/_vpn/peers/{peer_id}", dependencies=[require(View)])
async def update_project_vpn_peer_view(
    id: int,
    peer_id: int,
    payload: VpnPeerUpdatePayload,
    svc: ProjectService = Depends(ProjectService.get_service),
):
    """Enable/disable a VPN peer or update its expiration TTL."""
    project = await svc.get(id)
    peer = await svc.session.get(ProjectVpnPeer, peer_id)
    if not peer or peer.project_id != project.id:
        raise HTTPException(status_code=404, detail="VPN peer not found")

    is_vpn_admin = await has_permission(
        svc.request, VpnManage, context=project, session=svc.session
    )
    user = _get_request_user(svc)
    if not is_vpn_admin and (peer.user_id is None or peer.user_id != getattr(user, "id", None)):
        raise HTTPException(status_code=403, detail="Not permitted to modify this peer")

    if payload.enabled is not None:
        peer.enabled = payload.enabled
    if payload.ttl is not None:
        peer.expires_at = _resolve_expires_at(payload.ttl)
    svc.session.add(peer)
    await svc.session.flush()

    cfg = await _get_or_init_vpn_config(svc, project, create_keys=False)
    if cfg and cfg.enabled:
        await _sync_project_vpn_secret(svc, project, cfg)

    return {"peer": _serialize_peer(peer, datetime.now(timezone.utc))}


@ProjectService.model_view("DELETE", "/_vpn/peers/{peer_id}", dependencies=[require(View)])
async def delete_project_vpn_peer_view(
    id: int,
    peer_id: int,
    svc: ProjectService = Depends(ProjectService.get_service),
):
    """Revoke and delete a VPN peer, syncing the Kubernetes Secret immediately."""
    project = await svc.get(id)
    peer = await svc.session.get(ProjectVpnPeer, peer_id)
    if not peer or peer.project_id != project.id:
        raise HTTPException(status_code=404, detail="VPN peer not found")

    is_vpn_admin = await has_permission(
        svc.request, VpnManage, context=project, session=svc.session
    )
    user = _get_request_user(svc)
    if not is_vpn_admin and (peer.user_id is None or peer.user_id != getattr(user, "id", None)):
        raise HTTPException(status_code=403, detail="Not permitted to revoke this peer")

    await svc.session.delete(peer)
    await svc.session.flush()

    cfg = await _get_or_init_vpn_config(svc, project, create_keys=False)
    if cfg and cfg.enabled:
        await _sync_project_vpn_secret(svc, project, cfg)

    return {"status": "success"}


@ProjectService.model_view("POST", "/_vpn/rotate-server-key", dependencies=[require(VpnManage)])
async def rotate_project_vpn_server_key_view(
    id: int,
    svc: ProjectService = Depends(ProjectService.get_service),
):
    """Rotate the project's WireGuard server keypair and WebSocket path prefix."""
    project = await svc.get(id)
    cfg = await _get_or_init_vpn_config(svc, project, create_keys=True)
    priv_key, pub_key = generate_wireguard_keypair()
    cfg.server_private_key = encrypt_password(priv_key)
    cfg.server_public_key = pub_key
    cfg.ws_path_prefix = encrypt_password(generate_ws_path_prefix())
    cfg.updated_at = ts_now()
    svc.session.add(cfg)
    await svc.session.flush()

    if cfg.enabled:
        await _sync_project_vpn_secret(svc, project, cfg)

    return {
        "status": "success",
        "server_public_key": pub_key,
    }
