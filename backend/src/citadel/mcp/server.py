# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from contextvars import ContextVar
from typing import Any, Literal, Optional

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from kubernetes import client as k8s_client
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from sqlmodel import select
from starlette.types import ASGIApp, Receive, Scope, Send

from citadel.datasource_service import DatabaseSourceService
from citadel.fw.argocd_drift import (
    _redact_value,
    diff_argo_source,
    extract_argo_app_sources,
    has_argo_source_drift,
    normalize_argo_source,
)
from citadel.fw.auth.model import User
from citadel.fw.auth.service import get_current_user
from citadel.fw.model import AsyncSession as CitadelAsyncSession, get_engine
from citadel.fw.permission import (
    Execute,
    List as ListPerm,
    View as ViewPerm,
    check_user_permission,
)
from citadel.fw.service import Error
from citadel.platform_service.custom_app.service import CustomAppPlatformService
from citadel.service.data_platform.model import DataPlatform
from citadel.service.data_platform.service import DataPlatformService
from citadel.service.fleet.blueprint_service import (
    BlueprintProvisionRequest,
    PLATFORM_SERVICE_MAP,
    list_blueprints as list_blueprints_catalog,
    provision_blueprint as provision_blueprint_service,
)
from citadel.service.fleet.service import collect_fleet_overview
from citadel.service.k8s_cluster.model import K8sCluster
from citadel.service.k8s_cluster.service import K8sClusterService
from citadel.service.project.model import Project
from citadel.service.project.service import ProjectService
from citadel.service.s3_storage.model import S3Storage
from citadel.service.stack.model import Stack

_current_user_var: ContextVar[Optional[User]] = ContextVar("mcp_current_user", default=None)
_read_only_var: ContextVar[bool] = ContextVar("mcp_read_only", default=False)
_request_var: ContextVar[Optional[Request]] = ContextVar("mcp_request", default=None)

ALL_PLATFORM_SERVICES = {
    **PLATFORM_SERVICE_MAP,
    "custom_app": CustomAppPlatformService,
}

mcp_server = MCPServer(
    name="Citadel",
    title="Citadel Data Platform MCP Server",
    instructions=(
        "Manage and inspect Citadel Kubernetes data platforms, projects, clusters, "
        "blueprints, and deployed services."
    ),
)


def _get_mcp_auth() -> tuple[User, bool, Request]:
    """Return the authenticated User, read_only flag, and Request for the active MCP call."""
    user = _current_user_var.get()
    request = _request_var.get()
    if user is None or request is None:
        raise ToolError("Unauthenticated MCP request")
    return user, _read_only_var.get(), request


def _require_writable() -> tuple[User, Request]:
    """Ensure the current MCP request is not using a read-only API key."""
    user, read_only, request = _get_mcp_auth()
    if read_only:
        raise ToolError(
            "API key is read-only; mutating operations are not permitted."
        )
    return user, request


def _require_permission(
    user: User,
    perm: Any,
    context: Any = None,
    message: str = "Permission denied",
) -> None:
    """Verify the user holds the required Citadel permission, raising ToolError otherwise."""
    if not check_user_permission(user, perm, context=context):
        raise ToolError(message)


def _redact_model(svc_cls: type[Any], model: Any) -> dict[str, Any]:
    """Serialize a SQLModel instance with any service redacted_fields masked."""
    data = model.model_dump(mode="json")
    redacted_fn = getattr(svc_cls, "redacted_fields", None)
    if callable(redacted_fn):
        for field in redacted_fn():
            if data.get(field):
                data[field] = "__REDACTED__"
    return data


_SENSITIVE_STATE_KEYS = frozenset({"db_pass"})


