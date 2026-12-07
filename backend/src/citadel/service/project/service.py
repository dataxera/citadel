# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import logging
from typing import Any

from pydantic import BaseModel, create_model
import sqlalchemy as sa
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import Field, SQLModel, select
from citadel.fw.exc import FieldValidationError, ModelValidationError
from citadel.fw.model import ts_now
from citadel.service import Service, after_create, before_create, before_delete, before_update
from citadel.service.container_registry.model import ContainerRegistry
from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterStatus
from citadel.service.stack.model import Stack
from citadel.service.trusted_certs.model import TrustedCert
from citadel.tasks.poll_coordinator import schedule_k8s_cluster_poll

from .k8s import (
    PROJECT_INTEGRATIONS,
    check_project_k8s_status,
    decommission_manifest_from_cluster,
    render_project_integration_manifest,
)
from .model import Project
from . import permission

logger = logging.getLogger(__name__)


MAX_PROJECT_NAMESPACE_LEN = 22
MAX_CERT_COMMON_NAME_LEN = 64
SVC_CLUSTER_LOCAL_SUFFIX = ".svc.cluster.local"


class ProjectService(Service[Project]):
    permissions = permission

    @classmethod
    def model_class(cls) -> type[Project]:
        return Project

    @classmethod
    def createmodel_class(cls) -> type[BaseModel]:
        """Return create schema requiring ingress_domain."""
        base_create = super().createmodel_class()
        return create_model(
            base_create.__name__,
            __base__=base_create,
            ingress_domain=(str, Field(min_length=1)),
        )

    @classmethod
    def internal_fields(cls) -> list[str]:
        """Mark sync_state as internal so users cannot set it via CRUD payloads."""
        return super().internal_fields() + ["sync_state"]

    @classmethod
    def hidden_fields(cls) -> list[str]:
        """Hide sync_state from dynamic form schemas."""
        return super().hidden_fields() + ["sync_state"]

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for Project configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Project identity and description.",
                "order": 0,
                "fields": ["name", "title", "description"],
            },
            {
                "id": "infrastructure",
                "label": "Infrastructure & Networking",
                "description": "Target Kubernetes cluster, namespace, ingress domain, and stack version.",
                "order": 1,
                "fields": [
                    "k8s_cluster_id",
                    "k8s_namespace",
                    "ingress_domain",
                    "stack_id",
                ],
            },
            {
                "id": "integrations",
                "label": "Integrations & Security",
                "description": "Directory, email, container registries, and trusted certificates.",
                "order": 2,
                "fields": [
                    "ldap_config_id",
                    "smtp_config_id",
                    "container_registry_ids",
                    "trusted_cert_ids",
                ],
            },
        ]

    async def on_state_requested(self, model: Project):
        """Trigger a deduplicated background cluster poll when project state is viewed."""
        if model.k8s_cluster_id:
            await schedule_k8s_cluster_poll(model.k8s_cluster_id)

    @before_create
    async def _set_default_namespace(self, model: Project):
        """Set default k8s_namespace to project name if not provided and enforce length limit."""
        if not model.k8s_namespace:
            model.k8s_namespace = model.name
        if len(model.k8s_namespace) > MAX_PROJECT_NAMESPACE_LEN:
            field_loc = (
                ["k8s_namespace"]
                if "k8s_namespace" in getattr(model, "model_fields_set", set())
                else ["name"]
            )
            raise FieldValidationError(
                field_location=field_loc,
                message=(
                    f"Namespace '{model.k8s_namespace}' cannot exceed "
                    f"{MAX_PROJECT_NAMESPACE_LEN} characters"
                ),
            )

    @before_create
    async def _validate_ingress_domain_on_create(self, model: Project):
        """Ensure ingress_domain is non-empty when creating a project."""
        if not (model.ingress_domain or "").strip():
            raise FieldValidationError(
                field_location=["ingress_domain"],
                message="Ingress domain is required",
            )
        model.ingress_domain = model.ingress_domain.strip()

    @before_create
    async def _ensure_stack_id_on_create(self, model: Project):
        """Ensure stack_id is always populated (defaulting to latest stack) and valid."""
        if model.stack_id is None:
            res = await self.session.exec(select(Stack).order_by(Stack.id.desc()))
            default_stack = res.first()
            if not default_stack:
                raise FieldValidationError(
                    field_location=["stack_id"],
                    message="Stack is required (no stacks available)",
                )
            model.stack_id = default_stack.id
        else:
            existing = await self.session.get(Stack, model.stack_id)
            if not existing:
                raise FieldValidationError(
                    field_location=["stack_id"],
                    message=f"Stack ID {model.stack_id} not found",
                )

    @after_create()
    async def _sync_integrations_on_create(self, model: Project):
        """Trigger project integrations sync automatically when a project is created."""
        if model.k8s_cluster_id:
            # Import inside hook to avoid circular import with citadel.tasks.project_tasks
            from citadel.tasks.project_tasks import sync_project_integrations_task

            sync_project_integrations_task.delay(model.id)

    @before_update
    async def _handle_namespace_update(self, model: Project, data: Project):
        """Handle k8s_namespace update, ensuring it defaults to name if cleared and respects max length."""
        if hasattr(data, "k8s_namespace") and not data.k8s_namespace:
            data.k8s_namespace = model.name
        if getattr(data, "k8s_namespace", None) and len(data.k8s_namespace) > MAX_PROJECT_NAMESPACE_LEN:
            raise FieldValidationError(
                field_location=["k8s_namespace"],
                message=(
                    f"Namespace '{data.k8s_namespace}' cannot exceed "
                    f"{MAX_PROJECT_NAMESPACE_LEN} characters"
                ),
            )

    @before_update
    async def _validate_ingress_domain_on_update(self, model: Project, data: Project):
        """Ensure ingress_domain cannot be cleared when updated."""
        if "ingress_domain" in getattr(data, "model_fields_set", set()):
            if not (data.ingress_domain or "").strip():
                raise FieldValidationError(
                    field_location=["ingress_domain"],
                    message="Ingress domain is required",
                )
            data.ingress_domain = data.ingress_domain.strip()

    @before_update
    async def _validate_stack_id_on_update(self, model: Project, data: Project):
        """Ensure stack_id cannot be cleared and references an existing Stack."""
        if "stack_id" in getattr(data, "model_fields_set", set()):
            if data.stack_id is None:
                raise FieldValidationError(
                    field_location=["stack_id"],
                    message="Stack cannot be cleared",
                )
            existing = await self.session.get(Stack, data.stack_id)
            if not existing:
                raise FieldValidationError(
                    field_location=["stack_id"],
                    message=f"Stack ID {data.stack_id} not found",
                )

    async def _validate_id_list(
        self, model_cls: type[Any], ids: list[int] | None, field_name: str, label: str
    ) -> None:
        """Validate that all referenced IDs exist in the target table."""
        if not ids:
            return
        stmt = select(model_cls.id).where(model_cls.id.in_(ids))
        res = await self.session.exec(stmt)
        existing_ids = set(res.all())
        missing = [item_id for item_id in ids if item_id not in existing_ids]
        if missing:
            raise FieldValidationError(
                field_location=[field_name],
                message=f"{label} ID(s) not found: {missing}",
            )

    @before_create
    async def _validate_registries_on_create(self, model: Project):
        """Validate container_registry_ids and trusted_cert_ids before creating a project."""
        await self._validate_id_list(
            ContainerRegistry, model.container_registry_ids, "container_registry_ids", "Container registry"
        )
        await self._validate_id_list(
            TrustedCert, model.trusted_cert_ids, "trusted_cert_ids", "Trusted certificate"
        )

    @before_update
    async def _validate_registries_on_update(self, model: Project, data: Project):
        """Validate container_registry_ids and trusted_cert_ids before updating a project."""
        if hasattr(data, "container_registry_ids") and data.container_registry_ids is not None:
            await self._validate_id_list(
                ContainerRegistry, data.container_registry_ids, "container_registry_ids", "Container registry"
            )
        if hasattr(data, "trusted_cert_ids") and data.trusted_cert_ids is not None:
            await self._validate_id_list(
                TrustedCert, data.trusted_cert_ids, "trusted_cert_ids", "Trusted certificate"
            )

    async def _get_active_platform_services(self, model: Project) -> list[str]:
        """Return display names of any active platform services belonging to this project."""
        # Import inside method to avoid circular import with citadel.platform_service.base
        from citadel.platform_service.base import PlatformService

        active_services: list[str] = []
        for plat_svc_cls in PlatformService._registered_services:
            plat_cls = plat_svc_cls.model_class()
            state_cls = plat_svc_cls.state_model
            if not state_cls:
                continue
            stmt = (
                select(plat_cls)
                .join(state_cls, plat_cls.id == state_cls.platform_id)
                .where(plat_cls.project_id == model.id)
                .where(state_cls.active == True)  # noqa: E712
            )
            res = await self.session.exec(stmt)
            for plat in res.all():
                active_services.append(f"'{plat.name}' ({plat_svc_cls.service_type()})")
        return active_services

    async def _get_remaining_project_resources(self, model: Project) -> list[str]:
        """Return descriptions of any remaining resources inside this project that have yet to be deleted."""
        # Import inside method to avoid circular import with citadel.platform_service.base
        from citadel.platform_service.base import PlatformService

        remaining: list[str] = []
        checked_tables: set[str] = set()

        for plat_svc_cls in PlatformService._registered_services:
            plat_cls = plat_svc_cls.model_class()
            checked_tables.add(plat_cls.__tablename__)
            stmt = select(plat_cls).where(plat_cls.project_id == model.id)
            res = await self.session.exec(stmt)
            for plat in res.all():
                remaining.append(f"'{plat.name}' ({plat_svc_cls.service_type()})")

        for table in SQLModel.metadata.tables.values():
            if table.name in checked_tables or table.name == Project.__tablename__:
                continue
            for col in table.columns:
                if any(
                    fk.column.table.name == Project.__tablename__
                    for fk in col.foreign_keys
                ):
                    count_stmt = (
                        sa.select(sa.func.count())
                        .select_from(table)
                        .where(col == model.id)
                    )
                    count = await self.session.scalar(count_stmt) or 0
                    if count:
                        remaining.append(f"{table.name} ({count})")
                    break

        return remaining

    def _mark_decommissioned(self, model: Project) -> None:
        """Update project sync_state to mark integrations as decommissioned."""
        model.sync_state = {
            "status": "decommissioned",
            "updated_at": ts_now().isoformat(),
        }
        flag_modified(model, "sync_state")

    async def decommission(self, model: Project, force: bool = False) -> None:
        """Decommission project integrations, ArgoCD app/project, and namespace from Kubernetes."""
        active_services = await self._get_active_platform_services(model)
        if active_services and not force:
            names_str = ", ".join(active_services)
            raise ModelValidationError(
                message=(
                    f"Cannot decommission project '{model.name}': active platform service(s) "
                    f"{names_str} must be decommissioned first."
                )
            )

        remaining_resources = await self._get_remaining_project_resources(model)
        if remaining_resources and not force:
            resources_str = ", ".join(remaining_resources)
            raise ModelValidationError(
                message=(
                    f"Cannot decommission project '{model.name}': project still contains "
                    f"resource(s) {resources_str} that must be deleted first."
                )
            )

        if not model.k8s_cluster_id:
            self._mark_decommissioned(model)
            await self.session.flush()
            return

        stmt_status = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == model.k8s_cluster_id
        )
        cluster_status = (await self.session.exec(stmt_status)).one_or_none()
        if cluster_status and cluster_status.status == "error":
            reason = cluster_status.message or "Kubernetes cluster is unreachable"
            if not force:
                raise ModelValidationError(
                    message=f"Kubernetes cluster is unreachable: {reason}"
                )
            logger.warning(
                f"Cluster for project {model.name} is unreachable ({reason}), "
                "but force=True is set. Marking project decommissioned anyway."
            )
            self._mark_decommissioned(model)
            await self.session.flush()
            return

        stmt_cluster = select(K8sCluster).where(K8sCluster.id == model.k8s_cluster_id)
        cluster = (await self.session.exec(stmt_cluster)).one_or_none()
        if not cluster:
            if not force:
                raise ModelValidationError(
                    message=f"Kubernetes cluster {model.k8s_cluster_id} not found."
                )
            self._mark_decommissioned(model)
            await self.session.flush()
            return

        manifests: list[str] = []
        for key, _ in PROJECT_INTEGRATIONS:
            manifest, _ = await render_project_integration_manifest(
                self.session, model, key, include_optional_ingress=True
            )
            if manifest and manifest.strip():
                manifests.append(manifest)

        full_manifest = "\n---\n".join(manifests)
        namespace = model.k8s_namespace or model.name

        try:
            await decommission_manifest_from_cluster(cluster, full_manifest, namespace)
        except Exception as exc:
            if not force:
                logger.error(f"Failed to decommission project {model.name}: {exc}")
                err_str = str(exc)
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
                    message=f"Failed to decommission project from Kubernetes cluster: {err_str}"
                )
            logger.warning(
                f"Failed to delete resources from cluster for project {model.name}, "
                f"but force=True: {exc}"
            )

        self._mark_decommissioned(model)
        await self.session.flush()

    @before_delete()
    async def _prevent_delete_if_active(self, model: Project) -> None:
        """Prevent deleting a project while platform services or Kubernetes integrations are active."""
        active_services = await self._get_active_platform_services(model)
        if active_services:
            names_str = ", ".join(active_services)
            raise ModelValidationError(
                message=(
                    f"Cannot delete {model.title}: active platform service(s) "
                    f"{names_str} must be decommissioned first."
                )
            )

        remaining_resources = await self._get_remaining_project_resources(model)
        if remaining_resources:
            resources_str = ", ".join(remaining_resources)
            raise ModelValidationError(
                message=(
                    f"Cannot delete {model.title}: project still contains "
                    f"resource(s) {resources_str} that must be deleted first."
                )
            )

        sync_status = (model.sync_state or {}).get("status")
        if sync_status == "decommissioned" or not model.k8s_cluster_id:
            return

        stmt_status = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == model.k8s_cluster_id
        )
        cluster_status = (await self.session.exec(stmt_status)).one_or_none()
        if cluster_status and cluster_status.status == "error":
            if sync_status in ("completed", "in_progress"):
                raise ModelValidationError(
                    message=(
                        f"Cannot delete {model.title}: Project integrations may still be active "
                        "and cluster is unreachable. Please decommission first (use Force if needed)."
                    )
                )
            return

        if cluster_status and cluster_status.status == "online":
            stmt_cluster = select(K8sCluster).where(K8sCluster.id == model.k8s_cluster_id)
            cluster = (await self.session.exec(stmt_cluster)).one_or_none()
            if cluster:
                namespace = model.k8s_namespace or model.name
                _, integrations_status = await check_project_k8s_status(
                    cluster,
                    project_name=model.name,
                    namespace=namespace,
                    ingress_domain=model.ingress_domain,
                )
                if any(
                    info.get("status") in ("online", "pending", "stale", "outdated")
                    for info in integrations_status.values()
                ):
                    raise ModelValidationError(
                        message=(
                            f"Cannot delete {model.title}: Project integrations are currently active. "
                            "Please decommission first."
                        )
                    )

    @classmethod
    def widgets(cls) -> dict[str, Any]:

        return {
            "description": {"order": 5, "column_span": 2},
            "k8s_namespace": {"order": 6, "column_span": 2, "label": "K8S Namespace"},
            "ingress_domain": {
                "order": 7,
                "column_span": 2,
                "label": "Ingress Domain",
                "required": True,
            },
            "k8s_cluster_id": {
                "order": 10,
                "label": "K8S Cluster",
            },
            "ldap_config_id": {
                "order": 11,
                "label": "LDAP Configuration",
                "type": "relationship",
                "endpoint": "/api/v1/ldap_configs",
                "field": "id",
            },
            "smtp_config_id": {
                "order": 12,
                "label": "SMTP Configuration",
                "type": "relationship",
                "endpoint": "/api/v1/smtp_configs",
                "field": "id",
            },
            "stack_id": {
                "order": 13,
                "label": "Stack",
                "type": "relationship",
                "endpoint": "/api/v1/stacks",
                "field": "id",
            },
            "container_registry_ids": {
                "order": 14,
                "label": "Container Registries",
                "type": "relationship",
                "endpoint": "/api/v1/container_registries",
                "field": "id",
                "multiselect": True,
            },
            "trusted_cert_ids": {
                "order": 15,
                "label": "Trusted Certificates",
                "type": "relationship",
                "endpoint": "/api/v1/trusted_certs",
                "field": "id",
                "multiselect": True,
            },
        }

