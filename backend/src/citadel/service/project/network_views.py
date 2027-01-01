# SPDX-FileCopyrightText: Copyright © 2027 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Custom API views for project-scoped Kubernetes NetworkPolicy isolation and namespace whitelisting."""

import logging
from typing import Any, Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import select

from citadel.fw.model import ts_now
from citadel.fw.permission import has_permission, require
from citadel.service.k8s_cluster.model import K8sCluster
from citadel.service.project.actions import apply_manifest_to_cluster
from citadel.service.project.k8s import render_project_integration_manifest
from citadel.service.project.model import Project
from citadel.service.project.network import (
    DEFAULT_SYSTEM_NAMESPACES,
    NETWORK_POLICY_NAME,
    check_cilium_clustermesh_connectivity,
    delete_network_policy_from_cluster,
    read_live_network_policy_status,
    validate_namespace_name,
    validate_port,
    validate_protocol,
)
from citadel.service.project.network_model import (
    ProjectNetworkConfig,
    ProjectNetworkRule,
)
from citadel.service.project.permission import NetworkManage, View
from citadel.service.project.service import ProjectService

logger = logging.getLogger(__name__)


class NetworkConfigUpdatePayload(BaseModel):
    """Payload for updating project namespace isolation settings."""

    isolate_namespaces: Optional[bool] = None
    allow_system_namespaces: Optional[bool] = None


class NetworkRuleCreatePayload(BaseModel):
    """Payload for creating a namespace ingress whitelist rule."""

    source_project_id: Optional[int] = None
    source_namespace: Optional[str] = None
    protocol: str = Field(default="ANY")
    port: Optional[int] = None
    enabled: bool = Field(default=True)
    description: str = Field(default="", max_length=255)


class NetworkRuleUpdatePayload(BaseModel):
    """Payload for updating an existing namespace ingress whitelist rule."""

    protocol: Optional[str] = None
    port: Optional[int] = None
    clear_port: bool = False
    enabled: Optional[bool] = None
    description: Optional[str] = Field(default=None, max_length=255)


def _get_request_username(svc: ProjectService) -> str | None:
    """Extract the authenticated user's email or username from the request state."""
    user = getattr(getattr(svc, "request", None), "state", None) and getattr(
        svc.request.state, "user", None
    )
    if not user:
        return None
    return getattr(user, "email", None) or getattr(user, "username", None)


async def _get_or_init_network_config(
    svc: ProjectService, project: Project, *, persist: bool = False
) -> ProjectNetworkConfig:
    """Return the project's NetworkPolicy config, defaulting to isolated mode."""
    res = await svc.session.exec(
        select(ProjectNetworkConfig).where(
            ProjectNetworkConfig.project_id == project.id
        )
    )
    cfg = res.first()
    if cfg is not None:
        return cfg
    cfg = ProjectNetworkConfig(
        project_id=project.id,
        isolate_namespaces=True,
        allow_system_namespaces=True,
    )
    if persist:
        svc.session.add(cfg)
        await svc.session.flush()
    return cfg


async def _apply_project_network_policy(
    svc: ProjectService, project: Project, cfg: ProjectNetworkConfig
) -> dict[str, Any]:
    """Render and apply (or remove when disabled) the project's NetworkPolicy on its cluster."""
    namespace = project.k8s_namespace or project.name
    if not project.k8s_cluster_id:
        return {
            "applied": False,
            "message": "Project is not bound to a Kubernetes cluster; saved in database only.",
        }

    cluster = await svc.session.get(K8sCluster, project.k8s_cluster_id)
    if not cluster:
        return {
            "applied": False,
            "message": "Assigned Kubernetes cluster not found; saved in database only.",
        }

    try:
        if not cfg.isolate_namespaces:
            await delete_network_policy_from_cluster(cluster, namespace)
            return {
                "applied": True,
                "message": f"Removed NetworkPolicy '{NETWORK_POLICY_NAME}' from '{namespace}'.",
            }
        manifest, _ = await render_project_integration_manifest(
            svc.session, project, "network_policy"
        )
        if manifest.strip():
            await apply_manifest_to_cluster(cluster, manifest)
        return {
            "applied": True,
            "message": f"Applied NetworkPolicy '{NETWORK_POLICY_NAME}' in '{namespace}'.",
        }
    except Exception as exc:
        logger.warning(
            "Failed to apply NetworkPolicy for project '%s' (%s): %s",
            project.name,
            namespace,
            exc,
        )
        return {
            "applied": False,
            "message": f"Saved in database, but failed to apply to cluster: {exc}",
        }


