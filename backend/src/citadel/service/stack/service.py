# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any
from citadel.fw.exc import FieldValidationError
from citadel.service import Service, before_create, before_update
from . import permission
from .model import Stack, parse_k8s_version


class StackService(Service[Stack]):
    """Service for managing platform deployment stacks."""

    permissions = permission

    @classmethod
    def model_class(cls) -> type[Stack]:
        return Stack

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

    @before_create
    async def _validate_on_create(self, model: Stack):
        """Validate supported_k8s_versions before creating a Stack."""
        self._validate_k8s_versions(model.supported_k8s_versions)

    @before_update
    async def _validate_on_update(self, model: Stack, data: Stack):
        """Validate supported_k8s_versions before updating a Stack."""
        if "supported_k8s_versions" in getattr(data, "model_fields_set", set()):
            self._validate_k8s_versions(data.supported_k8s_versions)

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