def _redact_state_dict(state_dict: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a platform state dict with sensitive credentials redacted."""
    redacted: dict[str, Any] = {}
    for key, value in state_dict.items():
        if key in _SENSITIVE_STATE_KEYS and value:
            redacted[key] = "__REDACTED__"
        else:
            redacted[key] = _redact_value(value, str(key))
    return redacted


async def _load_platform_service(
    session: CitadelAsyncSession,
    user: User,
    service_type: str,
    service_id: int,
    project_id: int,
    perm: Any = ViewPerm,
    perm_message: str = "Permission denied",
) -> tuple[type[Any], Project, Any]:
    """Validate service_type, check project permissions, and load the platform model row."""
    if service_type not in ALL_PLATFORM_SERVICES:
        raise ValueError(f"Unknown platform service type: {service_type}")

    svc_cls = ALL_PLATFORM_SERVICES[service_type]
    model_cls = svc_cls.model_class()
    project = await session.get(Project, project_id)
    if not project:
        raise ValueError(f"Project {project_id} not found")
    _require_permission(user, perm, context=project, message=perm_message)

    row = (
        await session.exec(
            select(model_cls).where(
                model_cls.id == service_id,
                model_cls.project_id == project_id,
            )
        )
    ).first()
    if not row:
        raise ValueError(
            f"{service_type} service {service_id} not found in project {project_id}"
        )
    return svc_cls, project, row


def _build_streamable_app() -> ASGIApp:
    """Create a fresh Streamable HTTP ASGI app for the Citadel MCP server."""
    lowlevel = getattr(mcp_server, "_lowlevel_server", None)
    if lowlevel is not None and getattr(lowlevel, "_session_manager", None) is not None:
        lowlevel._session_manager = None
    return mcp_server.streamable_http_app(
        streamable_http_path="/",
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )


class CitadelMcpAuthMiddleware:
    """ASGI middleware authenticating MCP requests via Citadel Bearer/API-Key auth."""

    def __init__(self) -> None:
        """Initialize middleware with a Streamable HTTP MCP ASGI app."""
        self.app: ASGIApp = _build_streamable_app()

    def reset_app(self) -> None:
        """Rebuild the underlying Streamable HTTP app so lifespan can re-run cleanly."""
        self.app = _build_streamable_app()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Authenticate HTTP requests and populate MCP auth context variables."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        async with CitadelAsyncSession(get_engine()) as session:
            try:
                user = await get_current_user(request, session)
                user = User.model_validate(user.model_dump())
                await session.commit()
            except HTTPException as exc:
                error_resp = Error(
                    status="error",
                    type="http_error",
                    detail=str(exc.detail),
                )
                resp = JSONResponse(
                    status_code=exc.status_code,
                    content=error_resp.model_dump(),
                )
                await resp(scope, receive, send)
                return

        read_only = bool(getattr(request.state, "api_key_read_only", False))
        if hasattr(request, "state"):
            request.state.user = user

        u_tok = _current_user_var.set(user)
        ro_tok = _read_only_var.set(read_only)
        req_tok = _request_var.set(request)
        try:
            await self.app(scope, receive, send)
        finally:
            _current_user_var.reset(u_tok)
            _read_only_var.reset(ro_tok)
            _request_var.reset(req_tok)


@mcp_server.tool()
async def get_fleet_overview(
    project_id: Optional[int] = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """Get aggregated cluster, node, alert, sync, and platform service health overview."""
    user, _, request = _get_mcp_auth()
    async with CitadelAsyncSession(get_engine()) as session:
        if project_id is not None:
            project = await session.get(Project, project_id)
            if not project:
                raise ValueError(f"Project {project_id} not found")
            _require_permission(
                user,
                ProjectService.get_permission("view"),
                context=project,
                message="Not authorized to view this project",
            )
        return await collect_fleet_overview(
            request,
            session,
            project_id=project_id,
            refresh=refresh,
        )


@mcp_server.tool()
async def list_projects() -> list[dict[str, Any]]:
    """List all Citadel projects accessible to the authenticated user."""
    user, _, _ = _get_mcp_auth()
    _require_permission(user, ProjectService.get_permission("list"))
    async with CitadelAsyncSession(get_engine()) as session:
        projects = (await session.exec(select(Project).order_by(Project.id.asc()))).all()
        return [
            _redact_model(ProjectService, p)
            for p in projects
            if check_user_permission(user, ProjectService.get_permission("view"), context=p)
        ]


@mcp_server.tool()
async def get_project(project_id: int) -> dict[str, Any]:
    """Get details for a specific Citadel project by ID."""
    user, _, _ = _get_mcp_auth()
    async with CitadelAsyncSession(get_engine()) as session:
        project = await session.get(Project, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")
        _require_permission(
            user,
            ProjectService.get_permission("view"),
            context=project,
            message="Not authorized to view this project",
        )
        return _redact_model(ProjectService, project)


@mcp_server.tool()
async def list_k8s_clusters() -> list[dict[str, Any]]:
    """List registered Kubernetes clusters and their status (kubeconfig redacted)."""
    user, _, _ = _get_mcp_auth()
    _require_permission(user, K8sClusterService.get_permission("list"))
    async with CitadelAsyncSession(get_engine()) as session:
        clusters = (
            await session.exec(select(K8sCluster).order_by(K8sCluster.id.asc()))
        ).all()
        return [_redact_model(K8sClusterService, c) for c in clusters]


@mcp_server.tool()
async def list_stacks() -> list[dict[str, Any]]:
    """List available Citadel stack definitions and component versions."""
    user, _, _ = _get_mcp_auth()
    _require_permission(user, ListPerm)
    async with CitadelAsyncSession(get_engine()) as session:
        stacks = (await session.exec(select(Stack).order_by(Stack.id.asc()))).all()
        return [s.model_dump(mode="json") for s in stacks]


@mcp_server.tool()
async def list_blueprints() -> list[dict[str, Any]]:
    """List available starter data platform blueprints and their configuration options."""
    _get_mcp_auth()
    return list_blueprints_catalog()


@mcp_server.tool()
async def list_platform_services(
    project_id: int,
    service_type: Optional[str] = None,
) -> list[dict[str, Any]]:
    """
    List deployed platform services in a project.

    Args:
        project_id: Target Citadel project ID.
        service_type: Optional filter (e.g. pgsql, trino, kafka, airflow, superset,
            doris, doris_disaggregated, foundationdb, hive_metastore, nifi, custom_app).
    """
    user, _, _ = _get_mcp_auth()
    async with CitadelAsyncSession(get_engine()) as session:
        project = await session.get(Project, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")
        _require_permission(user, ProjectService.get_permission("view"), context=project)

        types_to_query = (
            {service_type: ALL_PLATFORM_SERVICES[service_type]}
            if service_type and service_type in ALL_PLATFORM_SERVICES
            else ALL_PLATFORM_SERVICES
        )
        if service_type and service_type not in ALL_PLATFORM_SERVICES:
            raise ValueError(f"Unknown platform service type: {service_type}")

        results: list[dict[str, Any]] = []
        for svc_type, svc_cls in types_to_query.items():
            model_cls = svc_cls.model_class()
            rows = (
                await session.exec(
                    select(model_cls)
                    .where(model_cls.project_id == project_id)
                    .order_by(model_cls.id.asc())
                )
            ).all()
            for row in rows:
                item = _redact_model(svc_cls, row)
                item["service_type"] = svc_type
                results.append(item)
        return results


@mcp_server.tool()
async def get_platform_service(
    service_type: str,
    service_id: int,
    project_id: int,
) -> dict[str, Any]:
    """Get details for a specific platform service instance in a project."""
    user, _, _ = _get_mcp_auth()
    async with CitadelAsyncSession(get_engine()) as session:
        svc_cls, _, row = await _load_platform_service(
            session, user, service_type, service_id, project_id
        )
        data = _redact_model(svc_cls, row)
        data["service_type"] = service_type
        return data


@mcp_server.tool()
async def get_platform_service_state(
    service_type: str,
    service_id: int,
    project_id: int,
) -> dict[str, Any]:
    """Get deployment state, status message, ArgoCD URL, and drift details for a platform service."""
    user, _, request = _get_mcp_auth()
    async with CitadelAsyncSession(get_engine()) as session:
        svc_cls, _, row = await _load_platform_service(
            session, user, service_type, service_id, project_id
        )
        svc = svc_cls(session=session, request=request)
        state_obj = svc.get_state_class()(svc, row)
        state_dict = await state_obj.get()
        if not isinstance(state_dict, dict):
            return {}
        return _redact_state_dict(state_dict)


@mcp_server.tool()
async def inspect_platform_service_drift(
    service_type: str,
    service_id: int,
    project_id: int,
) -> dict[str, Any]:
    """Inspect expected vs live ArgoCD Application sources and sync status for a platform service."""
    user, _, request = _get_mcp_auth()
    async with CitadelAsyncSession(get_engine()) as session:
        svc_cls, _, row = await _load_platform_service(
            session, user, service_type, service_id, project_id
        )
        svc = svc_cls(session=session, request=request)
        state = await svc.platform_state(row)
        full_manifest = await svc.render_manifests(row)
        expected_sources = extract_argo_app_sources(full_manifest)
        kubeconfig = await svc.kubeconfig(row)

        def _inspect_live() -> list[dict[str, Any]]:
            api_client = svc._build_k8s_client(kubeconfig)
            custom_api = k8s_client.CustomObjectsApi(api_client)
            apps_report: list[dict[str, Any]] = []
            for app_name, expected_source in expected_sources.items():
                entry: dict[str, Any] = {
                    "app_name": app_name,
                    "expected_source": _redact_value(
                        normalize_argo_source(expected_source), "source"
                    ),
                }
                try:
                    live_app = custom_api.get_namespaced_custom_object(
                        group="argoproj.io",
                        version="v1alpha1",
                        namespace="argocd",
                        plural="applications",
                        name=app_name,
                    )
                except Exception as exc:
                    entry["error"] = str(exc)
                    apps_report.append(entry)
                    continue

                live_source = (live_app.get("spec") or {}).get("source")
                argo_status = live_app.get("status") or {}
                operation_state = argo_status.get("operationState") or {}
                entry["live_source"] = _redact_value(
                    normalize_argo_source(live_source), "source"
                )
                entry["has_source_drift"] = has_argo_source_drift(
                    expected_source, live_app
                )
                entry["changes"] = diff_argo_source(expected_source, live_app)
                entry["argo_status"] = {
                    "sync_status": (argo_status.get("sync") or {}).get("status"),
                    "health_status": (argo_status.get("health") or {}).get("status"),
                    "operation_phase": operation_state.get("phase"),
                    "operation_message": operation_state.get("message"),
                    "conditions": argo_status.get("conditions") or [],
                }
                apps_report.append(entry)
            return apps_report

        applications = (
            await asyncio.to_thread(_inspect_live) if expected_sources else []
        )
        extra_data = getattr(state, "extra_data", None) if state else None
        return {
            "service_type": service_type,
            "service_id": service_id,
            "project_id": project_id,
            "name": row.name,
            "persisted_state": {
                "active": getattr(state, "active", None) if state else None,
                "status": getattr(state, "status", None) if state else None,
                "message": getattr(state, "message", None) if state else None,
                "drift_details": (
                    extra_data.get("drift_details")
                    if isinstance(extra_data, dict)
                    else None
                ),
            },
            "applications": applications,
        }


@mcp_server.tool()
async def poll_platform_service(
    service_type: str,
    service_id: int,
    project_id: int,
) -> dict[str, Any]:
    """Trigger a live Kubernetes status poll and drift check for a platform service."""
    user, request = _require_writable()
    async with CitadelAsyncSession(get_engine()) as session:
        svc_cls, _, row = await _load_platform_service(
            session,
            user,
            service_type,
            service_id,
            project_id,
            perm=Execute,
            perm_message="Not authorized to poll services in this project",
        )
        svc = svc_cls(session=session, request=request)
        await svc.poll_status(row)
        await session.commit()
        return {
            "status": "success",
            "service_type": service_type,
            "service_id": service_id,
            "project_id": project_id,
        }


@mcp_server.tool()
async def list_data_platforms(project_id: int) -> list[dict[str, Any]]:
    """List Data Platform deployments configured in a project."""
    user, _, _ = _get_mcp_auth()
    async with CitadelAsyncSession(get_engine()) as session:
        project = await session.get(Project, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")
        _require_permission(user, ViewPerm, context=project)

        rows = (
            await session.exec(
                select(DataPlatform)
                .where(DataPlatform.project_id == project_id)
                .order_by(DataPlatform.id.asc())
            )
        ).all()
        return [r.model_dump(mode="json") for r in rows]


@mcp_server.tool()
async def get_data_platform_status(
    data_platform_id: int,
    project_id: int,
) -> dict[str, Any]:
    """Get live deployment status and component progress for a Data Platform."""
    user, _, request = _get_mcp_auth()
    async with CitadelAsyncSession(get_engine()) as session:
        project = await session.get(Project, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")
        _require_permission(user, ViewPerm, context=project)

        row = (
            await session.exec(
                select(DataPlatform).where(
                    DataPlatform.id == data_platform_id,
                    DataPlatform.project_id == project_id,
                )
            )
        ).first()
        if not row:
            raise ValueError(
                f"DataPlatform {data_platform_id} not found in project {project_id}"
            )
        svc = DataPlatformService(session=session, request=request)
        return await svc.get_status(data_platform_id)


@mcp_server.tool()
async def list_database_sources(project_id: int) -> list[dict[str, Any]]:
    """List configured database data sources in a project (credentials redacted)."""
    user, _, _ = _get_mcp_auth()
    async with CitadelAsyncSession(get_engine()) as session:
        project = await session.get(Project, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")
        _require_permission(user, ViewPerm, context=project)

        model_cls = DatabaseSourceService.model_class()
        rows = (
            await session.exec(
                select(model_cls)
                .where(model_cls.project_id == project_id)
                .order_by(model_cls.id.asc())
            )
        ).all()
        return [_redact_model(DatabaseSourceService, r) for r in rows]


@mcp_server.tool()
async def list_s3_storages(project_id: int) -> list[dict[str, Any]]:
    """List configured S3 storage connections in a project (secret keys redacted)."""
    user, _, _ = _get_mcp_auth()
    async with CitadelAsyncSession(get_engine()) as session:
        project = await session.get(Project, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")
        _require_permission(user, ViewPerm, context=project)

        rows = (
            await session.exec(
                select(S3Storage)
                .where(S3Storage.project_id == project_id)
                .order_by(S3Storage.id.asc())
            )
        ).all()
        results = []
        for row in rows:
            data = row.model_dump(mode="json")
            if data.get("secret_key"):
                data["secret_key"] = "__REDACTED__"
            results.append(data)
        return results


@mcp_server.tool()
async def sync_k8s_cluster(cluster_id: int) -> dict[str, Any]:
    """Trigger a status refresh/sync for a Kubernetes cluster."""
    user, request = _require_writable()
    async with CitadelAsyncSession(get_engine()) as session:
        cluster = await session.get(K8sCluster, cluster_id)
        if not cluster:
            raise ValueError(f"K8sCluster {cluster_id} not found")
        _require_permission(
            user,
            K8sClusterService.get_permission("execute"),
            context=cluster,
            message="Not authorized to sync this Kubernetes cluster",
        )
        svc = K8sClusterService(session=session, request=request)
        await svc.poll_status(cluster)
        await session.commit()
        return {"status": "success", "cluster_id": cluster_id}


@mcp_server.tool()
async def sync_project(project_id: int) -> dict[str, Any]:
    """Trigger a status refresh/sync for a Citadel project."""
    user, request = _require_writable()
    async with CitadelAsyncSession(get_engine()) as session:
        project = await session.get(Project, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")
        _require_permission(
            user,
            ProjectService.get_permission("execute"),
            context=project,
            message="Not authorized to sync this project",
        )
        svc = ProjectService(session=session, request=request)
        await svc.poll_status(project)
        await session.commit()
        return {"status": "success", "project_id": project_id}


@mcp_server.tool()
async def deploy_platform_service(
    service_type: str,
    service_id: int,
    project_id: int,
) -> dict[str, Any]:
    """Deploy a configured platform service instance to its project's Kubernetes cluster."""
    user, request = _require_writable()
    async with CitadelAsyncSession(get_engine()) as session:
        svc_cls, _, row = await _load_platform_service(
            session,
            user,
            service_type,
            service_id,
            project_id,
            perm=Execute,
            perm_message="Not authorized to deploy services in this project",
        )
        svc = svc_cls(session=session, request=request)
        await svc.deploy(row)
        await session.commit()
        return {
            "status": "deploy_triggered",
            "service_type": service_type,
            "service_id": service_id,
            "project_id": project_id,
        }


@mcp_server.tool()
async def provision_blueprint(
    blueprint_id: str,
    project_id: int,
    name_prefix: str = "starter",
    size_preset: Literal["dev", "standard"] = "dev",
    auto_deploy: bool = True,
    overrides: Optional[dict[str, dict[str, Any]]] = None,
) -> dict[str, Any]:
    """
    Provision and optionally deploy a starter data platform blueprint in a project.
    """
    user, request = _require_writable()
    _require_permission(
        user,
        Execute,
        message="Not authorized to provision blueprints",
    )
    payload = BlueprintProvisionRequest(
        blueprint_id=blueprint_id,
        project_id=project_id,
        name_prefix=name_prefix,
        size_preset=size_preset,
        auto_deploy=auto_deploy,
        overrides=overrides or {},
    )
    async with CitadelAsyncSession(get_engine()) as session:
        result = await provision_blueprint_service(request, session, payload)
        await session.commit()
        return result


@mcp_server.tool()
async def deploy_data_platform(
    data_platform_id: int,
    project_id: int,
) -> dict[str, Any]:
    """Trigger deployment of all services in a Data Platform."""
    user, request = _require_writable()
    async with CitadelAsyncSession(get_engine()) as session:
        project = await session.get(Project, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")
        _require_permission(
            user,
            Execute,
            context=project,
            message="Not authorized to deploy data platforms in this project",
        )

        row = (
            await session.exec(
                select(DataPlatform).where(
                    DataPlatform.id == data_platform_id,
                    DataPlatform.project_id == project_id,
                )
            )
        ).first()
        if not row:
            raise ValueError(
                f"DataPlatform {data_platform_id} not found in project {project_id}"
            )
        svc = DataPlatformService(session=session, request=request)
        result = await svc.deploy_all(data_platform_id)
        await session.commit()
        return result


mcp_asgi_app = CitadelMcpAuthMiddleware()