def _serialize_rule(
    rule: ProjectNetworkRule,
    *,
    projects_by_id: dict[int, Project],
    clusters_by_id: dict[int, K8sCluster],
    current_cluster_id: int | None,
) -> dict[str, Any]:
    """Serialize a ProjectNetworkRule with resolved project and cluster metadata."""
    src_project = (
        projects_by_id.get(rule.source_project_id)
        if rule.source_project_id is not None
        else None
    )
    src_cluster_id = rule.source_cluster_id or (
        src_project.k8s_cluster_id if src_project else None
    )
    src_cluster = (
        clusters_by_id.get(src_cluster_id) if src_cluster_id is not None else None
    )
    is_cross_cluster = bool(
        src_cluster_id is not None
        and current_cluster_id is not None
        and src_cluster_id != current_cluster_id
    )
    return {
        "id": rule.id,
        "project_id": rule.project_id,
        "source_project_id": rule.source_project_id,
        "source_project_name": src_project.name if src_project else None,
        "source_project_title": src_project.title if src_project else None,
        "source_cluster_id": src_cluster_id,
        "source_cluster_name": src_cluster.name if src_cluster else None,
        "is_cross_cluster": is_cross_cluster,
        "source_type": "project" if rule.source_project_id is not None else "custom",
        "source_namespace": rule.source_namespace,
        "protocol": rule.protocol,
        "port": rule.port,
        "enabled": rule.enabled,
        "description": rule.description or "",
        "created_by": rule.created_by,
        "created_at": rule.created_at.isoformat() if rule.created_at else None,
        "updated_at": rule.updated_at.isoformat() if rule.updated_at else None,
    }


async def _check_duplicate_rule(
    svc: ProjectService,
    *,
    project_id: int,
    source_namespace: str,
    protocol: str,
    port: int | None,
    exclude_rule_id: int | None = None,
) -> None:
    """Raise HTTP 409 if an identical whitelist rule already exists for the project."""
    stmt = select(ProjectNetworkRule).where(
        ProjectNetworkRule.project_id == project_id,
        ProjectNetworkRule.source_namespace == source_namespace,
        ProjectNetworkRule.protocol == protocol,
    )
    if port is None:
        stmt = stmt.where(ProjectNetworkRule.port.is_(None))
    else:
        stmt = stmt.where(ProjectNetworkRule.port == port)
    if exclude_rule_id is not None:
        stmt = stmt.where(ProjectNetworkRule.id != exclude_rule_id)

    existing = (await svc.session.exec(stmt)).first()
    if existing is not None:
        port_label = f"{protocol}/{port}" if port is not None else protocol
        raise HTTPException(
            status_code=409,
            detail=(
                f"A whitelist rule for namespace '{source_namespace}' "
                f"({port_label}) already exists."
            ),
        )


@ProjectService.model_view("GET", "/_network-rules", dependencies=[require(View)])
async def get_project_network_rules_view(
    id: int,
    svc: ProjectService = Depends(ProjectService.get_service),
) -> dict[str, Any]:
    """Return network isolation settings, whitelist rules, available projects, and policy YAML."""
    project = await svc.get(id)
    cfg = await _get_or_init_network_config(svc, project, persist=False)
    namespace = project.k8s_namespace or project.name

    rules_res = await svc.session.exec(
        select(ProjectNetworkRule)
        .where(ProjectNetworkRule.project_id == project.id)
        .order_by(ProjectNetworkRule.id.asc())
    )
    rules = list(rules_res.all())

    all_projects_res = await svc.session.exec(
        select(Project).order_by(Project.name.asc())
    )
    all_projects = list(all_projects_res.all())
    projects_by_id = {p.id: p for p in all_projects if p.id is not None}

    all_clusters_res = await svc.session.exec(
        select(K8sCluster).order_by(K8sCluster.name.asc())
    )
    all_clusters = list(all_clusters_res.all())
    clusters_by_id = {c.id: c for c in all_clusters if c.id is not None}

    available_projects = []
    for p in all_projects:
        if p.id == project.id:
            continue
        p_cluster = (
            clusters_by_id.get(p.k8s_cluster_id) if p.k8s_cluster_id else None
        )
        available_projects.append(
            {
                "id": p.id,
                "name": p.name,
                "title": p.title,
                "k8s_namespace": p.k8s_namespace or p.name,
                "k8s_cluster_id": p.k8s_cluster_id,
                "k8s_cluster_name": p_cluster.name if p_cluster else None,
                "is_same_cluster": bool(
                    p.k8s_cluster_id and p.k8s_cluster_id == project.k8s_cluster_id
                ),
            }
        )

    effective_yaml, _ = await render_project_integration_manifest(
        svc.session, project, "network_policy"
    )

    live_status: dict[str, Any] = {
        "status": "unknown",
        "message": "Project is not bound to a Kubernetes cluster",
    }
    if project.k8s_cluster_id:
        cluster = clusters_by_id.get(project.k8s_cluster_id)
        if cluster:
            live_status = await read_live_network_policy_status(cluster, namespace)

    can_manage = await has_permission(
        svc.request, NetworkManage, context=project, session=svc.session
    )

    return {
        "config": {
            "policy_name": NETWORK_POLICY_NAME,
            "namespace": namespace,
            "isolate_namespaces": cfg.isolate_namespaces,
            "allow_system_namespaces": cfg.allow_system_namespaces,
            "system_namespaces": list(DEFAULT_SYSTEM_NAMESPACES),
        },
        "rules": [
            _serialize_rule(
                r,
                projects_by_id=projects_by_id,
                clusters_by_id=clusters_by_id,
                current_cluster_id=project.k8s_cluster_id,
            )
            for r in rules
        ],
        "available_projects": available_projects,
        "effective_policy_yaml": effective_yaml,
        "live_status": live_status,
        "can_manage": can_manage,
    }


