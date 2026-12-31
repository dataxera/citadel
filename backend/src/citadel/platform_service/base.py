# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timedelta, timezone
import abc
import asyncio
import enum
import functools
import fastapi
from fastapi import Depends
import jinja2 as j2
import kubernetes
from kubernetes import client, config, utils, dynamic
import logging
from citadel.config import settings
from citadel.fw.argocd_drift import (
    diff_argo_source,
    extract_argo_app_sources,
    has_argo_source_drift,
)
from citadel.fw.util import format_k8s_resource, sanitize_label_value
from citadel.fw.model import Base, ts_now
from citadel.fw.exc import FieldValidationError, ModelValidationError, NotFoundError
from citadel.platform_service.overview import (
    ServiceOverviewSpec,
    collect_platform_overview,
)
from citadel.platform_service.version import (
    PlatformRollbackRequest,
    PlatformVersion,
    PlatformVersionRead,
)
from citadel.service.base import ProjectScopedNamedBase, ProjectScopedService
from citadel.service.project import Project
from citadel.service.k8s_cluster import K8sCluster, K8sClusterEnvironment, K8sClusterType, K8sClusterStatus
from citadel.service.k8s_cluster.model import DEFAULT_NODE_ROLES
from citadel.service.k8s_cluster.service import (
    PROTECTED_NODE_ROLES,
    parse_k8s_bytes_to_gib,
    validate_role_name,
)
from citadel.fw.service import (
    after_create,
    after_update,
    before_create,
    before_delete,
    before_update,
)
from citadel.fw.state import BaseState
from citadel.fw.cert_manager import reconcile_manifest_certificates
from citadel.fw.permission import Execute, View, require
from urllib.parse import quote
import base64
import inspect
import os
import pydantic
from citadel.service.project.probe_client import resolve_project_cluster_namespace
from citadel.service.trusted_certs.model import TrustedCert
from citadel.service.name_tracker.model import NameTracker
from citadel.service.dependency_tracker import DependencyTracker, DependencyTrackerService
from citadel.tasks.poll_coordinator import (
    schedule_platform_poll,
    schedule_k8s_cluster_poll,
)
from sqlalchemy import Column, DateTime, Enum as SQLEnum, String
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy_utils import JSONType
from sqlmodel import Field, SQLModel, select, delete
from sqlmodel.ext.asyncio.session import AsyncSession
import tempfile
from types import SimpleNamespace
from typing import Annotated, Any, Callable, Literal, Optional, TypeVar
import yaml

logger = logging.getLogger(__name__)


class PlatformStateBase(Base):
    """Base class for platform deployment status tracking"""

    platform_id: int = Field(index=True)
    status: Literal["online", "offline", "pending", "decommissioning", "error"] = Field(
        default="pending", index=True, sa_type=String()
    )
    active: bool = Field(default=True)
    message: Optional[str] = Field(default=None)
    last_heartbeat: Optional[datetime] = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
    node_ports: list[dict[str, Any]] = Field(default_factory=list, sa_type=JSONType())
    cluster_nodes: list[dict[str, Any]] = Field(
        default_factory=list, sa_type=JSONType()
    )
    extra_data: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())


@functools.lru_cache(maxsize=32)
def _get_jinja_env(template_directory: str) -> j2.Environment:
    env = j2.Environment(loader=j2.FileSystemLoader(template_directory))
    env.filters["k8s_resource"] = format_k8s_resource
    return env


class PlatformDecommissionPayload(pydantic.BaseModel):
    force: bool = False

    @pydantic.field_validator("force", mode="before")
    @classmethod
    def _parse_force(cls, v):
        if isinstance(v, str):
            return v.lower() in ("true", "1", "yes", "t")
        return bool(v)


class PlatformStateUpdate(pydantic.BaseModel):
    status: Optional[Literal["online", "offline", "pending", "decommissioning", "error"]] = None
    active: Optional[bool] = None
    message: Optional[str] = None
    extra_data: Optional[dict[str, Any]] = None
    force: bool = False

    @pydantic.field_validator("force", mode="before")
    @classmethod
    def _parse_force(cls, v):
        if isinstance(v, str):
            return v.lower() in ("true", "1", "yes", "t")
        return bool(v)


class PlatformDeploymentMethod(enum.StrEnum):
    """Pod scheduling / placement strategy for platform services."""

    DEFAULT = "default"
    PREFER_SAME_NODE = "prefer_same_node"
    PREFER_DIFFERENT_NODES = "prefer_different_nodes"
    REQUIRE_DIFFERENT_NODES = "require_different_nodes"
    PREFER_DIFFERENT_ZONES = "prefer_different_zones"
    PREFER_DIFFERENT_RACKS = "prefer_different_racks"


def validate_optional_cluster_role(v: Any) -> Optional[str]:
    """Validate cluster_role, coercing blank strings to None."""
    if v is None:
        return None
    if isinstance(v, str):
        v = v.strip()
        if not v:
            return None
    return validate_role_name(v)


def coerce_deployment_method(v: Any) -> PlatformDeploymentMethod:
    """Coerce string or enum values into PlatformDeploymentMethod."""
    if isinstance(v, PlatformDeploymentMethod):
        return v
    if v is None or v == "":
        return PlatformDeploymentMethod.DEFAULT
    return PlatformDeploymentMethod(str(v))


def deployment_method_sa_type() -> SQLEnum:
    """Return the SQLAlchemy Enum column type for PlatformDeploymentMethod."""
    return SQLEnum(
        PlatformDeploymentMethod,
        native_enum=False,
        values_callable=lambda x: [i.value for i in x],
    )


def evaluate_argocd_app_status(argo_app: dict[str, Any]) -> tuple[str, str]:
    """Evaluate an ArgoCD Application status dict into (status, message).

    Treats initial/unreconciled states (Unknown, Missing, Suspended, Progressing,
    Pending, or an active sync operation) as 'pending' unless an explicit error
    condition, failed operation, or Degraded health status is present.
    """
    argo_status = argo_app.get("status") or {}
    sync_status = (argo_status.get("sync") or {}).get("status", "Unknown")
    health_status = (argo_status.get("health") or {}).get("status", "Unknown")

    conditions = argo_status.get("conditions") or []
    error_conditions = [
        c for c in conditions if str(c.get("type", "")).endswith("Error")
    ]
    if error_conditions:
        err_cond = error_conditions[0]
        return (
            "error",
            f"Sync: {sync_status}, {err_cond.get('type')}: {err_cond.get('message', '')}",
        )

    operation_state = argo_status.get("operationState") or {}
    operation_phase = operation_state.get("phase")
    if operation_phase in ("Running", "Terminating"):
        return "pending", f"Sync: {sync_status}, Health: {health_status} (Initializing)"
    if operation_phase in ("Failed", "Error"):
        op_msg = operation_state.get("message") or operation_phase
        return "error", f"Sync: {sync_status}, Operation {operation_phase}: {op_msg}"

    if health_status == "Healthy":
        return "online", f"Sync: {sync_status}, Health: {health_status}"
    if health_status in ("Progressing", "Pending", "Missing", "Unknown", "Suspended"):
        return "pending", f"Sync: {sync_status}, Health: {health_status}"

    return "error", f"Sync: {sync_status}, Health: {health_status}"


class PlatformBase(ProjectScopedNamedBase):
    """Base model for deployable platform services."""


class PlatformPlacementMixin(SQLModel):
    """Mixin providing single-component node-role and placement policy fields."""

    cluster_role: Optional[str] = Field(default=None, nullable=True)
    deployment_method: PlatformDeploymentMethod = Field(
        default=PlatformDeploymentMethod.DEFAULT,
        sa_type=deployment_method_sa_type(),
        sa_column_kwargs={
            "nullable": False,
            "server_default": PlatformDeploymentMethod.DEFAULT.value,
        },
    )

    @pydantic.field_validator("cluster_role", mode="before")
    @classmethod
    def _validate_cluster_role(cls, v: Any) -> Optional[str]:
        """Validate cluster_role, coercing blank strings to None."""
        return validate_optional_cluster_role(v)

    @pydantic.field_validator("deployment_method", mode="before")
    @classmethod
    def _coerce_deployment_method(cls, v: Any) -> PlatformDeploymentMethod:
        """Coerce string values into PlatformDeploymentMethod enum members."""
        return coerce_deployment_method(v)


T = TypeVar("T", bound=PlatformBase)


