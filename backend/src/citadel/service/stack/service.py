# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any
from citadel.fw.exc import FieldValidationError
from citadel.service import Service, before_create, before_update
from citadel.service.system_update.semver import parse_semver
from . import permission
from .model import Stack, parse_k8s_version


def _stack_sort_key(stack: Stack) -> tuple:
    """Return a sort key for ordering stacks from oldest to newest."""
    created_ts = stack.created.timestamp() if stack.created else 0.0
    stack_id = stack.id or 0
    try:
        sv = parse_semver(stack.version)
        return (1, sv, created_ts, stack_id)
    except (ValueError, AttributeError):
        return (0, created_ts, stack_id, stack.version or "")


def sort_stacks_newest_first(stacks: list[Stack]) -> list[Stack]:
    """Sort stacks from newest to oldest by SemVer version, then creation time and ID."""
    return sorted(stacks, key=_stack_sort_key, reverse=True)


class StackService(Service[Stack]):
    """Service for managing platform deployment stacks."""

    permissions = permission

    @classmethod
    def model_class(cls) -> type[Stack]:
        return Stack

    async def all(self) -> list[Stack]:
        """Return all stacks sorted from newest to oldest."""
        stacks = await super().all()
        return sort_stacks_newest_first(stacks)

    def _validate_k8s_versions(self, versions: Any):
        """Validate that supported_k8s_versions is a list of valid major.minor(.patch) strings."""
        if versions is None:
            return
        if not isinstance(versions, list):
            raise FieldValidationError(
                field_location=["supported_k8s_versions"],
                message="supported_k8s_versions must be a list of Kubernetes version strings",
            )
        for item in versions:
            if not isinstance(item, str) or parse_k8s_version(item) is None:
                raise FieldValidationError(
                    field_location=["supported_k8s_versions"],
                    message=f"Invalid Kubernetes version '{item}'. Expected format like '1.31' or '1.31.2'.",
                )

    def _validate_integration_lists(self, configuration: Any):
        """Validate optional cluster_integrations and project_integrations lists in stack configuration."""
        if not isinstance(configuration, dict):
            return
        for field_name in ("cluster_integrations", "project_integrations"):
            if field_name not in configuration or configuration[field_name] is None:
                continue
            val = configuration[field_name]
            if not isinstance(val, list) or not all(
                isinstance(item, str) and item.strip() for item in val
            ):
                raise FieldValidationError(
                    field_location=["configuration", field_name],
                    message=f"configuration.{field_name} must be a list of non-empty integration key strings",
                )

    @before_create
    async def _validate_on_create(self, model: Stack):
        """Validate supported_k8s_versions and integration metadata before creating a Stack."""
        self._validate_k8s_versions(model.supported_k8s_versions)
        self._validate_integration_lists(model.configuration)

    @before_update
    async def _validate_on_update(self, model: Stack, data: Stack):
        """Validate supported_k8s_versions and integration metadata before updating a Stack."""
        if "supported_k8s_versions" in getattr(data, "model_fields_set", set()):
            self._validate_k8s_versions(data.supported_k8s_versions)
        if "configuration" in getattr(data, "model_fields_set", set()):
            self._validate_integration_lists(data.configuration)

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        return {
            "version": {
                "order": 3,
                "label": "Stack Version",
                "placeholder": "e.g. v1.0.0",
            },
            "supported_k8s_versions": {
                "order": 4,
                "type": "json",
                "label": "Supported Kubernetes Versions",
            },
            "configuration": {
                "order": 5,
                "type": "json",
                "label": "Stack Configuration",
            },
        }