@ProjectService.model_view(
    "PUT", "/_network-rules/config", dependencies=[require(NetworkManage)]
)
async def update_project_network_config_view(
    id: int,
    payload: NetworkConfigUpdatePayload,
    svc: ProjectService = Depends(ProjectService.get_service),
) -> dict[str, Any]:
    """Update project namespace isolation settings and apply changes to the cluster."""
    project = await svc.get(id)
    cfg = await _get_or_init_network_config(svc, project, persist=True)
    if payload.isolate_namespaces is not None:
        cfg.isolate_namespaces = payload.isolate_namespaces
    if payload.allow_system_namespaces is not None:
        cfg.allow_system_namespaces = payload.allow_system_namespaces
    cfg.updated_at = ts_now()
    svc.session.add(cfg)
    await svc.session.flush()

    apply_result = await _apply_project_network_policy(svc, project, cfg)
    return {
        "config": {
            "policy_name": NETWORK_POLICY_NAME,
            "namespace": project.k8s_namespace or project.name,
            "isolate_namespaces": cfg.isolate_namespaces,
            "allow_system_namespaces": cfg.allow_system_namespaces,
            "system_namespaces": list(DEFAULT_SYSTEM_NAMESPACES),
        },
        **apply_result,
    }


@ProjectService.model_view(
    "POST", "/_network-rules", dependencies=[require(NetworkManage)]
)
async def create_project_network_rule_view(
    id: int,
    payload: NetworkRuleCreatePayload,
    svc: ProjectService = Depends(ProjectService.get_service),
) -> dict[str, Any]:
    """Create a new namespace ingress whitelist rule and apply the NetworkPolicy."""
    project = await svc.get(id)
    current_ns = project.k8s_namespace or project.name
    try:
        protocol = validate_protocol(payload.protocol)
        port = validate_port(payload.port)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    source_project: Project | None = None
    source_cluster_id: int | None = None
    mesh_status: dict[str, Any] | None = None

    if payload.source_project_id is not None:
        if payload.source_project_id == project.id:
            raise HTTPException(
                status_code=400,
                detail="Cannot whitelist the current project itself.",
            )
        source_project = await svc.session.get(Project, payload.source_project_id)
        if not source_project:
            raise HTTPException(
                status_code=404,
                detail=f"Source project with id {payload.source_project_id} not found.",
            )
        source_namespace = source_project.k8s_namespace or source_project.name
        source_cluster_id = source_project.k8s_cluster_id

        # Validate Cilium ClusterMesh connectivity when targeting a different cluster
        if (
            project.k8s_cluster_id
            and source_project.k8s_cluster_id
            and project.k8s_cluster_id != source_project.k8s_cluster_id
        ):
            current_cluster = await svc.session.get(
                K8sCluster, project.k8s_cluster_id
            )
            source_cluster = await svc.session.get(
                K8sCluster, source_project.k8s_cluster_id
            )
            if current_cluster and source_cluster:
                mesh_status = await check_cilium_clustermesh_connectivity(
                    current_cluster, source_cluster
                )
                if mesh_status.get("connected") is False:
                    raise HTTPException(
                        status_code=400,
                        detail=mesh_status["reason"],
                    )
    else:
        try:
            source_namespace = validate_namespace_name(payload.source_namespace or "")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if source_namespace == current_ns:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Namespace '{source_namespace}' is the current project's own "
                    "namespace, which is already allowed."
                ),
            )

    await _check_duplicate_rule(
        svc,
        project_id=project.id,
        source_namespace=source_namespace,
        protocol=protocol,
        port=port,
    )

    now = ts_now()
    rule = ProjectNetworkRule(
        project_id=project.id,
        source_project_id=source_project.id if source_project else None,
        source_cluster_id=source_cluster_id,
        source_namespace=source_namespace,
        protocol=protocol,
        port=port,
        enabled=payload.enabled,
        description=(payload.description or "").strip(),
        created_by=_get_request_username(svc),
        created_at=now,
        updated_at=now,
    )
    svc.session.add(rule)
    await svc.session.flush()

    cfg = await _get_or_init_network_config(svc, project, persist=False)
    apply_result = await _apply_project_network_policy(svc, project, cfg)

    projects_by_id = {source_project.id: source_project} if source_project else {}
    clusters_by_id: dict[int, K8sCluster] = {}
    if source_cluster_id:
        src_c = await svc.session.get(K8sCluster, source_cluster_id)
        if src_c:
            clusters_by_id[source_cluster_id] = src_c

    response: dict[str, Any] = {
        "rule": _serialize_rule(
            rule,
            projects_by_id=projects_by_id,
            clusters_by_id=clusters_by_id,
            current_cluster_id=project.k8s_cluster_id,
        ),
        **apply_result,
    }
    if mesh_status is not None:
        response["mesh_validation"] = mesh_status
    return response