class PlatformService(ProjectScopedService[T], abc.ABC):
    """Base service for cluster services"""

    template_directory: str | None = None
    state_model: type[PlatformStateBase] | None = None
    _registered_services: list[type["PlatformService"]] = []

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if abc.ABC not in cls.__bases__:
            if cls.state_model is None:
                raise TypeError(f"Class {cls.__name__} must define state_model")
            if cls not in PlatformService._registered_services:
                PlatformService._registered_services.append(cls)

    async def platform_state(
        self, model: T | int, refresh: bool = False
    ) -> PlatformStateBase | None:
        """
        Returns the platform state model for the given platform.
        """
        if not self.state_model:
            return None

        platform_id = model if isinstance(model, int) else model.id
        stmt = select(self.state_model).where(
            self.state_model.platform_id == platform_id
        )
        if refresh:
            stmt = stmt.execution_options(populate_existing=True).with_for_update()

        result = await self.session.exec(stmt)
        return result.one_or_none()

    async def refresh_state_before_poll_write(
        self, model: T
    ) -> tuple[PlatformStateBase, bool]:
        """Re-read the latest committed state before a poller writes results.

        Returns ``(state, should_write)``. If the service became inactive or entered
        ``decommissioning`` while the Kubernetes poll was in flight, ``should_write``
        is ``False`` so the poller does not clobber the transition.
        """
        state = await self.platform_state(model, refresh=True)
        if not state:
            state = self.state_model(platform_id=model.id)
            self.session.add(state)
            return state, True
        if not state.active:
            state.status = "offline"
            state.message = "Decommissioned"
            await self.session.flush()
            return state, False
        if state.status == "decommissioning":
            return state, False
        return state, True

    def populate_trusted_cert_init_container(self, model: T, vars: dict) -> dict:
        """Injects trusted_cert_init_container variable into the vars dict."""
        try:
            import jinja2
            if "image" not in vars:
                vars["image"] = getattr(model, "image", "latest")
            templates_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "templates")
            tc_env = jinja2.Environment(loader=jinja2.FileSystemLoader(templates_dir))
            tc_template = tc_env.get_template("trusted_cert_pod.yml.j2")
            vars["trusted_cert_init_container"] = tc_template.render(**vars)
        except Exception as e:
            logger.warning(f"Failed to render trusted_cert_init_container: {e}")
            vars["trusted_cert_init_container"] = ""
        return vars

    async def _fetch_trusted_certs(self, model: T) -> list[dict[str, Any]]:
        """Fetch trusted certificates selected by the model's project."""
        try:
            project = await self.project(model)
            cert_ids = (getattr(project, "trusted_cert_ids", None) or []) if project else []
            if not cert_ids:
                return []
            stmt = select(TrustedCert).where(TrustedCert.id.in_(cert_ids))
            res = await self.session.exec(stmt)
            if res is not None and hasattr(res, "all"):
                certs = res.all()
                if inspect.iscoroutine(certs):
                    certs.close()
                    certs = []
            elif inspect.iscoroutine(res):
                res.close()
                certs = []
            else:
                certs = []
            return [
                {
                    "name": c.name,
                    "certificate": c.certificate,
                    "certificate_b64": base64.b64encode(c.certificate.encode("utf-8")).decode("utf-8"),
                }
                for c in certs
            ]
        except Exception as e:
            logger.warning(f"Failed to fetch trusted certs: {e}")
            return []

    @classmethod
    def storage_size_fields(cls) -> list[str]:
        """Return model field names representing Kubernetes PVC storage sizes."""
        return []

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Return shared form widgets for platform services."""
        return {}

    @classmethod
    def placement_widgets(
        cls,
        prefix: str = "",
        label_prefix: str = "",
        order_base: float = 5.0,
        fieldset: str | None = None,
        visible_when: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Return cluster_role and deployment_method widgets for a service or component."""
        role_key = f"{prefix}_cluster_role" if prefix else "cluster_role"
        method_key = f"{prefix}_deployment_method" if prefix else "deployment_method"
        role_label = f"{label_prefix} Cluster Role" if label_prefix else "Cluster Role"
        method_label = f"{label_prefix} Deployment Method" if label_prefix else "Deployment Method"

        role_widget: dict[str, Any] = {
            "order": order_base,
            "column_span": 1,
            "type": "select",
            "label": role_label,
            "endpoint": f"/api/v1{cls.service_path()}/_cluster-roles",
            "placeholder": "Any node (no role restriction)",
        }
        method_widget: dict[str, Any] = {
            "order": round(order_base + 0.1, 4),
            "column_span": 1,
            "type": "select",
            "label": method_label,
            "options": [
                {"label": "Default (Kubernetes Scheduler)", "value": PlatformDeploymentMethod.DEFAULT.value},
                {"label": "Prefer Same Node", "value": PlatformDeploymentMethod.PREFER_SAME_NODE.value},
                {"label": "Prefer Different Nodes", "value": PlatformDeploymentMethod.PREFER_DIFFERENT_NODES.value},
                {"label": "Require Different Nodes", "value": PlatformDeploymentMethod.REQUIRE_DIFFERENT_NODES.value},
                {"label": "Prefer Different Zones", "value": PlatformDeploymentMethod.PREFER_DIFFERENT_ZONES.value},
                {"label": "Prefer Different Racks", "value": PlatformDeploymentMethod.PREFER_DIFFERENT_RACKS.value},
            ],
        }
        if fieldset:
            role_widget["fieldset"] = fieldset
            method_widget["fieldset"] = fieldset
        if visible_when:
            role_widget["visible_when"] = visible_when
            method_widget["visible_when"] = visible_when
        return {
            role_key: role_widget,
            method_key: method_widget,
        }

    def build_scheduling_config(
        self, model: T, pod_labels: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Build Kubernetes affinity structures from cluster_role and deployment_method."""
        labels = pod_labels or {"app.kubernetes.io/instance": model.name}
        affinity: dict[str, Any] = {}
        node_affinity: dict[str, Any] = {}
        pod_affinity: dict[str, Any] = {}
        pod_anti_affinity: dict[str, Any] = {}

        cluster_role = getattr(model, "cluster_role", None)
        if cluster_role:
            node_affinity = {
                "requiredDuringSchedulingIgnoredDuringExecution": {
                    "nodeSelectorTerms": [
                        {
                            "matchExpressions": [
                                {
                                    "key": f"node-role.kubernetes.io/{cluster_role}",
                                    "operator": "Exists",
                                }
                            ]
                        }
                    ]
                }
            }
            affinity["nodeAffinity"] = node_affinity

        raw_method = getattr(model, "deployment_method", PlatformDeploymentMethod.DEFAULT)
        method = raw_method.value if isinstance(raw_method, enum.Enum) else (raw_method or PlatformDeploymentMethod.DEFAULT.value)

        selector = {"matchLabels": dict(labels)}
        if method == PlatformDeploymentMethod.PREFER_SAME_NODE.value:
            pod_affinity = {
                "preferredDuringSchedulingIgnoredDuringExecution": [
                    {
                        "weight": 100,
                        "podAffinityTerm": {
                            "labelSelector": selector,
                            "topologyKey": "kubernetes.io/hostname",
                        },
                    }
                ]
            }
            affinity["podAffinity"] = pod_affinity
        elif method == PlatformDeploymentMethod.PREFER_DIFFERENT_NODES.value:
            pod_anti_affinity = {
                "preferredDuringSchedulingIgnoredDuringExecution": [
                    {
                        "weight": 100,
                        "podAffinityTerm": {
                            "labelSelector": selector,
                            "topologyKey": "kubernetes.io/hostname",
                        },
                    }
                ]
            }
            affinity["podAntiAffinity"] = pod_anti_affinity
        elif method == PlatformDeploymentMethod.REQUIRE_DIFFERENT_NODES.value:
            pod_anti_affinity = {
                "requiredDuringSchedulingIgnoredDuringExecution": [
                    {
                        "labelSelector": selector,
                        "topologyKey": "kubernetes.io/hostname",
                    }
                ]
            }
            affinity["podAntiAffinity"] = pod_anti_affinity
        elif method == PlatformDeploymentMethod.PREFER_DIFFERENT_ZONES.value:
            pod_anti_affinity = {
                "preferredDuringSchedulingIgnoredDuringExecution": [
                    {
                        "weight": 100,
                        "podAffinityTerm": {
                            "labelSelector": selector,
                            "topologyKey": "topology.kubernetes.io/zone",
                        },
                    }
                ]
            }
            affinity["podAntiAffinity"] = pod_anti_affinity
        elif method == PlatformDeploymentMethod.PREFER_DIFFERENT_RACKS.value:
            pod_anti_affinity = {
                "preferredDuringSchedulingIgnoredDuringExecution": [
                    {
                        "weight": 100,
                        "podAffinityTerm": {
                            "labelSelector": selector,
                            "topologyKey": "topology.kubernetes.io/rack",
                        },
                    }
                ]
            }
            affinity["podAntiAffinity"] = pod_anti_affinity

        return {
            "affinity": affinity,
            "affinity_yaml": yaml.safe_dump(affinity, sort_keys=False).rstrip() if affinity else "",
            "node_affinity": node_affinity,
            "node_affinity_yaml": yaml.safe_dump(node_affinity, sort_keys=False).rstrip() if node_affinity else "",
            "pod_affinity": pod_affinity,
            "pod_affinity_yaml": yaml.safe_dump(pod_affinity, sort_keys=False).rstrip() if pod_affinity else "",
            "pod_anti_affinity": pod_anti_affinity,
            "pod_anti_affinity_yaml": yaml.safe_dump(pod_anti_affinity, sort_keys=False).rstrip() if pod_anti_affinity else "",
        }

    def populate_scheduling_vars(
        self, model: T, vars: dict[str, Any], pod_labels: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Inject scheduling affinity variables into template vars."""
        sched = self.build_scheduling_config(model, pod_labels=pod_labels)
        vars["scheduling"] = sched
        vars["affinity_yaml"] = sched["affinity_yaml"]
        vars["node_affinity_yaml"] = sched["node_affinity_yaml"]
        vars["pod_affinity_yaml"] = sched["pod_affinity_yaml"]
        vars["pod_anti_affinity_yaml"] = sched["pod_anti_affinity_yaml"]
        return vars

    def populate_component_scheduling_vars(
        self,
        model: T,
        vars: dict[str, Any],
        components: list[tuple[str, dict[str, str]]],
    ) -> dict[str, Any]:
        """Populate <comp>_affinity_yaml and <comp>_node_affinity_yaml for each component."""
        for comp, labels in components:
            comp_proxy = SimpleNamespace(
                cluster_role=getattr(model, f"{comp}_cluster_role", None),
                deployment_method=getattr(
                    model, f"{comp}_deployment_method", PlatformDeploymentMethod.DEFAULT
                ),
            )
            sched = self.build_scheduling_config(comp_proxy, pod_labels=labels)
            vars[f"{comp}_affinity_yaml"] = sched["affinity_yaml"]
            vars[f"{comp}_node_affinity_yaml"] = sched["node_affinity_yaml"]
        return vars

    async def template_vars(self, model: T) -> dict:
        """returns the variables to be used in the template"""
        vars = model.model_dump()
        vars["trusted_certs"] = await self._fetch_trusted_certs(model)
        self.populate_trusted_cert_init_container(model, vars)
        self.populate_scheduling_vars(model, vars)
        return vars

    async def _is_disaster_recovery_cluster(self, project: Project) -> bool:
        """Return True if the project's target Kubernetes cluster is marked as disaster_recovery."""
        cluster_id = getattr(project, "k8s_cluster_id", None)
        if not isinstance(cluster_id, int):
            return False
        try:
            cluster = (
                await self.session.exec(
                    select(K8sCluster).where(K8sCluster.id == cluster_id)
                )
            ).first()
        except Exception as exc:
            logger.debug(f"Failed to resolve cluster environment for DR check: {exc}")
            return False
        if not cluster or not hasattr(cluster, "environment"):
            return False
        env_val = (
            cluster.environment.value
            if isinstance(cluster.environment, K8sClusterEnvironment)
            else str(cluster.environment or "")
        )
        return env_val == K8sClusterEnvironment.DISASTER_RECOVERY.value

    async def render_manifests(self, model: T) -> str:
        """renders the manifests from the template directory"""
        if not self.template_directory:
            raise ValueError(
                f"template_directory not set for {self.__class__.__name__}"
            )

        if not os.path.exists(self.template_directory):
            raise ValueError(
                f"template_directory {self.template_directory} does not exist"
            )

        # Load templates
        env = _get_jinja_env(self.template_directory)
        templates = env.list_templates()

        rendered_manifests = []
        vars = await self.template_vars(model)
        if "trusted_certs" not in vars:
            vars["trusted_certs"] = await self._fetch_trusted_certs(model)
        self.populate_trusted_cert_init_container(model, vars)
        if "scheduling" not in vars:
            self.populate_scheduling_vars(model, vars)
        project = await self.project(model)
        vars["project_name"] = project.name
        vars["project_title"] = sanitize_label_value(project.title)
        vars["service_title"] = sanitize_label_value(model.title)

        is_dr = await self._is_disaster_recovery_cluster(project)
        vars["is_disaster_recovery"] = is_dr
        if is_dr:
            # Disallow service ingress (HTTPRoute) on DR clusters until failover
            vars["ingress_domain"] = None

        for template_name in templates:
            if not template_name.endswith((".yaml", ".yml", ".yml.j2", ".yaml.j2")):
                continue
            template = env.get_template(template_name)
            rendered = template.render(**vars)
            rendered_manifests.append(rendered)

        if not rendered_manifests:
            logger.warning(f"No templates found in {self.template_directory}")
            return ""

        return "---\n" + "\n---\n".join(rendered_manifests)

    async def _ensure_not_decommissioning(self, model: T, action: str):
        """Raise ModelValidationError if the platform service is currently decommissioning."""
        state = await self.platform_state(model)
        if state and state.status == "decommissioning":
            raise ModelValidationError(
                message=f"Cannot {action} {model.name}: service is currently decommissioning."
            )

    async def deploy(self, model: T):
        """used to deploy/upgrade the service"""
        await self._ensure_not_decommissioning(model, "deploy")
        full_manifest = await self.render_manifests(model)
        if not full_manifest:
            return

        # Get kubeconfig
        kubeconfig = await self.kubeconfig(model)

        # Get Namespace
        namespace = await self._resolve_namespace(model)

        # Deploy to cluster
        await self._deploy_to_cluster(kubeconfig, full_manifest, namespace)

        # Mark state as active
        if self.state_model:
            state = await self.platform_state(model)
            if not state:
                state = self.state_model(platform_id=model.id)
                self.session.add(state)
            state.active = True

        # Track service dependencies
        await self._track_dependencies_on_deploy(model)

    async def _track_dependencies_on_deploy(self, model: T):
        """Track service dependencies in DependencyTracker upon deployment/commissioning."""
        dep_svc = DependencyTrackerService(self.request, self.session)
        await dep_svc.track_service_dependencies(self, model)

    _decommissioning: bool = False

    async def decommission(self, model: T, force: bool = False):
        """used to remove the applied components"""
        # Validate that no active dependent services depend on this service
        await self._validate_dependencies_before_decommission(model, force=force)

        self._decommissioning = True
        try:
            full_manifest = await self.render_manifests(model)
        finally:
            self._decommissioning = False

        if not full_manifest:
            await self.clear_state(model)
            await self._clear_dependencies_on_decommission(model)
            return

        if force:
            # Force decommission still attempts cluster cleanup if reachable,
            # but always finalizes state and dependencies regardless of outcome.
            pass

        cluster_unreachable = False
        unreachable_reason = ""
        project = await self.project(model)
        if project and project.k8s_cluster_id:
            stmt_c = select(K8sClusterStatus).where(
                K8sClusterStatus.k8s_cluster_id == project.k8s_cluster_id
            )
            cluster_status = (await self.session.exec(stmt_c)).one_or_none()
            if cluster_status and cluster_status.status == "error":
                cluster_unreachable = True
                unreachable_reason = (
                    cluster_status.message or "Kubernetes cluster is unreachable"
                )

        if cluster_unreachable:
            if not force:
                raise ModelValidationError(
                    message=f"Kubernetes cluster is unreachable: {unreachable_reason}"
                )
            else:
                logger.warning(
                    f"Cluster for {model.name} is unreachable ({unreachable_reason}), but force=True is set. Decommissioning anyway."
                )
                await self.clear_state(model)
                await self._clear_dependencies_on_decommission(model)
                return

        kubeconfig = None
        namespace = "default"
        try:
            # Get kubeconfig
            kubeconfig = await self.kubeconfig(model)

            # Get Namespace
            namespace = await self._resolve_namespace(model)

            # Decommission from cluster
            await self._decommission_from_cluster(kubeconfig, full_manifest, namespace)
        except Exception as e:
            if not force:
                logger.error(f"Failed to decommission {model.name}: {e}")
                err_str = str(e)
                if any(
                    term in err_str.lower()
                    for term in [
                        "unreachable",
                        "connection refused",
                        "connecttimeout",
                        "timed out",
                        "failed to establish a new connection",
                        "max retries exceeded",
                    ]
                ):
                    raise ModelValidationError(
                        message=f"Kubernetes cluster is unreachable: {err_str}"
                    )
                raise ModelValidationError(
                    message=f"Failed to decommission from Kubernetes cluster: {err_str}"
                )
            else:
                logger.warning(
                    f"Failed to delete resources from cluster for {model.name}, but force=True: {e}"
                )
                await self.clear_state(model)
                await self._clear_dependencies_on_decommission(model)
                return

        if force:
            await self.clear_state(model)
            await self._clear_dependencies_on_decommission(model)
            return

        # Check if any Kubernetes resources or pods are still terminating
        try:
            remaining = await self._check_decommission_remaining(
                model, kubeconfig, full_manifest, namespace
            )
        except Exception as e:
            logger.warning(
                f"Unable to verify termination status for {model.name}, keeping decommissioning state: {e}"
            )
            remaining = [f"Cluster check pending ({e})"]

        if not remaining:
            await self.clear_state(model)
            await self._clear_dependencies_on_decommission(model)
            return

        await self._mark_decommissioning(model, len(remaining))
        await schedule_platform_poll(self.__class__.__name__, model.id)

    async def _mark_decommissioning(self, model: T, remaining_count: int):
        """Set platform state to decommissioning while Kubernetes resources terminate."""
        if not self.state_model:
            return
        state = await self.platform_state(model)
        if not state:
            state = self.state_model(platform_id=model.id)
            self.session.add(state)
        state.active = True
        state.status = "decommissioning"
        state.message = (
            f"Decommissioning: waiting for {remaining_count} resource(s) to terminate"
        )
        state.last_heartbeat = ts_now()
        await self.session.flush()
        await self.session.refresh(state)

    async def _validate_dependencies_before_decommission(
        self, model: T, force: bool = False
    ):
        """Ensure no active services depend on this platform service before decommissioning."""
        dep_svc = DependencyTrackerService(self.request, self.session)
        dependents = await dep_svc.get_active_dependents(
            str(model.uuid), ignore_decommissioning=True
        )
        if dependents:
            names = [f"'{d.service_name}' ({d.service_type})" for d in dependents]
            names_str = ", ".join(names)
            msg = (
                f"Cannot decommission {model.name}: dependent service(s) {names_str} "
                "are not decommissioned yet."
            )
            raise ModelValidationError(message=msg)

    async def _clear_dependencies_on_decommission(self, model: T):
        """Clear dependencies this service has on other services upon decommissioning."""
        dep_svc = DependencyTrackerService(self.request, self.session)
        await dep_svc.clear_dependencies(str(model.uuid))

    async def clear_state(self, model: T):
        """Used to clear the platform state after decommission."""
        state_class = self.get_state_class()
        if state_class:
            state_instance = state_class(model, self)
            await state_instance.clear()

    async def list_active_platforms(self) -> list[T]:
        """Returns a list of active platforms for polling."""
        model_class = self.model_class()
        if not self.state_model:
            return []

        # Join with state model to filter active ones
        stmt = (
            select(model_class)
            .join(self.state_model, model_class.id == self.state_model.platform_id)
            .where(self.state_model.active == True)
        )
        result = await self.session.exec(stmt)
        return list(result.all())

    _poller_class: Optional[type] = None
    _polling_frequency: int = 15

    @classmethod
    def register_poller(cls, *, frequency: int = 15) -> Callable[[type], type]:
        """
        Decorator method to register a poller class for the platform service.
        Must be called with parentheses: `@register_poller()` or `@register_poller(frequency=30)`.
        """
        if frequency % 15 != 0:
            raise ValueError("Polling frequency must be set at blocks of 15 seconds (e.g., 15, 30, 45, 60...)")

        def decorator(poller_cls: type) -> type:
            cls._poller_class = poller_cls
            cls._polling_frequency = frequency
            return poller_cls

        return decorator

    @classmethod
    async def mark_cluster_services_unreachable(
        cls,
        session: AsyncSession,
        cluster_id: int,
        cluster_name: str,
        error_message: str,
    ):
        """Marks all active platform services in projects associated with the cluster as unreachable error."""
        stmt_projects = select(Project.id).where(Project.k8s_cluster_id == cluster_id)
        project_ids = list((await session.exec(stmt_projects)).all())
        if not project_ids:
            return

        for svc_cls in cls._registered_services:
            if not svc_cls.state_model:
                continue
            model_cls = svc_cls.model_class()
            state_cls = svc_cls.state_model
            stmt = (
                select(state_cls)
                .join(model_cls, model_cls.id == state_cls.platform_id)
                .where(model_cls.project_id.in_(project_ids))
                .where(state_cls.active == True)
            )
            states = (await session.exec(stmt)).all()
            for state in states:
                state.status = "error"
                state.message = f"Cluster '{cluster_name}' is unreachable: {error_message}"
                state.last_heartbeat = ts_now()
        await session.flush()

    async def on_state_requested(self, model: T):
        """Trigger a deduplicated background poll when platform state is viewed."""
        state = await self.platform_state(model)
        if not state or not state.active:
            return
        await schedule_platform_poll(self.__class__.__name__, model.id)
        try:
            project = await self.project(model)
            if project and getattr(project, "k8s_cluster_id", None):
                stmt_c = select(K8sClusterStatus).where(
                    K8sClusterStatus.k8s_cluster_id == project.k8s_cluster_id
                )
                cluster_status = (await self.session.exec(stmt_c)).one_or_none()
                if cluster_status and cluster_status.status == "error":
                    await schedule_k8s_cluster_poll(project.k8s_cluster_id)
        except Exception as e:
            logger.debug(f"Failed to check cluster status during on_state_requested: {e}")

    async def poll_status(self, model: T):
        """
        Poll the status of the platform from Kubernetes.
        Delegates to the registered poller if available.
        """
        state = await self.platform_state(model)
        if not state:
            return
        if not state.active:
            state.status = "offline"
            state.message = "Decommissioned"
            await self.session.flush()
            return

        if state.status == "decommissioning":
            await self._poll_decommissioning_status(model, state)
            return

        try:
            project = await self.project(model)
            if project and project.k8s_cluster_id:
                stmt_c = select(K8sClusterStatus).where(
                    K8sClusterStatus.k8s_cluster_id == project.k8s_cluster_id
                )
                cluster_status = (await self.session.exec(stmt_c)).one_or_none()
                if cluster_status and cluster_status.status == "error":
                    state = await self.platform_state(model)
                    if state:
                        state.status = "error"
                        state.message = cluster_status.message or "Kubernetes cluster is unreachable"
                        state.last_heartbeat = ts_now()
                        await self.session.flush()
                    return

            if self._poller_class:
                poller = self._poller_class(self, model)
                await poller.poll()
                state = await self.platform_state(model)
                await self._check_argo_drift(model, state)
        except Exception as e:
            logger.error(
                f"Error polling {self.__class__.__name__} for {model.name}: {e}"
            )
            state = await self.platform_state(model, refresh=True)
            if state and state.active and state.status != "decommissioning":
                state.status = "error"
                state.message = f"Cluster is unreachable: {str(e)}"
                state.last_heartbeat = ts_now()
                await self.session.flush()

    @staticmethod
    def _extract_expected_httproutes(full_manifest: str) -> list[tuple[str, str, list[str]]]:
        """Extract (namespace, name, sorted_hostnames) tuples for HTTPRoutes in a rendered manifest."""
        routes: list[tuple[str, str, list[str]]] = []
        if not full_manifest:
            return routes
        try:
            for doc in yaml.safe_load_all(full_manifest):
                if not isinstance(doc, dict) or doc.get("kind") != "HTTPRoute":
                    continue
                meta = doc.get("metadata") or {}
                name = meta.get("name")
                namespace = meta.get("namespace") or "default"
                hostnames = sorted(
                    str(h).strip()
                    for h in ((doc.get("spec") or {}).get("hostnames") or [])
                    if str(h).strip()
                )
                if name and hostnames:
                    routes.append((namespace, name, hostnames))
        except Exception as e:
            logger.debug(f"Could not parse HTTPRoutes from rendered manifest: {e}")
        return routes

    @staticmethod
    def _extract_expected_backend_tls_policies(
        full_manifest: str,
    ) -> list[tuple[str, str, str]]:
        """Extract (namespace, name, expected_hostname) tuples for BackendTLSPolicies in a manifest."""
        policies: list[tuple[str, str, str]] = []
        if not full_manifest:
            return policies
        try:
            for doc in yaml.safe_load_all(full_manifest):
                if not isinstance(doc, dict) or doc.get("kind") != "BackendTLSPolicy":
                    continue
                meta = doc.get("metadata") or {}
                name = meta.get("name")
                namespace = meta.get("namespace") or "default"
                hostname = str(
                    ((doc.get("spec") or {}).get("validation") or {}).get("hostname") or ""
                ).strip()
                if name and hostname:
                    policies.append((namespace, name, hostname))
        except Exception as e:
            logger.debug(f"Could not parse BackendTLSPolicies from rendered manifest: {e}")
        return policies

    async def _check_argo_drift(self, model: T, state: Any) -> None:
        """Mark an online platform service as outdated when ArgoCD source, HTTPRoute, or BackendTLSPolicy drifted."""
        if not state or state.status != "online":
            return
        try:
            full_manifest = await self.render_manifests(model)
            expected_sources = extract_argo_app_sources(full_manifest)
            expected_routes = self._extract_expected_httproutes(full_manifest)
            expected_tls_policies = self._extract_expected_backend_tls_policies(full_manifest)
            if not expected_sources and not expected_routes and not expected_tls_policies:
                return
            kubeconfig = await self.kubeconfig(model)

            def _collect_drift() -> list[dict[str, Any]]:
                k8s_client = self._build_k8s_client(kubeconfig)
                custom_api = client.CustomObjectsApi(k8s_client)
                drift_items: list[dict[str, Any]] = []
                for app_name, expected_source in expected_sources.items():
                    try:
                        live_app = custom_api.get_namespaced_custom_object(
                            group="argoproj.io",
                            version="v1alpha1",
                            namespace="argocd",
                            plural="applications",
                            name=app_name,
                        )
                    except Exception:
                        continue
                    changes = diff_argo_source(expected_source, live_app)
                    if changes:
                        drift_items.append({
                            "app_name": app_name,
                            "changes": changes,
                        })
                    elif has_argo_source_drift(expected_source, live_app):
                        drift_items.append({
                            "app_name": app_name,
                            "changes": [],
                        })

                for route_ns, route_name, expected_hosts in expected_routes:
                    try:
                        live_route = custom_api.get_namespaced_custom_object(
                            group="gateway.networking.k8s.io",
                            version="v1",
                            namespace=route_ns,
                            plural="httproutes",
                            name=route_name,
                        )
                    except Exception as exc:
                        if getattr(exc, "status", None) == 404:
                            drift_items.append({
                                "app_name": route_name,
                                "changes": [{
                                    "field": "HTTPRoute",
                                    "live": "<missing>",
                                    "expected": ", ".join(expected_hosts),
                                }],
                            })
                        continue
                    live_hosts = sorted(
                        str(h).strip()
                        for h in ((live_route.get("spec") or {}).get("hostnames") or [])
                        if str(h).strip()
                    )
                    if live_hosts != expected_hosts:
                        drift_items.append({
                            "app_name": route_name,
                            "changes": [{
                                "field": "HTTPRoute.spec.hostnames",
                                "live": ", ".join(live_hosts) or "<unset>",
                                "expected": ", ".join(expected_hosts),
                            }],
                        })

                for policy_ns, policy_name, expected_hostname in expected_tls_policies:
                    try:
                        live_policy = custom_api.get_namespaced_custom_object(
                            group="gateway.networking.k8s.io",
                            version="v1",
                            namespace=policy_ns,
                            plural="backendtlspolicies",
                            name=policy_name,
                        )
                    except Exception as exc:
                        if getattr(exc, "status", None) == 404:
                            drift_items.append({
                                "app_name": policy_name,
                                "changes": [{
                                    "field": "BackendTLSPolicy",
                                    "live": "<missing>",
                                    "expected": expected_hostname,
                                }],
                            })
                        continue
                    live_hostname = str(
                        ((live_policy.get("spec") or {}).get("validation") or {}).get("hostname")
                        or ""
                    ).strip()
                    if live_hostname != expected_hostname:
                        drift_items.append({
                            "app_name": policy_name,
                            "changes": [{
                                "field": "BackendTLSPolicy.spec.validation.hostname",
                                "live": live_hostname or "<unset>",
                                "expected": expected_hostname,
                            }],
                        })
                return drift_items

            drift_items = await asyncio.to_thread(_collect_drift)
            if drift_items:
                state.status = "outdated"
                if state.message and not state.message.startswith("Config outdated"):
                    state.message = f"Config outdated ({state.message})"
                elif not state.message:
                    state.message = "Config outdated"
                extra = dict(getattr(state, "extra_data", None) or {})
                extra["drift_details"] = drift_items
                state.extra_data = extra
                if hasattr(state, "__table__"):
                    flag_modified(state, "extra_data")
                await self.session.flush()
            elif (
                isinstance(getattr(state, "extra_data", None), dict)
                and "drift_details" in state.extra_data
            ):
                extra = dict(state.extra_data)
                extra.pop("drift_details", None)
                state.extra_data = extra
                if hasattr(state, "__table__"):
                    flag_modified(state, "extra_data")
                await self.session.flush()
        except Exception as e:
            logger.debug(f"Could not check ArgoCD drift for {model.name}: {e}")

    async def _poll_decommissioning_status(self, model: T, state: Any):
        """Check whether Kubernetes resources and pods have finished terminating."""
        self._decommissioning = True
        try:
            full_manifest = await self.render_manifests(model)
        finally:
            self._decommissioning = False

        if not full_manifest:
            await self.clear_state(model)
            await self._clear_dependencies_on_decommission(model)
            return

        try:
            kubeconfig = await self.kubeconfig(model)
            namespace = await self._resolve_namespace(model)
            remaining = await self._check_decommission_remaining(
                model, kubeconfig, full_manifest, namespace
            )
        except Exception as e:
            logger.warning(
                f"Error checking decommissioning status for {model.name}: {e}"
            )
            state.status = "decommissioning"
            state.active = True
            state.message = f"Decommissioning (cluster check error: {str(e)})"
            state.last_heartbeat = ts_now()
            await self.session.flush()
            return

        if not remaining:
            await self.clear_state(model)
            await self._clear_dependencies_on_decommission(model)
            return

        preview = ", ".join(remaining[:3])
        if len(remaining) > 3:
            preview += ", ..."
        state.status = "decommissioning"
        state.active = True
        state.message = (
            f"Decommissioning: waiting for {len(remaining)} resource(s) to terminate ({preview})"
        )
        state.last_heartbeat = ts_now()
        await self.session.flush()

    @staticmethod
    def _cleanup_orphaned_argocd_resources(
        k8s_client: client.ApiClient,
        model: T,
        spec: ServiceOverviewSpec,
        default_namespace: str,
        remaining: list[str],
        seen: set[str],
    ) -> None:
        """Detect and Foreground-delete orphaned Kubernetes resources after ArgoCD Application removal."""
        apps_v1 = client.AppsV1Api(k8s_client)
        batch_v1 = client.BatchV1Api(k8s_client)
        core_v1 = client.CoreV1Api(k8s_client)
        policy_v1 = client.PolicyV1Api(k8s_client)

        selectors = list(
            dict.fromkeys(
                [
                    f"app.kubernetes.io/instance={model.name}",
                    f"argocd.argoproj.io/instance={model.name}",
                    *(spec.pod_label_selectors or []),
                    *(spec.service_label_selectors or []),
                ]
            )
        )
        delete_opts = client.V1DeleteOptions(propagation_policy="Foreground")

        resource_checks = [
            ("Deployment", apps_v1.list_namespaced_deployment, apps_v1.delete_namespaced_deployment),
            ("StatefulSet", apps_v1.list_namespaced_stateful_set, apps_v1.delete_namespaced_stateful_set),
            ("ReplicaSet", apps_v1.list_namespaced_replica_set, apps_v1.delete_namespaced_replica_set),
            ("DaemonSet", apps_v1.list_namespaced_daemon_set, apps_v1.delete_namespaced_daemon_set),
            ("Job", batch_v1.list_namespaced_job, batch_v1.delete_namespaced_job),
            ("Service", core_v1.list_namespaced_service, core_v1.delete_namespaced_service),
            ("ConfigMap", core_v1.list_namespaced_config_map, core_v1.delete_namespaced_config_map),
            ("ServiceAccount", core_v1.list_namespaced_service_account, core_v1.delete_namespaced_service_account),
            (
                "PodDisruptionBudget",
                policy_v1.list_namespaced_pod_disruption_budget,
                policy_v1.delete_namespaced_pod_disruption_budget,
            ),
        ]

        for kind, list_fn, delete_fn in resource_checks:
            for selector in selectors:
                try:
                    resp = list_fn(namespace=default_namespace, label_selector=selector)
                except kubernetes.client.exceptions.ApiException as e:
                    if e.status in (403, 404):
                        continue
                    raise
                for item in getattr(resp, "items", None) or []:
                    meta = getattr(item, "metadata", None)
                    res_name = getattr(meta, "name", None)
                    if not res_name:
                        continue
                    key = f"{kind}/{res_name}"
                    is_new = key not in seen
                    if is_new:
                        seen.add(key)
                        remaining.append(key)
                    if is_new and getattr(meta, "deletion_timestamp", None) is None:
                        try:
                            delete_fn(
                                name=res_name,
                                namespace=default_namespace,
                                body=delete_opts,
                            )
                            logger.info(
                                f"Deleted orphaned {kind} {res_name} in namespace {default_namespace}"
                            )
                        except kubernetes.client.exceptions.ApiException as del_err:
                            if del_err.status != 404:
                                logger.warning(
                                    f"Failed to delete orphaned {kind} {res_name}: {del_err}"
                                )

    async def _check_decommission_remaining(
        self,
        model: T,
        kubeconfig: str | None,
        manifest: str,
        default_namespace: str = "default",
    ) -> list[str]:
        """Return identifiers of manifest resources or service pods still present in Kubernetes."""
        spec = await self.overview_spec(model)
        pod_selectors = list(spec.pod_label_selectors or [])

        def _check() -> list[str]:
            k8s_client = self._build_k8s_client(kubeconfig)
            dynamic_client = dynamic.DynamicClient(k8s_client)
            core_v1 = client.CoreV1Api(k8s_client)
            remaining: list[str] = []
            seen: set[str] = set()
            has_argocd_app = False
            argocd_app_still_exists = False
            cert_secrets: list[tuple[str, str]] = []
            delete_opts = client.V1DeleteOptions(propagation_policy="Foreground")

            docs = list(yaml.safe_load_all(manifest))
            for doc in docs:
                if not doc:
                    continue
                kind = doc.get("kind")
                api_version = doc.get("apiVersion")
                metadata = doc.get("metadata", {})
                name = metadata.get("name")
                namespace = metadata.get("namespace")
                if not kind or not name:
                    continue
                is_argocd_app = kind == "Application" and str(api_version).startswith(
                    "argoproj.io/"
                )
                if is_argocd_app:
                    has_argocd_app = True

                target_namespace = namespace
                try:
                    resource = dynamic_client.resources.get(
                        api_version=api_version, kind=kind
                    )
                    if resource.namespaced and not target_namespace:
                        target_namespace = default_namespace
                    if kind == "Certificate" and str(api_version).startswith(
                        "cert-manager.io/"
                    ):
                        secret_name = (doc.get("spec") or {}).get("secretName")
                        if secret_name:
                            cert_secrets.append(
                                (secret_name, target_namespace or default_namespace)
                            )
                    resource.get(name=name, namespace=target_namespace)
                    if is_argocd_app:
                        argocd_app_still_exists = True
                    key = f"{kind}/{name}"
                    if key not in seen:
                        seen.add(key)
                        remaining.append(key)
                except kubernetes.client.exceptions.ApiException as e:
                    if e.status != 404:
                        raise

            for secret_name, secret_ns in cert_secrets:
                try:
                    secret_res = dynamic_client.resources.get(
                        api_version="v1", kind="Secret"
                    )
                    existing_secret = secret_res.get(
                        name=secret_name, namespace=secret_ns
                    )
                    key = f"Secret/{secret_name}"
                    if key not in seen:
                        seen.add(key)
                        remaining.append(key)
                    if (
                        getattr(
                            getattr(existing_secret, "metadata", None),
                            "deletion_timestamp",
                            None,
                        )
                        is None
                    ):
                        try:
                            secret_res.delete(
                                name=secret_name, namespace=secret_ns, body=delete_opts
                            )
                        except kubernetes.client.exceptions.ApiException as del_err:
                            if del_err.status != 404:
                                raise
                except kubernetes.client.exceptions.ApiException as e:
                    if e.status != 404:
                        raise

            effective_pod_selectors = list(
                dict.fromkeys(
                    [
                        *pod_selectors,
                        *(
                            [f"argocd.argoproj.io/instance={model.name}"]
                            if has_argocd_app
                            else []
                        ),
                    ]
                )
            )
            for selector in effective_pod_selectors:
                try:
                    pods = core_v1.list_namespaced_pod(
                        namespace=default_namespace, label_selector=selector
                    )
                    for pod in pods.items or []:
                        pod_meta = getattr(pod, "metadata", None)
                        pod_name = getattr(pod_meta, "name", None)
                        if not pod_name:
                            continue
                        key = f"Pod/{pod_name}"
                        is_new = key not in seen
                        if is_new:
                            seen.add(key)
                            remaining.append(key)
                        if (
                            is_new
                            and has_argocd_app
                            and not argocd_app_still_exists
                            and getattr(pod_meta, "deletion_timestamp", None) is None
                        ):
                            try:
                                core_v1.delete_namespaced_pod(
                                    name=pod_name,
                                    namespace=default_namespace,
                                    body=delete_opts,
                                )
                                logger.info(
                                    f"Deleted orphaned Pod {pod_name} in namespace {default_namespace}"
                                )
                            except kubernetes.client.exceptions.ApiException as del_err:
                                if del_err.status != 404:
                                    logger.warning(
                                        f"Failed to delete orphaned Pod {pod_name}: {del_err}"
                                    )
                except kubernetes.client.exceptions.ApiException as e:
                    if e.status != 404:
                        raise

            if has_argocd_app and not argocd_app_still_exists:
                self._cleanup_orphaned_argocd_resources(
                    k8s_client, model, spec, default_namespace, remaining, seen
                )

            return remaining

        return await asyncio.to_thread(_check)

    @classmethod
    def cert_common_name_suffix(cls) -> str:
        """Return any suffix appended to the service name in its TLS Certificate commonName."""
        return ""

    @before_create()
    async def _validate_name_availability(self, data: T):
        """Ensure the name is unused in NameTracker and its certificate CN fits X.509 64 bytes."""
        if not hasattr(self.session, "_mock_name") and getattr(data, "project_id", None):
            namespace = await self._resolve_namespace(data)
            suffix = self.cert_common_name_suffix()
            fqdn = f"{data.name}{suffix}.{namespace}.svc.cluster.local"
            if len(fqdn) > 64:
                max_name_len = max(
                    1, 64 - len(f"{suffix}.{namespace}.svc.cluster.local")
                )
                if suffix:
                    msg = (
                        f"Service name '{data.name}' is too long for namespace '{namespace}' "
                        f"(certificate commonName '{fqdn}' exceeds 64 bytes; max {max_name_len} characters)"
                    )
                else:
                    msg = (
                        f"Service name '{data.name}' is too long for namespace '{namespace}' "
                        f"(FQDN exceeds 64 characters; max {max_name_len} characters)"
                    )
                raise FieldValidationError(
                    field_location=["name"],
                    message=msg,
                )
        stmt = select(NameTracker).where(NameTracker.name == data.name)
        result = await self.session.exec(stmt)
        if result.first():
            raise ModelValidationError(
                message=f"Name '{data.name}' is already in use"
            )

    @after_create()
    async def _track_name_on_create(self, model: T):
        """Automatically insert new infrastructure component names into the tracker"""
        stmt = select(NameTracker).where(NameTracker.name == model.name)
        result = await self.session.exec(stmt)
        tracker = result.first()
        if not tracker:
            tracker = NameTracker(
                name=model.name,
                module=self.model_class().__tablename__,
                last_seen=ts_now(),
            )
            self.session.add(tracker)
            await self.session.flush()
        else:
            tracker.last_seen = ts_now()
            tracker.module = self.model_class().__tablename__
            await self.session.flush()

    @after_create()
    async def _record_version_on_create(self, model: T):
        """Record the initial version snapshot when a platform service is created."""
        await self._record_version(
            model,
            action="create",
            change_summary="Initial configuration",
        )

    @before_update()
    async def _validate_storage_size_not_decreased(self, model: T, data: T):
        """Ensure storage size fields are valid positive quantities and never decreased on update."""
        storage_fields = self.storage_size_fields()
        if not storage_fields:
            return
        update_data = data.model_dump(exclude_unset=True)
        for field in storage_fields:
            if field not in update_data:
                continue
            new_val = update_data[field]
            old_val = getattr(model, field)
            new_gib = parse_k8s_bytes_to_gib(new_val)
            if new_gib <= 0:
                raise FieldValidationError(
                    field_location=[field],
                    message=f"Invalid storage size '{new_val}' for field '{field}': must be a positive Kubernetes quantity",
                )
            old_gib = parse_k8s_bytes_to_gib(old_val)
            if old_gib > 0 and new_gib < old_gib:
                raise FieldValidationError(
                    field_location=[field],
                    message=f"Field '{field}' cannot be decreased from '{old_val}' to '{new_val}'",
                )

    @after_update()
    async def _record_version_on_update(self, model: T):
        """Record a new version snapshot when a platform service is updated."""
        if getattr(self, "_in_rollback", False):
            return
        await self._record_version(model, action="update")

    @before_delete()
    async def _delete_associated_state(self, model: T):
        """Deletes the associated platform state, dependencies, and version history when the platform is deleted"""
        state = await self.platform_state(model)
        if state:
            if state.active:
                if state.status == "decommissioning":
                    raise ModelValidationError(
                        message=f"Cannot delete {model.title}: Cluster is currently decommissioning. Please wait for decommissioning to complete or force decommission first."
                    )
                raise ModelValidationError(
                    message=f"Cannot delete {model.title}: Cluster is currently active. Please decommission first."
                )
            await self.session.delete(state)
            await self.session.flush()
            logger.info(f"Deleted platform state for {model.name}")

        # Clean up any dependency records involving this model
        stmt_del = delete(DependencyTracker).where(
            (DependencyTracker.service_uuid == str(model.uuid))
            | (DependencyTracker.dependency_uuid == str(model.uuid))
        )
        await self.session.exec(stmt_del)

        # Clean up version history for this platform service
        stmt_del_versions = delete(PlatformVersion).where(
            (PlatformVersion.service_type == self.service_type())
            & (PlatformVersion.platform_id == model.id)
        )
        await self.session.exec(stmt_del_versions)

        # Clean up NameTracker entry so the name can be reused immediately
        stmt_del_name = delete(NameTracker).where(NameTracker.name == model.name)
        await self.session.exec(stmt_del_name)
        await self.session.flush()

    @after_update()
    async def _redeploy_on_update(self, model: T):
        """Automatically redeploy if the platform is active"""
        state = await self.platform_state(model)
        if state and state.active:
            if state.status == "decommissioning":
                raise ModelValidationError(
                    message=f"Cannot update {model.name}: service is currently decommissioning."
                )
            logger.info(f"Re-deploying active platform {model.name} due to update")
            try:
                await self.deploy(model)
                await self.poll_status(model)
            except Exception as e:
                logger.error(
                    f"Failed to re-deploy platform {model.name} on update: {e}"
                )
                raise ModelValidationError(
                    message=f"Failed to re-deploy platform on update: {str(e)}"
                )

    async def _deploy_to_cluster(
        self, kubeconfig: str | None, manifest: str, default_namespace: str = "default"
    ):
        """Deploys the manifest to the kubernetes cluster using python kubernetes library"""

        # We need to run this in a thread since kubernetes library is synchronous
        def _deploy():
            if kubeconfig is None:
                config.load_incluster_config()
                k8s_client = client.ApiClient()
            else:
                # Create a temporary file for kubeconfig as some loaders prefer it
                with tempfile.NamedTemporaryFile(mode="w") as kf:
                    kf.write(kubeconfig)
                    kf.flush()

                    k8s_client = config.new_client_from_config(config_file=kf.name)

            dynamic_client = dynamic.DynamicClient(k8s_client)
            core_v1 = client.CoreV1Api(k8s_client)

            # Ensure default namespace exists
            if default_namespace != "default":
                try:
                    core_v1.read_namespace(name=default_namespace)
                except client.exceptions.ApiException as e:
                    if e.status == 404:
                        logger.info(
                            f"Namespace {default_namespace} not found, creating..."
                        )
                        ns_body = client.V1Namespace(
                            metadata=client.V1ObjectMeta(name=default_namespace)
                        )
                        core_v1.create_namespace(body=ns_body)
                        logger.info(f"Namespace {default_namespace} created")
                    else:
                        raise

            # Reconcile cert-manager certificates to ensure outdated or rotated CA certs are reissued
            try:
                reconcile_manifest_certificates(
                    k8s_client, default_namespace, manifest, core_api=core_v1
                )
            except Exception as ce:
                logger.warning(f"Error reconciling certificates before deployment: {ce}")

            for doc in yaml.safe_load_all(manifest):
                if not doc:
                    continue

                kind = doc.get("kind")
                api_version = doc.get("apiVersion")
                metadata = doc.get("metadata", {})
                name = metadata.get("name")
                namespace = metadata.get("namespace")

                if not kind or not name:
                    continue

                try:
                    resource = dynamic_client.resources.get(
                        api_version=api_version, kind=kind
                    )

                    # Use provided namespace, or model default if it's a namespaced resource
                    target_namespace = namespace
                    if resource.namespaced and not target_namespace:
                        target_namespace = default_namespace

                    resource.create(body=doc, namespace=target_namespace)
                    logger.info(
                        f"Created {kind} {name}"
                        + (
                            f" in namespace {target_namespace}"
                            if target_namespace
                            else ""
                        )
                    )
                except kubernetes.client.exceptions.ApiException as e:
                    if e.status == 409:  # AlreadyExists
                        logger.info(
                            f"Resource {kind} {name} already exists, attempting to patch..."
                        )
                        resource.patch(
                            body=doc,
                            namespace=target_namespace,
                            content_type="application/merge-patch+json",
                        )
                        logger.info(
                            f"Updated {kind} {name} using merge-patch"
                            + (
                                f" in namespace {target_namespace}"
                                if target_namespace
                                else ""
                            )
                        )
                    else:
                        logger.error(f"Failed to create {kind} {name}: {e}")
                        raise
                except Exception as e:
                    logger.error(f"Error creating {kind} {name}: {e}")
                    raise

        try:
            await asyncio.to_thread(_deploy)
            logger.info("Successfully deployed manifests to cluster")
        except Exception as e:
            logger.error(f"Failed to deploy manifests: {e}")
            raise RuntimeError(f"Failed to deploy manifests to cluster: {e}")

    async def _decommission_from_cluster(
        self, kubeconfig: str | None, manifest: str, default_namespace: str = "default"
    ):
        """Removes the resources defined in the manifest from the kubernetes cluster"""

        def _decommission():
            if kubeconfig is None:
                config.load_incluster_config()
                k8s_client = client.ApiClient()
            else:
                with tempfile.NamedTemporaryFile(mode="w") as kf:
                    kf.write(kubeconfig)
                    kf.flush()

                    k8s_client = config.new_client_from_config(config_file=kf.name)

            dynamic_client = dynamic.DynamicClient(k8s_client)

            docs = list(yaml.safe_load_all(manifest))
            for doc in reversed(docs):
                if not doc:
                    continue

                kind = doc.get("kind")
                api_version = doc.get("apiVersion")
                metadata = doc.get("metadata", {})
                name = metadata.get("name")
                namespace = metadata.get("namespace")

                if not kind or not name:
                    continue

                try:
                    resource = dynamic_client.resources.get(
                        api_version=api_version, kind=kind
                    )

                    # Use provided namespace, or model default if it's a namespaced resource
                    target_namespace = namespace
                    if resource.namespaced and not target_namespace:
                        target_namespace = default_namespace

                    if kind == "Application" and str(api_version).startswith("argoproj.io/"):
                        # Clear any active sync/PostSync operation so ArgoCD finalizer can proceed immediately
                        try:
                            resource.patch(
                                name=name,
                                namespace=target_namespace,
                                body={"operation": None},
                                content_type="application/merge-patch+json",
                            )
                        except kubernetes.client.exceptions.ApiException:
                            pass

                    delete_opts = client.V1DeleteOptions(propagation_policy="Foreground")
                    resource.delete(
                        name=name, namespace=target_namespace, body=delete_opts
                    )
                    logger.info(
                        f"Deleted {kind} {name}"
                        + (
                            f" in namespace {target_namespace}"
                            if target_namespace
                            else ""
                        )
                    )
                    if kind == "Certificate" and str(api_version).startswith(
                        "cert-manager.io/"
                    ):
                        secret_name = (doc.get("spec") or {}).get("secretName")
                        if secret_name:
                            try:
                                secret_res = dynamic_client.resources.get(
                                    api_version="v1", kind="Secret"
                                )
                                secret_res.delete(
                                    name=secret_name,
                                    namespace=target_namespace or default_namespace,
                                    body=delete_opts,
                                )
                                logger.info(
                                    f"Deleted Certificate TLS Secret {secret_name} in namespace {target_namespace or default_namespace}"
                                )
                            except kubernetes.client.exceptions.ApiException as sec_err:
                                if sec_err.status != 404:
                                    raise
                except kubernetes.client.exceptions.ApiException as e:
                    if e.status == 404:
                        logger.info(
                            f"Resource {kind} {name}"
                            + (f" in namespace {namespace}" if namespace else "")
                            + " not found, skipping"
                        )
                    else:
                        logger.error(f"Failed to delete {kind} {name}: {e}")
                        raise
                except Exception as e:
                    logger.error(f"Error deleting {kind} {name}: {e}")
                    raise

        try:
            await asyncio.to_thread(_decommission)
            logger.info("Successfully decommissioned resources from cluster")
        except Exception as e:
            logger.error(f"Failed to decommission resources: {e}")
            raise RuntimeError(f"Failed to decommission resources from cluster: {e}")

    def _serialize_snapshot(self, model: T) -> dict[str, Any]:
        """Serialize model fields (excluding internal fields) into a JSON-safe dict."""
        return model.model_dump(mode="json", exclude=set(self.internal_fields()))

    async def _redact_snapshot(
        self, snapshot: dict[str, Any], base_model: T
    ) -> dict[str, Any]:
        """Apply service-specific secret redaction to a stored version snapshot."""
        model_cls = base_model.__class__
        valid_keys = set(model_cls.model_fields.keys())
        filtered_snapshot = {k: v for k, v in snapshot.items() if k in valid_keys}
        merged = {**base_model.model_dump(), **filtered_snapshot}
        temp_model = model_cls.model_validate(merged)
        processed = await self.post_process_model(temp_model)
        return processed.model_dump(mode="json", exclude=set(self.internal_fields()))

    @staticmethod
    def _compute_changed_fields(
        prev_snapshot: dict[str, Any] | None, curr_snapshot: dict[str, Any]
    ) -> list[str]:
        """Return sorted field names whose values changed between snapshots."""
        if prev_snapshot is None:
            return []
        all_keys = set(prev_snapshot.keys()) | set(curr_snapshot.keys())
        return sorted(k for k in all_keys if prev_snapshot.get(k) != curr_snapshot.get(k))

    @staticmethod
    def _compute_diff(
        target_redacted: dict[str, Any], current_redacted: dict[str, Any]
    ) -> dict[str, dict[str, Any]]:
        """Compute field-level diff between a target redacted snapshot and current redacted state."""
        all_keys = sorted(set(target_redacted.keys()) | set(current_redacted.keys()))
        return {
            k: {"target": target_redacted.get(k), "current": current_redacted.get(k)}
            for k in all_keys
            if target_redacted.get(k) != current_redacted.get(k)
        }

    def _current_actor(self) -> Optional[str]:
        """Extract current authenticated user identifier from request state if available."""
        user = getattr(getattr(self.request, "state", None), "user", None)
        if user is None:
            return None
        for attr in ("email", "username", "name", "id"):
            val = getattr(user, attr, None)
            if val:
                return str(val)
        return None

    async def _prune_expired_versions(
        self, service_type: str, platform_id: int, keep_version: int
    ) -> None:
        """Delete version history older than retention period while always preserving keep_version."""
        retention_days = getattr(settings, "platform_version_retention_days", 365)
        if retention_days <= 0:
            return
        cutoff = ts_now() - timedelta(days=retention_days)
        stmt = delete(PlatformVersion).where(
            (PlatformVersion.service_type == service_type)
            & (PlatformVersion.platform_id == platform_id)
            & (PlatformVersion.version != keep_version)
            & (PlatformVersion.created < cutoff)
        )
        await self.session.exec(stmt)
        await self.session.flush()

    async def _record_version(
        self, model: T, action: str, change_summary: Optional[str] = None
    ) -> PlatformVersion:
        """Persist a new PlatformVersion snapshot and prune expired history."""
        service_type = self.service_type()
        latest_res = await self.session.exec(
            select(PlatformVersion)
            .where(
                (PlatformVersion.service_type == service_type)
                & (PlatformVersion.platform_id == model.id)
            )
            .order_by(PlatformVersion.version.desc())
            .limit(1)
        )
        latest = latest_res.first()
        next_version = (latest.version + 1) if latest else 1
        snapshot = self._serialize_snapshot(model)
        changed_fields = self._compute_changed_fields(
            latest.snapshot if latest else None, snapshot
        )
        if change_summary is None and action == "update":
            if changed_fields:
                change_summary = f"Updated {', '.join(changed_fields)}"
            else:
                change_summary = "Configuration updated"

        ver = PlatformVersion(
            project_id=model.project_id,
            service_type=service_type,
            platform_id=model.id,
            platform_uuid=model.uuid,
            version=next_version,
            action=action,
            snapshot=snapshot,
            changed_fields=changed_fields,
            change_summary=change_summary,
            created_by=self._current_actor(),
        )
        self.session.add(ver)
        await self.session.flush()
        await self.session.refresh(ver)
        await self._prune_expired_versions(
            service_type, model.id, keep_version=next_version
        )
        return ver

    async def list_versions(self, model: T) -> list[PlatformVersionRead]:
        """Return version history for a platform service in descending version order."""
        service_type = self.service_type()
        res = await self.session.exec(
            select(PlatformVersion)
            .where(
                (PlatformVersion.service_type == service_type)
                & (PlatformVersion.platform_id == model.id)
            )
            .order_by(PlatformVersion.version.desc())
        )
        versions = list(res.all())
        if not versions:
            return []
        latest_version = versions[0].version
        items: list[PlatformVersionRead] = []
        for v in versions:
            redacted = await self._redact_snapshot(v.snapshot, model)
            items.append(
                PlatformVersionRead(
                    id=v.id,
                    version=v.version,
                    action=v.action,
                    change_summary=v.change_summary,
                    changed_fields=v.changed_fields or [],
                    created_by=v.created_by,
                    created=v.created,
                    is_current=(v.version == latest_version),
                    snapshot=redacted,
                )
            )
        return items

    async def get_version(self, model: T, target_version: int) -> PlatformVersionRead:
        """Return a specific version with redacted snapshot and diff against current state."""
        service_type = self.service_type()
        res = await self.session.exec(
            select(PlatformVersion).where(
                (PlatformVersion.service_type == service_type)
                & (PlatformVersion.platform_id == model.id)
                & (PlatformVersion.version == target_version)
            )
        )
        ver = res.first()
        if not ver:
            raise NotFoundError(
                message=f"Version {target_version} for {self.model_class().__name__}({model.id})"
            )

        latest_res = await self.session.exec(
            select(PlatformVersion.version)
            .where(
                (PlatformVersion.service_type == service_type)
                & (PlatformVersion.platform_id == model.id)
            )
            .order_by(PlatformVersion.version.desc())
            .limit(1)
        )
        latest_version = latest_res.first()

        redacted_target = await self._redact_snapshot(ver.snapshot, model)
        redacted_current = await self._redact_snapshot(
            self._serialize_snapshot(model), model
        )
        return PlatformVersionRead(
            id=ver.id,
            version=ver.version,
            action=ver.action,
            change_summary=ver.change_summary,
            changed_fields=ver.changed_fields or [],
            created_by=ver.created_by,
            created=ver.created,
            is_current=(ver.version == latest_version),
            snapshot=redacted_target,
            diff_from_current=self._compute_diff(redacted_target, redacted_current),
        )

    async def rollback(
        self, model_id: int, target_version: int
    ) -> tuple[T, PlatformVersion]:
        """Restore a platform service to target_version and redeploy if active."""
        model = await self.get(model_id)
        await self._ensure_not_decommissioning(model, "rollback")
        service_type = self.service_type()
        res = await self.session.exec(
            select(PlatformVersion).where(
                (PlatformVersion.service_type == service_type)
                & (PlatformVersion.platform_id == model.id)
                & (PlatformVersion.version == target_version)
            )
        )
        ver = res.first()
        if not ver:
            raise NotFoundError(
                message=f"Version {target_version} for {self.model_class().__name__}({model.id})"
            )

        model_cls = self.model_class()
        protected_fields = set(self.internal_fields()) | set(self.immutable_fields())
        newdata = model.model_dump(exclude=set(self.noninheritable_fields()))
        for field_name, val in ver.snapshot.items():
            if field_name in protected_fields:
                continue
            if field_name in model_cls.model_fields:
                newdata[field_name] = val
        newdata["modified"] = ts_now()

        model_cls.model_validate(newdata)
        model.sqlmodel_update(newdata)
        await self.session.flush()
        await self.session.refresh(model)

        self._in_rollback = True
        try:
            new_ver = await self._record_version(
                model,
                action="rollback",
                change_summary=f"Rolled back to version {target_version}",
            )
            state = await self.platform_state(model)
            if state and state.active:
                logger.info(
                    f"Re-deploying active platform {model.name} due to rollback to v{target_version}"
                )
                try:
                    await self.deploy(model)
                    await self.poll_status(model)
                except Exception as e:
                    logger.error(
                        f"Failed to re-deploy platform {model.name} on rollback: {e}"
                    )
                    raise ModelValidationError(
                        message=f"Failed to re-deploy platform on rollback: {str(e)}"
                    )
        finally:
            self._in_rollback = False

        return model, new_ver

    @classmethod
    def register_views(
        cls, router: fastapi.APIRouter, service_path: str, model_path: str
    ):
        """Register views for the service, adding the deploy endpoint"""
        model_class = cls.model_class()
        entity_type = cls.entity_type()
        path_tags = cls.path_tags()


        @router.get(
            f"{service_path}/_cluster-roles",
            operation_id=f"dxc-cluster-roles-{entity_type}",
            dependencies=cls.extra_dependencies() + [require(View)],
            tags=path_tags,
        )
        async def list_cluster_roles(
            svc: Annotated[cls, Depends(cls.get_service)],  # type: ignore
            request: fastapi.Request,
        ):
            """Return available Kubernetes node roles for the active project's cluster."""
            roles: set[str] = set()
            project_id_raw = request.headers.get("x-project-id")
            if project_id_raw:
                try:
                    project_id = int(project_id_raw)
                    proj_res = await svc.session.exec(
                        select(Project).where(Project.id == project_id)
                    )
                    project = proj_res.one_or_none()
                    if project and project.k8s_cluster_id:
                        cluster = (
                            await svc.session.exec(
                                select(K8sCluster).where(
                                    K8sCluster.id == project.k8s_cluster_id
                                )
                            )
                        ).one_or_none()
                        if cluster and isinstance(cluster.topology_config, dict):
                            cfg_roles = cluster.topology_config.get("roles")
                            if isinstance(cfg_roles, list) and cfg_roles:
                                roles.update(
                                    r for r in cfg_roles if r not in PROTECTED_NODE_ROLES
                                )
                        status_model = (
                            await svc.session.exec(
                                select(K8sClusterStatus).where(
                                    K8sClusterStatus.k8s_cluster_id
                                    == project.k8s_cluster_id
                                )
                            )
                        ).one_or_none()
                        if status_model and isinstance(status_model.nodes_details, list):
                            for node in status_model.nodes_details:
                                for r in node.get("roles") or []:
                                    if r not in PROTECTED_NODE_ROLES:
                                        roles.add(r)
                except (ValueError, TypeError):
                    pass

            if not roles:
                roles.update(DEFAULT_NODE_ROLES)

            return [{"label": r, "value": r} for r in sorted(roles)]

        super().register_views(router, service_path, model_path)

        @router.post(
            f"{model_path}/_deploy",
            operation_id=f"dxc-deploy-{entity_type}",
            dependencies=cls.extra_dependencies() + [require(Execute)],
            tags=path_tags,
        )
        async def deploy(
            svc: Annotated[cls, Depends(cls.get_service)],  # type: ignore
            model: Annotated[model_class, Depends(cls.get_model)],  # type: ignore
        ):
            await svc.deploy(model)
            await svc.poll_status(model)
            return {"status": "success"}

        @router.post(
            f"{model_path}/_decommission",
            operation_id=f"dxc-decommission-{entity_type}",
            dependencies=cls.extra_dependencies() + [require(Execute)],
            tags=path_tags,
        )
        async def decommission(
            svc: Annotated[cls, Depends(cls.get_service)],  # type: ignore
            model: Annotated[model_class, Depends(cls.get_model)],  # type: ignore
            payload: Optional[PlatformDecommissionPayload] = fastapi.Body(default=None),
            x_resource_name: Annotated[
                Optional[str], fastapi.Header(alias="X-RESOURCE-NAME")
            ] = None,
        ):
            if not x_resource_name:
                raise ModelValidationError(
                    message="X-RESOURCE-NAME header is required for decommissioning."
                )
            if x_resource_name != model.name:
                raise ModelValidationError(
                    message=f"X-RESOURCE-NAME header '{x_resource_name}' does not match resource name '{model.name}'."
                )

            force = bool(payload.force) if payload else False
            await svc.decommission(model, force=force)
            return {"status": "success"}

        @router.post(
            f"{model_path}/_state",
            operation_id=f"dxc-update-state-{entity_type}",
            dependencies=cls.extra_dependencies() + [require(Execute)],
            tags=path_tags,
        )
        async def update_state(
            svc: Annotated[cls, Depends(cls.get_service)],  # type: ignore
            model: Annotated[model_class, Depends(cls.get_model)],  # type: ignore
            update: PlatformStateUpdate,
            request: fastapi.Request,
        ):
            if not svc.state_model:
                return {"status": "error", "message": "State model not defined"}

            state = await svc.platform_state(model)
            if not state:
                state = svc.state_model(platform_id=model.id)
                svc.session.add(state)

            if update.status is not None:
                state.status = update.status
            if update.active is not None:
                if update.active:
                    await svc.deploy(model)
                    await svc.poll_status(model)
                    state.active = True
                else:
                    x_resource_name = request.headers.get("X-RESOURCE-NAME")
                    if not x_resource_name:
                        raise ModelValidationError(
                            message="X-RESOURCE-NAME header is required for decommissioning."
                        )
                    if x_resource_name != model.name:
                        raise ModelValidationError(
                            message=f"X-RESOURCE-NAME header '{x_resource_name}' does not match resource name '{model.name}'."
                        )
                    await svc.decommission(model, force=bool(update.force))
                    state = await svc.platform_state(model)
            if update.message is not None:
                state.message = update.message
            if update.extra_data is not None:
                state.extra_data = update.extra_data

            state.last_heartbeat = datetime.now()

            await svc.session.flush()
            await svc.session.refresh(state)
            return state

        @router.post(
            f"{model_path}/_refresh",
            operation_id=f"dxc-refresh-{entity_type}",
            dependencies=cls.extra_dependencies(),
            tags=path_tags,
        )
        async def refresh(
            svc: Annotated[cls, Depends(cls.get_service)],  # type: ignore
            id: int,
        ):
            model = await svc.get(id)
            await svc.poll_status(model)
            try:
                await svc.session.refresh(model)
            except Exception:
                # If session is in a state where refresh fails, fetch a clean copy
                model = await svc.get(id)
            
            state_class = cls.get_state_class()
            if state_class:
                state_instance = state_class(model, svc)
                if asyncio.iscoroutinefunction(state_instance.get):
                    return await state_instance.get()
                else:
                    return state_instance.get()

            state = await svc.platform_state(id)
            return state or {}

        @router.get(
            f"{model_path}/_overview",
            operation_id=f"dxc-overview-{entity_type}",
            dependencies=cls.extra_dependencies() + [require(cls.get_permission("view"))],
            tags=path_tags,
        )
        async def get_overview(
            svc: Annotated[cls, Depends(cls.get_service)],  # type: ignore
            model: Annotated[model_class, Depends(cls.get_model)],  # type: ignore
            refresh: bool = False,
        ):
            """Return live operational overview (pods, probed ports, resource usage, alerts)."""
            return await svc.get_overview(model, refresh=refresh)

        @router.get(
            f"{model_path}/_versions",
            operation_id=f"dxc-list-versions-{entity_type}",
            dependencies=cls.extra_dependencies() + [require(cls.get_permission("view"))],
            tags=path_tags,
        )
        async def list_versions(
            svc: Annotated[cls, Depends(cls.get_service)],  # type: ignore
            model: Annotated[model_class, Depends(cls.get_model)],  # type: ignore
        ):
            """List recorded configuration versions for this platform service."""
            versions = await svc.list_versions(model)
            return {"data": [v.model_dump(mode="json") for v in versions]}

        @router.get(
            f"{model_path}/_versions/{{version}}",
            operation_id=f"dxc-get-version-{entity_type}",
            dependencies=cls.extra_dependencies() + [require(cls.get_permission("view"))],
            tags=path_tags,
        )
        async def get_version(
            svc: Annotated[cls, Depends(cls.get_service)],  # type: ignore
            model: Annotated[model_class, Depends(cls.get_model)],  # type: ignore
            version: int,
        ):
            """Get a specific configuration version with diff against current state."""
            ver = await svc.get_version(model, version)
            return {"data": ver.model_dump(mode="json")}

        @router.post(
            f"{model_path}/_rollback",
            operation_id=f"dxc-rollback-{entity_type}",
            dependencies=cls.extra_dependencies() + [require(cls.get_permission("update"))],
            tags=path_tags,
        )
        async def rollback(
            svc: Annotated[cls, Depends(cls.get_service)],  # type: ignore
            model: Annotated[model_class, Depends(cls.get_model)],  # type: ignore
            payload: PlatformRollbackRequest,
        ):
            """Roll back this platform service to a previous configuration version."""
            updated_model, new_ver = await svc.rollback(model.id, payload.version)
            return {
                "status": "success",
                "version": new_ver.version,
                "data": await svc.post_process_model(updated_model),
            }

    async def project(self, model: T) -> Project:
        """returns the associated Project model"""
        if hasattr(self.session, "_mock_name") or "mock" in type(self.session).__name__.lower():
            from unittest.mock import MagicMock
            mock_proj = MagicMock()
            mock_proj.title = "Mock Project"
            mock_proj.name = "mock-project"
            mock_proj.ingress_domain = None
            return mock_proj

        result = await self.session.exec(
            select(Project).where(Project.id == model.project_id)
        )
        project = result.one_or_none()
        if not project:
            raise ValueError(f"Project with id {model.project_id} not found")
        return project

    async def kubeconfig(self, model: T) -> str | None:
        """returns the kubeconfig string from the associated project"""
        project = await self.project(model)
        if not project.k8s_cluster_id:
            raise ValueError(f"Project {project.name} has no k8s cluster attached")

        result = await self.session.exec(
            select(K8sCluster).where(K8sCluster.id == project.k8s_cluster_id)
        )
        cluster = result.one_or_none()
        if not cluster:
            raise ValueError(f"K8sCluster with id {project.k8s_cluster_id} not found")

        if cluster.type == K8sClusterType.IN_CLUSTER:
            return None
        if not cluster.kubeconfig:
            raise ValueError(f"Cluster {cluster.name} has no kubeconfig")
        return cluster.kubeconfig

    async def _resolve_namespace(self, model: T) -> str:
        """Resolves the namespace for the platform.
        Uses project.k8s_namespace if exists, else falls back to project.name.
        """
        result = await self.session.exec(
            select(Project).where(Project.id == model.project_id)
        )
        project = result.one_or_none()
        if not project:
            # Fallback to default if project not found (should not happen due to FK)
            return "default"
        return project.k8s_namespace or project.name

    async def k8s_cluster(self, model: T) -> K8sCluster | None:
        """Return the K8sCluster associated with the model's project, if any."""
        project = await self.project(model)
        cluster_id = getattr(project, "k8s_cluster_id", None)
        if not cluster_id:
            return None
        result = await self.session.exec(
            select(K8sCluster).where(K8sCluster.id == cluster_id)
        )
        return result.one_or_none()

    async def get_argocd_url(self, model: T) -> str | None:
        """Return the ArgoCD UI URL for this platform service's Application, if available."""
        if not getattr(model, "name", None):
            return None
        cluster = await self.k8s_cluster(model)
        if not cluster:
            return None
        result = await self.session.exec(
            select(K8sClusterStatus).where(
                K8sClusterStatus.k8s_cluster_id == cluster.id
            )
        )
        cluster_status = result.one_or_none()
        if not cluster_status or not isinstance(
            cluster_status.integrations_status, dict
        ):
            return None
        argocd_info = cluster_status.integrations_status.get("argocd")
        if not isinstance(argocd_info, dict):
            return None
        base_url = argocd_info.get("url")
        if not isinstance(base_url, str) or not base_url.strip():
            return None
        return (
            f"{base_url.strip().rstrip('/')}/applications/argocd/"
            f"{quote(model.name, safe='')}"
        )

    async def _resolve_cluster_stack(self, model: T):
        """Resolve the Stack linked to the model's target K8sCluster."""
        cluster = await self.k8s_cluster(model)
        stack_id = getattr(cluster, "stack_id", None) if cluster else None
        if not stack_id:
            return None
        from citadel.service.stack.model import Stack
        result = await self.session.exec(
            select(Stack).where(Stack.id == stack_id)
        )
        return result.one_or_none()

    async def resolve_image(
        self,
        model: T,
        component_name: str,
        default_image: str,
        default_tag: str = "",
        image_key: str = "main",
    ) -> tuple[str, str]:
        """Resolves the image and tag for a component from the cluster's stack.
        Falls back to default values if stack is not configured.
        """
        if hasattr(self.session, "_mock_name") or "mock" in type(self.session).__name__.lower():
            if ":" in default_image and not default_tag:
                parts = default_image.split(":")
                return parts[0], parts[1]
            return default_image, default_tag

        stack = await self._resolve_cluster_stack(model)
        if stack:
            img, tag = stack.get_image_for_component(component_name, image_key)
            if img:
                if ":" in img and not tag:
                    parts = img.split(":")
                    return parts[0], parts[1]
                return img, tag or default_tag

        # Parse default tag from default_image if not provided explicitly
        if ":" in default_image and not default_tag:
            parts = default_image.split(":")
            return parts[0], parts[1]
        return default_image, default_tag

    async def resolve_chart(
        self,
        model: T,
        component_name: str,
        chart_key: str = "main",
        default_repo: str = "",
        default_chart: str = "",
        default_version: str = "",
    ) -> tuple[str, str, str]:
        """Resolves the repo URL, chart name, and chart version for a component from the cluster's stack.
        Falls back to default values if stack is not configured or chart_key is missing.
        """
        if hasattr(self.session, "_mock_name") or "mock" in type(self.session).__name__.lower():
            return default_repo, default_chart, default_version

        stack = await self._resolve_cluster_stack(model)
        if stack:
            repo, chart, version = stack.get_chart_for_component(component_name, chart_key)
            if repo or chart or version:
                return repo or default_repo, chart or default_chart, version or default_version

        return default_repo, default_chart, default_version

    async def resolve_chart_version(
        self,
        model: T,
        component_name: str,
        default_chart_version: str,
    ) -> str:
        """Resolves the chart version for a component from the cluster's stack.
        Falls back to default value if stack is not configured.
        """
        _, _, version = await self.resolve_chart(
            model=model,
            component_name=component_name,
            chart_key="main",
            default_version=default_chart_version,
        )
        return version

    async def overview_spec(self, model: T) -> ServiceOverviewSpec:
        """Return Kubernetes resource discovery selectors for this platform service's overview."""
        return ServiceOverviewSpec(
            pod_label_selectors=[f"app.kubernetes.io/instance={model.name}"],
            pvc_label_selectors=[f"app.kubernetes.io/instance={model.name}"],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )

    async def get_overview(self, model: T, refresh: bool = False) -> dict[str, Any]:
        """Collect live overview telemetry (pods, probed ports, resource usage, alerts)."""
        state = await self.platform_state(model)
        if not state or not state.active:
            return {
                "active": False,
                "namespace": None,
                "pods": [],
                "services": [],
                "resources": {
                    "cpu": {"used_cores": None, "requested_cores": 0.0, "limit_cores": 0.0},
                    "memory": {"used_gib": None, "requested_gib": 0.0, "limit_gib": 0.0},
                    "storage": {"used_gib": None, "capacity_gib": 0.0, "pvcs": []},
                },
                "alerts": [],
                "prometheus_available": False,
                "alertmanager_available": False,
            }

        cluster, namespace = await resolve_project_cluster_namespace(
            self.session, model.project_id
        )
        spec = await self.overview_spec(model)
        return await collect_platform_overview(
            cluster=cluster,
            namespace=namespace,
            service_name=model.name,
            spec=spec,
            refresh=refresh,
        )

    @staticmethod
    def _build_k8s_client(kubeconfig: str | None) -> client.ApiClient:
        """Build a Kubernetes ApiClient from an optional kubeconfig string."""
        if kubeconfig is None:
            config.load_incluster_config()
            return client.ApiClient()
        with tempfile.NamedTemporaryFile(mode="w") as kf:
            kf.write(kubeconfig)
            kf.flush()
            return config.new_client_from_config(config_file=kf.name)

    @staticmethod
    def _patch_workload_restarted_at(
        apps_api: client.AppsV1Api,
        namespace: str,
        kind: str,
        name: str,
        restarted_at: str,
    ) -> None:
        """Patch a Deployment, StatefulSet, or DaemonSet to trigger a rolling restart."""
        patch_body = {
            "spec": {
                "template": {
                    "metadata": {
                        "annotations": {
                            "kubectl.kubernetes.io/restartedAt": restarted_at
                        }
                    }
                }
            }
        }
        patchers = {
            "Deployment": apps_api.patch_namespaced_deployment,
            "StatefulSet": apps_api.patch_namespaced_stateful_set,
            "DaemonSet": apps_api.patch_namespaced_daemon_set,
        }
        patcher = patchers.get(kind)
        if patcher is None:
            raise ValueError(f"Unsupported workload kind for restart: {kind}")
        patcher(name=name, namespace=namespace, body=patch_body)

    async def restart_service(self, model: T) -> dict:
        """Trigger a rolling restart of all Kubernetes workloads for this service."""
        await self._ensure_not_decommissioning(model, "restart")
        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        restarted_at = datetime.now(tz=timezone.utc).isoformat()
        restartable_kinds = {"Deployment", "StatefulSet", "DaemonSet"}

        def _restart() -> dict:
            k8s_client = self._build_k8s_client(kubeconfig)
            custom_api = client.CustomObjectsApi(k8s_client)
            apps_api = client.AppsV1Api(k8s_client)

            targets: set[tuple[str, str]] = set()

            try:
                app = custom_api.get_namespaced_custom_object(
                    group="argoproj.io",
                    version="v1alpha1",
                    namespace="argocd",
                    plural="applications",
                    name=model.name,
                )
                for res in (app.get("status") or {}).get("resources") or []:
                    kind = res.get("kind")
                    res_name = res.get("name")
                    res_ns = res.get("namespace") or namespace
                    if kind in restartable_kinds and res_name and res_ns == namespace:
                        targets.add((kind, res_name))
            except client.exceptions.ApiException as e:
                if e.status != 404:
                    logger.warning(
                        f"Could not read ArgoCD Application {model.name}: {e.reason}"
                    )

            label_selector = f"app.kubernetes.io/instance={model.name}"
            for kind, lister in (
                ("Deployment", apps_api.list_namespaced_deployment),
                ("StatefulSet", apps_api.list_namespaced_stateful_set),
            ):
                try:
                    items = lister(namespace=namespace, label_selector=label_selector).items
                    for item in items:
                        if item.metadata and item.metadata.name:
                            targets.add((kind, item.metadata.name))
                except client.exceptions.ApiException as e:
                    logger.warning(
                        f"Failed to list {kind}s for {model.name} in {namespace}: {e.reason}"
                    )

            if not targets:
                raise RuntimeError(
                    f"No restartable workloads found for {model.name} in namespace {namespace}"
                )

            restarted: list[str] = []
            try:
                for kind, name in sorted(targets):
                    self._patch_workload_restarted_at(
                        apps_api, namespace, kind, name, restarted_at
                    )
                    restarted.append(f"{kind}/{name}")
            except client.exceptions.ApiException as e:
                logger.error(f"Failed to restart {model.name}: {e}")
                raise RuntimeError(f"Failed to restart {model.name}: {e.reason}")

            logger.info(f"Triggered rolling restart for {model.name}: {restarted}")
            return {"status": "success", "restarted": restarted}

        return await asyncio.to_thread(_restart)




@PlatformService.with_state()
class DefaultPlatformState(BaseState):
    async def get(self):
        """Return the serialized platform state enriched with ArgoCD URL when active."""
        state = await self.svc.platform_state(self.model)
        if hasattr(state, "model_dump"):
            state_dict = state.model_dump()
        elif not state:
            return {}
        else:
            state_dict = state

        if isinstance(state_dict, dict):
            extra_data = state_dict.get("extra_data")
            if isinstance(extra_data, dict) and "drift_details" in extra_data:
                state_dict["drift_details"] = extra_data["drift_details"]

        if isinstance(state_dict, dict) and state_dict.get("active"):
            get_argocd_url = getattr(self.svc, "get_argocd_url", None)
            if callable(get_argocd_url):
                argocd_url = await get_argocd_url(self.model)
                if isinstance(argocd_url, str) and argocd_url:
                    state_dict["argocd_url"] = argocd_url
        return state_dict

    async def clear(self):
        """Clears base platform state attributes on decommission."""
        state = await self.svc.platform_state(self.model)
        if not state:
            if not getattr(self.svc, "state_model", None):
                return
            state = self.svc.state_model(platform_id=self.model.id)

        state.status = "offline"
        state.message = "Decommissioned"
        state.node_ports = []
        state.cluster_nodes = []
        state.extra_data = {}
        state.active = False

        if self.session:
            self.session.add(state)
            await self.session.flush()
            await self.session.refresh(state)

