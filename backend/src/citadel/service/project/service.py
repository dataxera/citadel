# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import logging
from typing import Any

from citadel.service import Service, after_create, before_create, before_update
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
        }

