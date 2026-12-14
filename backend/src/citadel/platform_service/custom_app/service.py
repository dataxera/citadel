# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import base64
import logging
import os
import shlex
from typing import Any

from fastapi import HTTPException
from citadel.platform_service.overview import ServiceOverviewSpec
from citadel.crypto import EncryptionError, decrypt_password, encrypt_password
from citadel.fw.hooks import before_create, before_update
from citadel.fw.model import copy_model_with_updates
from citadel.platform_service.base import PlatformService

from .model import CustomAppPlatform, CustomAppPlatformState

logger = logging.getLogger(__name__)


class CustomAppPlatformService(PlatformService[CustomAppPlatform]):
    """Service for deploying and managing single-container custom web applications."""

    template_directory: str = os.path.join(os.path.dirname(__file__), "templates")
    state_model: type[CustomAppPlatformState] = CustomAppPlatformState

    @classmethod
    def model_class(cls) -> type[CustomAppPlatform]:
        """Return the SQLModel class for CustomAppPlatform."""
        return CustomAppPlatform

    @classmethod
    def service_path(cls) -> str:
        """Return the base API path for this platform service."""
        return "/platform/custom-app"

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for Custom App configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Application identity, container image, and startup command.",
                "order": 0,
                "fields": [
                    "project_id",
                    "name",
                    "title",
                    "container_url",
                    "command",
                    "args",
                ],
            },
            {
                "id": "resources",
                "label": "Resources & Scaling",
                "description": "Replica count, CPU/memory allocations, and Kubernetes placement.",
                "order": 1,
                "fields": [
                    "cluster_role",
                    "deployment_method",
                    "replicas",
                    "cpu_request",
                    "cpu_limit",
                    "mem_request",
                    "mem_limit",
                ],
            },
            {
                "id": "environment",
                "label": "Environment",
                "description": "Plain and secret environment variables injected into the container.",
                "order": 2,
                "fields": ["env_vars", "env_secrets"],
            },
            {
                "id": "networking",
                "label": "Networking",
                "description": "HTTP ingress port and LoadBalancer port mappings.",
                "order": 3,
                "fields": ["http_port", "enable_load_balancer", "load_balancer_ports"],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Return DynamicForm widget configuration for CustomAppPlatform fields."""
        return {
            **super().widgets(),
            **cls.placement_widgets(order_base=5.0),
            "container_url": {
                "order": 10,
                "label": "Container Image URL",
                "type": "text",
                "column_span": 2,
            },
            "http_port": {
                "order": 12,
                "label": "HTTP Ingress Port",
                "type": "number",
            },
            "replicas": {
                "order": 13,
                "label": "Replicas",
                "type": "number",
            },
            "command": {
                "order": 14,
                "label": "Command Override (Optional)",
                "type": "text",
            },
            "args": {
                "order": 15,
                "label": "Args Override (Optional)",
                "type": "text",
            },
            "env_vars": {
                "order": 20,
                "label": "Environment Variables (Non-Secret)",
                "type": "key-value",
                "column_span": 2,
            },
            "env_secrets": {
                "order": 21,
                "label": "Environment Variables (Secrets)",
                "type": "secret-key-value",
                "column_span": 2,
            },
            "enable_load_balancer": {
                "order": 30,
                "label": "Enable LoadBalancer",
                "type": "boolean",
            },
            "load_balancer_ports": {
                "order": 31,
                "label": "LoadBalancer Port Mappings",
                "type": "port-mappings",
                "column_span": 2,
            },
            "cpu_request": {
                "order": 40,
                "label": "CPU Request (Cores)",
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
            },
            "cpu_limit": {
                "order": 41,
                "label": "CPU Limit (Cores)",
                "type": "range",
                "min": 0.1,
                "max": 32,
                "step": 0.1,
            },
            "mem_request": {
                "order": 42,
                "label": "Memory Request (Gi)",
                "type": "range",
                "min": 0.25,
                "max": 64,
                "step": 0.25,
            },
            "mem_limit": {
                "order": 43,
                "label": "Memory Limit (Gi)",
                "type": "range",
                "min": 0.25,
                "max": 128,
                "step": 0.25,
            },
        }

    @before_create
    async def _handle_secrets_create(self, model: CustomAppPlatform) -> None:
        """Encrypt each secret environment variable value before creation."""
        raw_secrets = getattr(model, "env_secrets", None) or {}
        encrypted: dict[str, str] = {}
        for key, val in raw_secrets.items():
            clean_key = str(key).strip()
            if not clean_key or val is None:
                continue
            val_str = str(val)
            if val_str in ("__REDACTED__", "__CLEAR__"):
                continue
            try:
                encrypted[clean_key] = encrypt_password(val_str)
            except EncryptionError as e:
                raise HTTPException(
                    status_code=500,
                    detail=f"Failed to encrypt env_secrets[{clean_key}]: {str(e)}",
                )
        model.env_secrets = encrypted

    @before_update
    async def _handle_secrets_update(
        self, model: CustomAppPlatform, data: CustomAppPlatform
    ) -> None:
        """Encrypt new/updated secret keys and preserve __REDACTED__ entries."""
        data_dict = data.model_dump(exclude_unset=True)
        if "env_secrets" not in data_dict:
            return

        incoming = data_dict.get("env_secrets") or {}
        existing = getattr(model, "env_secrets", None) or {}
        updated: dict[str, str] = {}

        for key, val in incoming.items():
            clean_key = str(key).strip()
            if not clean_key or val is None:
                continue
            val_str = str(val)
            if val_str == "__CLEAR__":
                continue
            if val_str == "__REDACTED__":
                if clean_key in existing and existing[clean_key]:
                    updated[clean_key] = existing[clean_key]
            else:
                try:
                    updated[clean_key] = encrypt_password(val_str)
                except EncryptionError as e:
                    raise HTTPException(
                        status_code=500,
                        detail=f"Failed to encrypt env_secrets[{clean_key}]: {str(e)}",
                    )
        data.env_secrets = updated

    async def post_process_model(
        self, model: CustomAppPlatform
    ) -> CustomAppPlatform:
        """Redact all secret environment variable values before returning to client."""
        if hasattr(super(), "post_process_model"):
            model = await super().post_process_model(model)

        secrets_map = getattr(model, "env_secrets", None)
        if not secrets_map:
            return model

        redacted_secrets = {
            k: "__REDACTED__" for k, v in secrets_map.items() if v
        }
        return copy_model_with_updates(model, {"env_secrets": redacted_secrets})

    async def template_vars(self, model: CustomAppPlatform) -> dict[str, Any]:
        """Resolve template variables for rendering Kubernetes manifests."""
        vars_dict = model.model_dump()
        self.populate_scheduling_vars(
            model, vars_dict, pod_labels={"app.kubernetes.io/instance": model.name}
        )

        namespace = await self._resolve_namespace(model)
        project = await self.project(model)
        vars_dict["namespace"] = namespace
        vars_dict["ingress_domain"] = project.ingress_domain
        vars_dict["image"] = model.container_url

        # Resolve Helm chart coordinates from Stack
        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model,
            "custom_app",
            "main",
            "ghcr.io/dataxera/citadel/charts",
            "custom-app",
            "0.1.0",
        )
        vars_dict["chart_repo"] = chart_repo
        vars_dict["chart_name"] = chart_name
        vars_dict["chart_version"] = chart_version

        # Split container_url into repository and tag (handling registry ports like host:5000/app:v1)
        last_slash = model.container_url.rfind("/")
        last_colon = model.container_url.rfind(":")
        if last_colon > last_slash:
            vars_dict["image_repository"] = model.container_url[:last_colon]
            vars_dict["image_tag"] = model.container_url[last_colon + 1 :]
        else:
            vars_dict["image_repository"] = model.container_url
            vars_dict["image_tag"] = "latest"

        # Stringify non-secret env vars for ConfigMap
        raw_env = model.env_vars or {}
        vars_dict["env_vars_str"] = {
            str(k): str(v) for k, v in raw_env.items() if str(k).strip()
        }

        # Decrypt and base64-encode secret env vars for Secret
        raw_secrets = model.env_secrets or {}
        secrets_b64: dict[str, str] = {}
        for k, enc_v in raw_secrets.items():
            clean_k = str(k).strip()
            if not clean_k or not enc_v:
                continue
            plain_v = decrypt_password(enc_v)
            secrets_b64[clean_k] = base64.b64encode(plain_v.encode("utf-8")).decode(
                "utf-8"
            )
        vars_dict["env_secrets_b64"] = secrets_b64

        # Parse optional command and args
        vars_dict["command_list"] = (
            shlex.split(model.command) if model.command and model.command.strip() else []
        )
        vars_dict["args_list"] = (
            shlex.split(model.args) if model.args and model.args.strip() else []
        )

        return vars_dict

    async def overview_spec(self, model: CustomAppPlatform) -> ServiceOverviewSpec:
        """Return selectors for Custom App overview."""
        service_names = [f"{model.name}-lb"] if getattr(model, "enable_loadbalancer", False) else []
        return ServiceOverviewSpec(
            pod_label_selectors=[f"app.kubernetes.io/instance={model.name}"],
            service_label_selectors=[f"app.kubernetes.io/instance={model.name}"],
            service_names=service_names,
            pvc_label_selectors=[f"app.kubernetes.io/instance={model.name}"],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )
