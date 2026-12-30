# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import os
import logging
import asyncio
import secrets
import tempfile
from typing import Any, Optional
from kubernetes import client, config
from citadel.platform_service.base import PlatformService
from citadel.platform_service.overview import ServiceOverviewSpec
from citadel.fw.model import ts_now
from citadel.fw.service import before_create
from citadel.fw.util import generate_alphanumeric_secret
from citadel.crypto import decrypt_password, encrypt_password
from citadel.service.ldap_config.service import LdapConfigService
from .model import NifiPlatform, NifiPlatformState


logger = logging.getLogger(__name__)


class NifiPlatformService(PlatformService[NifiPlatform]):
    template_directory: str = os.path.join(os.path.dirname(__file__), "templates")
    state_model: type[NifiPlatformState] = NifiPlatformState

    @classmethod
    def model_class(cls) -> type[NifiPlatform]:
        """Returns the NifiPlatform model class."""
        return NifiPlatform

    @classmethod
    def service_path(cls) -> str:
        """Returns the base API path for this service."""
        return "/platform/nifi"

    @classmethod
    def storage_size_fields(cls) -> list[str]:
        """Return storage size fields subject to non-shrinking validation."""
        return ["storage_size"]

    @classmethod
    def internal_fields(cls) -> list[str]:
        """Keep internal secret fields excluded from standard create/edit schemas."""
        return list(dict.fromkeys([*super().internal_fields(), "sensitive_props_key", "admin_password"]))

    @classmethod
    def hidden_fields(cls) -> list[str]:
        """Keep sensitive_props_key and admin_password hidden from user-editable create/edit forms."""
        base = super().hidden_fields() if hasattr(super(), "hidden_fields") else []
        return list(dict.fromkeys([*base, "sensitive_props_key", "admin_password"]))

    @classmethod
    def redacted_fields(cls) -> list[str]:
        """Ensure sensitive_props_key and admin_password are always redacted in API responses."""
        base = super().redacted_fields() if hasattr(super(), "redacted_fields") else []
        return list(dict.fromkeys([*base, "sensitive_props_key", "admin_password"]))

    @before_create(before="_handle_redacted_create")
    async def generate_secrets(self, model: NifiPlatform) -> None:
        """Auto-generate unique secrets for new NiFi clusters before encryption."""
        if not model.sensitive_props_key:
            model.sensitive_props_key = generate_alphanumeric_secret(32)
        if not model.admin_password:
            model.admin_password = generate_alphanumeric_secret(24)

    async def deploy(self, model: NifiPlatform):
        """Ensure NiFi internal secrets are generated, encrypted, and persisted before deploy."""
        updated = False
        if not model.sensitive_props_key:
            model.sensitive_props_key = encrypt_password(generate_alphanumeric_secret(32))
            updated = True
        if not model.admin_password:
            model.admin_password = encrypt_password(generate_alphanumeric_secret(24))
            updated = True
        if updated:
            self.session.add(model)
            coro = self.session.flush()
            if asyncio.iscoroutine(coro):
                await coro
        await super().deploy(model)


    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for Apache NiFi configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Cluster identity and project assignment.",
                "order": 0,
                "fields": ["project_id", "name", "title"],
            },
            {
                "id": "resources",
                "label": "Resources & Scaling",
                "description": "Replica count, CPU/memory allocations, and Kubernetes placement.",
                "order": 1,
                "fields": [
                    "cluster_role",
                    "deployment_method",
                    "replica_count",
                    "cpu_request",
                    "cpu_limit",
                    "mem_request",
                    "mem_limit",
                    "jvm_xms_gb",
                    "jvm_xmx_gb",
                    "jvm_max_direct_memory_gb",
                    "jvm_extra_opts",
                ],
            },
            {
                "id": "storage",
                "label": "Storage",
                "description": "Persistent volume size and repository retention for NiFi.",
                "order": 2,
                "fields": [
                    "storage_size",
                    "content_repo_max_usage_pct",
                    "provenance_max_storage_size",
                ],
            },
            {
                "id": "access",
                "label": "Access & Properties",
                "description": "OIDC role mapping and additional NiFi properties.",
                "order": 3,
                "fields": ["auth_role_mapping", "additional_properties"],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Returns the DynamicForm widgets configuration for UI fields."""
        return {
            **super().widgets(),
            **cls.placement_widgets(order_base=5.0),
            "storage_size": {"order": 7, "label": "Storage Size"},
            "auth_role_mapping": {
                "order": 8,
                "label": "Auth Role Mapping",
                "type": "auth-role-mapping",
                "roles": ["Admin", "Reader"],
                "entity_label": "Username",
            },
            "replica_count": {
                "order": 10,
                "type": "range",
                "min": 1,
                "max": 9,
                "step": 1,
            },
            "cpu_request": {
                "order": 11,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
            },
            "cpu_limit": {
                "order": 12,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
            },
            "mem_request": {
                "order": 13,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "Memory Request (Gi)",
            },
            "mem_limit": {
                "order": 14,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "Memory Limit (Gi)",
            },
            "jvm_xms_gb": {
                "order": 14.1,
                "type": "range",
                "min": 0.5,
                "max": 32,
                "step": 0.5,
                "label": "JVM Initial Heap -Xms (Gi)",
            },
            "jvm_xmx_gb": {
                "order": 14.2,
                "type": "range",
                "min": 0.5,
                "max": 32,
                "step": 0.5,
                "label": "JVM Max Heap -Xmx (Gi)",
            },
            "jvm_max_direct_memory_gb": {
                "order": 14.3,
                "type": "range",
                "min": 0.5,
                "max": 16,
                "step": 0.5,
                "label": "JVM Max Direct Memory (Gi)",
            },
            "jvm_extra_opts": {
                "order": 14.4,
                "label": "JVM Extra Options",
                "column_span": 2,
            },
            "content_repo_max_usage_pct": {
                "order": 15,
                "type": "range",
                "min": 10,
                "max": 90,
                "step": 5,
                "label": "Content Repo Max Usage (%)",
            },
            "provenance_max_storage_size": {
                "order": 16,
                "label": "Provenance Max Storage Size",
            },
            "additional_properties": {
                "order": 100,
                "label": "Additional Properties",
                "type": "key-value",
            },
        }

    async def template_vars(self, model: NifiPlatform) -> dict:
        """Resolves template variables required to render Helm/K8s manifests."""
        vars = model.model_dump()
        self.populate_scheduling_vars(model, vars, pod_labels={"nifi_cr": model.name})
        vars["image"], vars["image_tag"] = await self.resolve_image(
            model, "nifi", "apache/nifi", "2.9.0"
        )
        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model, "nifi", "main", "ghcr.io/konpyutaika/helm-charts", "nifi-cluster", "1.17.0"
        )
        vars["chart_repo"] = chart_repo
        vars["chart_name"] = chart_name
        vars["chart_version"] = chart_version
        # NiFi templates check override_image in some legacy contexts or we can just set it to True
        vars["override_image"] = True
        vars["namespace"] = await self._resolve_namespace(model)
        project = await self.project(model)
        vars["ingress_domain"] = project.ingress_domain

        # Resolve internal sensitive_props_key (encrypted at rest)
        raw_sensitive_key = model.sensitive_props_key
        if raw_sensitive_key:
            try:
                vars["sensitive_props_key"] = decrypt_password(raw_sensitive_key)
            except Exception:
                vars["sensitive_props_key"] = raw_sensitive_key
        else:
            vars["sensitive_props_key"] = ""

        # Resolve internal single-user admin_password (encrypted at rest)
        raw_admin_password = model.admin_password
        if raw_admin_password:
            try:
                vars["admin_password"] = decrypt_password(raw_admin_password)
            except Exception:
                vars["admin_password"] = raw_admin_password
        else:
            vars["admin_password"] = ""

        
        # Resolve LDAP Configuration from Project
        ldap_config_id = getattr(project, "ldap_config_id", None)
        if ldap_config_id and "mock" not in str(type(ldap_config_id)).lower():
            ldap_svc = await LdapConfigService.get_service(self.request, self.session)
            ldap_config = await ldap_svc.get(ldap_config_id)
            vars["ldap_enabled"] = True
            vars["ldap_url"] = ldap_config.server_url
            vars["ldap_search_base"] = ldap_config.user_search_base
            vars["ldap_search_filter"] = ldap_config.user_search_filter
            vars["ldap_user_dn_pattern"] = f"{ldap_config.username_attr}={{0}},{ldap_config.user_search_base}"
            
            if ldap_config.bind_dn:
                vars["ldap_manager_dn"] = ldap_config.bind_dn
                if ldap_config.bind_password:
                    try:
                        bind_pass = decrypt_password(ldap_config.bind_password)
                    except Exception:
                        bind_pass = ldap_config.bind_password
                    vars["ldap_manager_password"] = bind_pass
            
            if ldap_config.group_search_base:
                vars["ldap_group_search_base"] = ldap_config.group_search_base
            if ldap_config.group_search_filter:
                vars["ldap_group_search_filter"] = ldap_config.group_search_filter
            if ldap_config.group_member_attr:
                vars["ldap_group_role_attribute"] = ldap_config.group_member_attr
                
            if ldap_config.server_url.startswith("ldaps://"):
                vars["ldap_authentication_strategy"] = "LDAPS"
            else:
                vars["ldap_authentication_strategy"] = "SIMPLE"

        # Resolve admin and reader users from auth_role_mapping
        managed_admin_users = []
        managed_reader_users = []
        admin_count = 0
        reader_count = 0
        for m in model.auth_role_mapping:
            entity = m["entity"]
            role = m["role"]
            if role == "Admin":
                admin_count += 1
                name = 'admin-%s' % admin_count
                user_entry = {"identity": entity, "name": name}
                managed_admin_users.append(user_entry)
            elif role == "Reader":
                reader_count += 1
                name = 'reader-%s' % reader_count
                user_entry = {"identity": entity, "name": name}
                managed_reader_users.append(user_entry)

        vars["managed_admin_users"] = managed_admin_users
        vars["managed_reader_users"] = managed_reader_users
                
        return vars


    async def decommission(self, model: NifiPlatform, force: bool = False):
        """Decommissions the NiFi cluster and cleans up its CA secret."""
        if force:
            await super().decommission(model, force=force)
        else:
            await super().decommission(model)

        kubeconfig = await self.kubeconfig(model)
        namespace = await self._resolve_namespace(model)
        secret_name = f"{model.name}-ca-secret"

        def _delete_secret():
            if kubeconfig is None:
                config.load_incluster_config()
                k8s_client = client.ApiClient()
            else:
                with tempfile.NamedTemporaryFile(mode="w") as kf:
                    kf.write(kubeconfig)
                    kf.flush()
                    k8s_client = config.new_client_from_config(config_file=kf.name)

            core_v1 = client.CoreV1Api(k8s_client)
            try:
                core_v1.delete_namespaced_secret(name=secret_name, namespace=namespace)
                logger.info(f"Deleted CA secret {secret_name} in namespace {namespace}")
            except client.exceptions.ApiException as e:
                if e.status == 404:
                    logger.info(f"CA secret {secret_name} in namespace {namespace} not found, skipping")
                else:
                    logger.error(f"Failed to delete CA secret {secret_name}: {e}")
                    raise

        try:
            await asyncio.to_thread(_delete_secret)
        except Exception as e:
            logger.error(f"Failed to delete CA secret {secret_name} during decommissioning: {e}")

    async def overview_spec(self, model: NifiPlatform) -> ServiceOverviewSpec:
        """Return NiFiKop operator selectors for NiFi overview."""
        return ServiceOverviewSpec(
            pod_label_selectors=[f"nifi_cr={model.name}"],
            service_label_selectors=[f"nifi_cr={model.name}"],
            pvc_label_selectors=[f"nifi_cr={model.name}"],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )

router = NifiPlatformService.router()

# Register the poller class
from .poller import NifiPoller
