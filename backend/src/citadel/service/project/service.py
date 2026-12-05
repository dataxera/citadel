# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import logging
from typing import Any

from sqlmodel import select
from citadel.fw.exc import FieldValidationError
from citadel.service import Service, after_create, before_create, before_update
from citadel.service.container_registry.model import ContainerRegistry
from citadel.service.trusted_certs.model import TrustedCert
from citadel.tasks.poll_coordinator import schedule_k8s_cluster_poll

from .model import Project
from . import permission

logger = logging.getLogger(__name__)


class ProjectService(Service[Project]):
    permissions = permission

    @classmethod
    def model_class(cls) -> type[Project]:
        return Project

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
        """Set default k8s_namespace to project name if not provided"""
        if not model.k8s_namespace:
            model.k8s_namespace = model.name

    @after_create()
    async def _sync_integrations_on_create(self, model: Project):
        """Trigger project integrations sync automatically when a project is created."""
        if model.k8s_cluster_id:
            # Import inside hook to avoid circular import with citadel.tasks.project_tasks
            from citadel.tasks.project_tasks import sync_project_integrations_task

            sync_project_integrations_task.delay(model.id)

    @before_update
    async def _handle_namespace_update(self, model: Project, data: Project):
        """Handle k8s_namespace update, ensuring it defaults to name if cleared"""
        if hasattr(data, "k8s_namespace") and not data.k8s_namespace:
            data.k8s_namespace = model.name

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

    @classmethod
    def widgets(cls) -> dict[str, Any]:

        return {
            "description": {"order": 5, "column_span": 2},
            "k8s_namespace": {"order": 6, "column_span": 2, "label": "K8S Namespace"},
            "ingress_domain": {
                "order": 7,
                "column_span": 2,
                "label": "Ingress Domain",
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