@ProjectService.model_view(
    "PATCH", "/_network-rules/{rule_id}", dependencies=[require(NetworkManage)]
)
async def update_project_network_rule_view(
    id: int,
    rule_id: int,
    payload: NetworkRuleUpdatePayload,
    svc: ProjectService = Depends(ProjectService.get_service),
) -> dict[str, Any]:
    """Update an existing whitelist rule and re-apply the NetworkPolicy."""
    project = await svc.get(id)
    rule = await svc.session.get(ProjectNetworkRule, rule_id)
    if not rule or rule.project_id != project.id:
        raise HTTPException(
            status_code=404, detail=f"Network rule {rule_id} not found."
        )

    try:
        next_protocol = (
            validate_protocol(payload.protocol)
            if payload.protocol is not None
            else rule.protocol
        )
        if payload.clear_port:
            next_port = None
        elif payload.port is not None:
            next_port = validate_port(payload.port)
        else:
            next_port = rule.port
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if next_protocol != rule.protocol or next_port != rule.port:
        await _check_duplicate_rule(
            svc,
            project_id=project.id,
            source_namespace=rule.source_namespace,
            protocol=next_protocol,
            port=next_port,
            exclude_rule_id=rule.id,
        )

    rule.protocol = next_protocol
    rule.port = next_port
    if payload.enabled is not None:
        rule.enabled = payload.enabled
    if payload.description is not None:
        rule.description = payload.description.strip()
    rule.updated_at = ts_now()
    svc.session.add(rule)
    await svc.session.flush()

    cfg = await _get_or_init_network_config(svc, project, persist=False)
    apply_result = await _apply_project_network_policy(svc, project, cfg)

    projects_by_id: dict[int, Project] = {}
    clusters_by_id: dict[int, K8sCluster] = {}
    if rule.source_project_id:
        src_p = await svc.session.get(Project, rule.source_project_id)
        if src_p:
            projects_by_id[src_p.id] = src_p
    if rule.source_cluster_id:
        src_c = await svc.session.get(K8sCluster, rule.source_cluster_id)
        if src_c:
            clusters_by_id[src_c.id] = src_c

    return {
        "rule": _serialize_rule(
            rule,
            projects_by_id=projects_by_id,
            clusters_by_id=clusters_by_id,
            current_cluster_id=project.k8s_cluster_id,
        ),
        **apply_result,
    }


@ProjectService.model_view(
    "DELETE", "/_network-rules/{rule_id}", dependencies=[require(NetworkManage)]
)
async def delete_project_network_rule_view(
    id: int,
    rule_id: int,
    svc: ProjectService = Depends(ProjectService.get_service),
) -> dict[str, Any]:
    """Delete a whitelist rule and re-apply the NetworkPolicy."""
    project = await svc.get(id)
    rule = await svc.session.get(ProjectNetworkRule, rule_id)
    if not rule or rule.project_id != project.id:
        raise HTTPException(
            status_code=404, detail=f"Network rule {rule_id} not found."
        )

    await svc.session.delete(rule)
    await svc.session.flush()

    cfg = await _get_or_init_network_config(svc, project, persist=False)
    apply_result = await _apply_project_network_policy(svc, project, cfg)
    return {"deleted": True, "rule_id": rule_id, **apply_result}


@ProjectService.model_view(
    "POST", "/_network-rules/_apply", dependencies=[require(NetworkManage)]
)
async def apply_project_network_rules_view(
    id: int,
    svc: ProjectService = Depends(ProjectService.get_service),
) -> dict[str, Any]:
    """Manually re-apply the project's NetworkPolicy to its Kubernetes cluster."""
    project = await svc.get(id)
    cfg = await _get_or_init_network_config(svc, project, persist=False)
    return await _apply_project_network_policy(svc, project, cfg)
