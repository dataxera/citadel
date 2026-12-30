# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import os
import hashlib
import httpx
import bcrypt
import secrets
import logging
import re
import asyncio
import tempfile
import base64
import random
import string
import yaml
import jinja2 as j2
import json


from typing import Any, Optional, Literal
from kubernetes import client, config
from kubernetes.stream import stream as k8s_stream
from pydantic import ValidationError

from citadel.fw.exc import FieldValidationError
from citadel.fw.service import before_create, before_delete, VALIDATION_MODE
from citadel.platform_service.base import (
    PlatformService,
    ServiceOverviewSpec,
    _get_jinja_env,
)
from citadel.fw.model import ts_now
from citadel.platform_service.hive_metastore.service import (
    HiveMetastorePlatformService,
)
from citadel.datasource_service import DatabaseSourceService
from citadel.service.s3_storage.service import S3StorageService
from citadel.service.ldap_config.service import LdapConfigService
from citadel.crypto import decrypt_password, encrypt_password
from citadel.fw.util import generate_alphanumeric_secret, generate_password

from .model import TrinoPlatform, TrinoPlatformState

logger = logging.getLogger(__name__)

_BCRYPT_ALPHABET = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def _deterministic_bcrypt_hash(seed: str, password: str) -> str:
    """Return a deterministic $2y$10$ bcrypt hash so manifest renders remain stable across polls."""
    digest = hashlib.sha256(f"{seed}:{password}".encode("utf-8")).digest()
    salt_chars = "".join(_BCRYPT_ALPHABET[digest[i] & 0x3F] for i in range(21)) + "."
    salt = f"$2b$10${salt_chars}".encode("utf-8")
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")
    if hashed.startswith("$2b$"):
        hashed = "$2y$" + hashed[4:]
    return hashed


def _validate_trino_identifier(name: str, label: str = "identifier") -> str:
    """Validate a Trino identifier to prevent SQL injection."""
    clean = (name or "").strip()
    if not clean or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", clean):
        raise ValueError(f"Invalid {label}: {name!r}")
    return clean


class TrinoPlatformService(PlatformService[TrinoPlatform]):
    template_directory: str = os.path.join(os.path.dirname(__file__), "templates")
    state_model: type[TrinoPlatformState] = TrinoPlatformState
    SUPPORTED_CATALOG_DRIVERS = ["postgresql", "mysql", "trino", "mssql", "oracle"]

    @classmethod
    def model_class(cls) -> type[TrinoPlatform]:
        return TrinoPlatform

    @classmethod
    def service_path(cls) -> str:
        return "/platform/trino"

    @classmethod
    def internal_fields(cls) -> list[str]:
        return super().internal_fields() + ["internal_shared_secret", "admin_password", "jks_password"]

    @classmethod
    def redacted_fields(cls) -> list[str]:
        return ["internal_shared_secret", "admin_password", "jks_password"]

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for Trino configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Cluster identity and project assignment.",
                "order": 0,
                "fields": ["project_id", "name", "title"],
            },
            {
                "id": "coordinator_resources",
                "label": "Coordinator Resources",
                "description": "Coordinator CPU/memory allocations, JVM heap, and Kubernetes placement.",
                "order": 1,
                "fields": [
                    "coordinator_cluster_role",
                    "coordinator_deployment_method",
                    "coordinator_cpu_request",
                    "coordinator_cpu_limit",
                    "coordinator_mem_request",
                    "coordinator_mem_limit",
                    "coordinator_jvm_xms_gb",
                    "coordinator_jvm_xmx_gb",
                    "include_coordinator",
                ],
            },
            {
                "id": "worker_resources",
                "label": "Worker Resources & Scaling",
                "description": "Worker replicas, CPU/memory allocations, JVM heap, query memory limits, and Kubernetes placement.",
                "order": 2,
                "fields": [
                    "worker_cluster_role",
                    "worker_deployment_method",
                    "replica_count",
                    "cpu_request",
                    "cpu_limit",
                    "mem_request",
                    "mem_limit",
                    "worker_jvm_xms_gb",
                    "worker_jvm_xmx_gb",
                    "jvm_extra_opts",
                    "query_max_memory",
                    "query_max_memory_per_node",
                    "memory_heap_headroom_per_node",
                ],
            },
            {
                "id": "catalogs",
                "label": "Catalogs & Sources",
                "description": "Connected Hive Metastores and external database sources.",
                "order": 3,
                "fields": ["hms_ids", "database_source_ids"],
            },
            {
                "id": "security",
                "label": "Access Control",
                "description": "Trino catalog and schema access control rules.",
                "order": 4,
                "fields": ["rules"],
            },
            {
                "id": "networking",
                "label": "Networking",
                "description": "External LoadBalancer exposure.",
                "order": 5,
                "fields": ["enable_loadbalancer"],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        return {
            **super().widgets(),
            **cls.placement_widgets("coordinator", "Coordinator", 14.5),
            **cls.placement_widgets("worker", "Worker", 9.5),
            "replica_count": {
                "order": 10,
                "type": "range",
                "min": 1,
                "max": 10,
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
                "max": 128,
                "step": 0.5,
                "label": "Worker Memory Limit (Gi)",
            },
            "worker_jvm_xms_gb": {
                "order": 14.1,
                "type": "range",
                "min": 0.5,
                "max": 96,
                "step": 0.5,
                "label": "Worker JVM Initial Heap -Xms (Gi)",
            },
            "worker_jvm_xmx_gb": {
                "order": 14.2,
                "type": "range",
                "min": 0.5,
                "max": 96,
                "step": 0.5,
                "label": "Worker JVM Max Heap -Xmx (Gi)",
            },
            "jvm_extra_opts": {
                "order": 14.3,
                "label": "JVM Extra Options",
                "column_span": 2,
            },
            "query_max_memory": {
                "order": 14.4,
                "label": "Cluster Query Max Memory",
            },
            "query_max_memory_per_node": {
                "order": 14.5,
                "label": "Per-Node Query Max Memory",
            },
            "memory_heap_headroom_per_node": {
                "order": 14.6,
                "label": "Per-Node Heap Headroom",
            },
            "coordinator_cpu_request": {
                "order": 14.7,
                "type": "range",
                "min": 0.1,
                "max": 32,
                "step": 0.1,
                "label": "Coordinator CPU Request",
            },
            "coordinator_cpu_limit": {
                "order": 14.8,
                "type": "range",
                "min": 0.1,
                "max": 32,
                "step": 0.1,
                "label": "Coordinator CPU Limit",
            },
            "coordinator_mem_request": {
                "order": 14.9,
                "type": "range",
                "min": 0.5,
                "max": 128,
                "step": 0.5,
                "label": "Coordinator Memory Request (Gi)",
            },
            "coordinator_mem_limit": {
                "order": 14.91,
                "type": "range",
                "min": 0.5,
                "max": 128,
                "step": 0.5,
                "label": "Coordinator Memory Limit (Gi)",
            },
            "coordinator_jvm_xms_gb": {
                "order": 14.92,
                "type": "range",
                "min": 0.5,
                "max": 96,
                "step": 0.5,
                "label": "Coordinator JVM Initial Heap -Xms (Gi)",
            },
            "coordinator_jvm_xmx_gb": {
                "order": 14.93,
                "type": "range",
                "min": 0.5,
                "max": 96,
                "step": 0.5,
                "label": "Coordinator JVM Max Heap -Xmx (Gi)",
            },
            "include_coordinator": {
                "order": 14.94,
                "type": "boolean",
                "label": "Schedule Tasks on Coordinator",
            },
            "enable_loadbalancer": {
                "order": 15,
                "type": "boolean",
                "label": "Enable Load Balancer",
            },
            "hms_ids": {
                "order": 20,
                "label": "Hive Metastores",
                "type": "relationship",
                "endpoint": "/api/v1/platform/hive-metastore",
                "field": "id",
                "multiselect": True,
            },
            "database_source_ids": {
                "order": 21,
                "label": "Database Sources",
                "type": "relationship",
                "endpoint": "/api/v1/database-sources",
                "field": "id",
                "multiselect": True,
            },
            "rules": {
                "order": 30,
                "label": "Access Control Rules",
                "type": "json",
                "column_span": 2,
                "placeholder": '{\n  "catalogs": [\n    {\n      "user": "admin",\n      "catalog": ".*",\n      "allow": "all"\n    }\n  ]\n}',
            },
        }

    @before_create(before="_handle_redacted_create")
    async def generate_passwords(self, model: TrinoPlatform):
        """Autogenerate random passwords for Trino components."""
        model.admin_password = generate_password()
        if not model.jks_password:
            model.jks_password = generate_alphanumeric_secret(24)

    async def get_preferred_catalog(self, model: TrinoPlatform) -> Optional[str]:
        """
        Determines the preferred catalog for CLI examples.
        Priority: Hive/Iceberg (Lakehouse) > Data Source
        """
        if model.hms_ids:
            hms_svc = await HiveMetastorePlatformService.get_service(
                self.request, self.session
            )
            hms_model = await hms_svc.get(model.hms_ids[0])
            return hms_model.name

        if model.database_source_ids:
            ds_svc = await DatabaseSourceService.get_service(self.request, self.session)
            ds_model = await ds_svc.get(model.database_source_ids[0])
            return ds_model.name

        return None

    async def template_vars(self, model: TrinoPlatform) -> dict:
        vars = await super().template_vars(model)
        # Backfill JVM/memory defaults for legacy DB rows with NULL columns loaded via ORM
        vars.update(TrinoPlatform._compute_memory_defaults(vars))
        if vars.get("jvm_extra_opts") is None:
            vars["jvm_extra_opts"] = ""
        for f in self.redacted_fields():
            vars.pop(f, None)
        resolved_img, resolved_tag = await self.resolve_image(
            model, "trino", "trinodb/trino:482"
        )
        vars["image"] = f"{resolved_img}:{resolved_tag}"
        vars["image_tag"] = resolved_tag
        tls_img, tls_tag = await self.resolve_image(
            model, "trino", "eclipse-temurin", "17-jre-alpine", image_key="prepare_tls"
        )
        vars["prepare_tls_image"] = f"{tls_img}:{tls_tag}"
        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model, "trino", "main", "https://trinodb.github.io/charts", "trino", "1.41.0"
        )
        vars["chart_repo"] = chart_repo
        vars["chart_name"] = chart_name
        vars["chart_version"] = chart_version
        vars["override_image"] = True
        vars["namespace"] = await self._resolve_namespace(model)
        project = await self.project(model)
        vars["project_name"] = project.name
        vars["ingress_domain"] = project.ingress_domain

        # HTTPS is mandatory
        vars["enable_https"] = True

        # Per-component scheduling / affinity
        self.populate_component_scheduling_vars(
            model,
            vars,
            [
                (
                    "coordinator",
                    {
                        "app.kubernetes.io/instance": model.name,
                        "app.kubernetes.io/component": "coordinator",
                    },
                ),
                (
                    "worker",
                    {
                        "app.kubernetes.io/instance": model.name,
                        "app.kubernetes.io/component": "worker",
                    },
                ),
            ],
        )

        if model.internal_shared_secret:
            try:
                vars["internal_shared_secret"] = decrypt_password(
                    model.internal_shared_secret
                )
            except Exception:
                vars["internal_shared_secret"] = model.internal_shared_secret

        jks_pass = ""
        if model.jks_password:
            try:
                jks_pass = decrypt_password(model.jks_password)
            except Exception:
                jks_pass = model.jks_password
        vars["jks_password"] = jks_pass
        vars["jks_password_b64"] = (
            base64.b64encode(jks_pass.encode("utf-8")).decode("utf-8")
            if jks_pass
            else ""
        )

        # 1. Resolve HMS and Data Sources Catalogs
        catalogs = []
        if model.hms_ids:
            hms_svc = await HiveMetastorePlatformService.get_service(
                self.request, self.session
            )
            for hms_id in model.hms_ids:
                hms_model = await hms_svc.get(hms_id)
                hms_state = await hms_svc.platform_state(hms_model)

                if not getattr(self, "_decommissioning", False) and (not hms_state or not hms_state.active):
                    raise ValueError(
                        f"Managed Hive Metastore {hms_model.name} is not active"
                    )

                hms_namespace = await hms_svc._resolve_namespace(hms_model)
                hms_uri = (
                    hms_state.hms_uri
                    or f"thrift://{hms_model.name}.{hms_namespace}.svc.cluster.local:9083"
                )

                catalog = {
                    "catalog": hms_model.name,
                    "properties": {
                        "connector.name": "lakehouse",
                        "hive.metastore.uri": hms_uri,
                    },
                }

                if hms_model.s3_storage_id:
                    s3_svc = await S3StorageService.get_service(
                        self.request, self.session
                    )
                    s3_model = await s3_svc.get(hms_model.s3_storage_id)
                    catalog["properties"]["fs.native-s3.enabled"] = "true"
                    catalog["properties"]["s3.endpoint"] = s3_model.endpoint_url

                    # Default region to us-east-1 if empty or if endpoint_url is set (local)
                    s3_region = s3_model.region
                    if not s3_region or not s3_region.strip() or s3_model.endpoint_url:
                        s3_region = "us-east-1"
                    catalog["properties"]["s3.region"] = s3_region

                    catalog["properties"]["s3.aws-access-key"] = s3_model.access_key
                    if s3_model.secret_key:
                        try:
                            catalog["properties"]["s3.aws-secret-key"] = (
                                decrypt_password(s3_model.secret_key)
                            )
                        except Exception:
                            catalog["properties"][
                                "s3.aws-secret-key"
                            ] = s3_model.secret_key
                    catalog["properties"]["s3.path-style-access"] = "true"

                catalogs.append(catalog)

        # 2. Resolve Database Sources
        if model.database_source_ids:
            ds_svc = await DatabaseSourceService.get_service(self.request, self.session)
            for ds_id in model.database_source_ids:
                ds = await ds_svc.get(ds_id)

                # Default mapping of engines to trino catalog connectors
                # Some typical ones: postgresql -> postgresql, mysql -> mysql
                connector_name = "sqlserver" if ds.engine == "mssql" else ds.engine

                catalog = {
                    "catalog": ds.name,
                    "properties": {
                        "connector.name": connector_name,
                    },
                }

                host_port = f"{ds.host}" + (f":{ds.port}" if ds.port else "")

                # Common properties
                if ds.engine == "mssql":
                    jdbc_prefix = "jdbc:sqlserver://"
                    resource_path = f";databaseName={ds.database}" if ds.database else ""
                    encrypt = "true" if ds.enable_ssl else "false"
                    trust_cert = "false" if ds.verify_ssl else "true"
                    resource_path += f";encrypt={encrypt};trustServerCertificate={trust_cert}"
                    connection_url = f"{jdbc_prefix}{host_port}{resource_path}"
                elif ds.engine == "oracle":
                    oracle_host_port = f"{ds.host}" + (f":{ds.port}" if ds.port else ":1521")
                    if ds.database:
                        if ds.database.startswith(":"):
                            connection_url = f"jdbc:oracle:thin:@{oracle_host_port}{ds.database}"
                        elif ds.database.startswith("/"):
                            connection_url = f"jdbc:oracle:thin:@//{oracle_host_port}{ds.database}"
                        else:
                            connection_url = f"jdbc:oracle:thin:@//{oracle_host_port}/{ds.database}"
                    else:
                        connection_url = f"jdbc:oracle:thin:@//{oracle_host_port}"
                else:
                    jdbc_prefix = f"jdbc:{ds.engine}://"
                    resource_path = f"/{ds.database}" if ds.database else ""
                    connection_url = f"{jdbc_prefix}{host_port}{resource_path}"

                if ds.engine in ("postgresql", "mysql", "mssql", "oracle"):
                    catalog["properties"]["connection-url"] = connection_url
                    if ds.login:
                        catalog["properties"]["connection-user"] = ds.login
                    if ds.password:
                        try:
                            decrypted = decrypt_password(ds.password)
                            catalog["properties"]["connection-password"] = decrypted
                        except Exception:
                            catalog["properties"]["connection-password"] = ds.password

                # Extend with additional driver parameters
                for param, pval in ds.parameters.items():
                    if param.startswith("trino."):
                        catalog["properties"][param.replace("trino.", "", 1)] = str(
                            pval
                        )
                    else:
                        catalog["properties"][param] = str(pval)

                catalogs.append(catalog)

        vars["catalogs"] = catalogs

        # 3. Resolve LDAP Configuration from Project
        if project.ldap_config_id:
            ldap_svc = await LdapConfigService.get_service(self.request, self.session)
            ldap_config = await ldap_svc.get(project.ldap_config_id)

            is_non_ssl = ldap_config.server_url.strip().lower().startswith("ldap://")
            ldap_props = {
                "ldap.url": ldap_config.server_url,
                "ldap.allow-insecure": (
                    "true" if (is_non_ssl or not ldap_config.verify_ssl) else "false"
                ),
            }

            if ldap_config.bind_dn:
                ldap_props["ldap.bind-dn"] = ldap_config.bind_dn
                if ldap_config.bind_password:
                    try:
                        ldap_props["ldap.bind-password"] = decrypt_password(
                            ldap_config.bind_password
                        )
                    except Exception:
                        ldap_props["ldap.bind-password"] = ldap_config.bind_password

                ldap_props["ldap.user-base-dn"] = ldap_config.user_search_base
                ldap_props["ldap.group-auth-pattern"] = (
                    ldap_config.user_search_filter.replace("{0}", "${USER}")
                )
            else:
                # Direct bind fallback
                # Trino direct bind usually expects a pattern that evaluates to the full DN
                # If we only have base and filter, we can try to guess or use a pattern if provided
                # For now we use the filter as the basis but Trino direct bind name is user-bind-pattern
                dn_pattern = f"{ldap_config.username_attr}=${{USER}},{ldap_config.user_search_base}"
                ldap_props["ldap.user-bind-pattern"] = dn_pattern

            vars["ldap"] = ldap_props

        vars["ranger_enabled"] = False

        # Resolve password authenticators list (LDAP first, then file/local)
        auth_files = []
        if vars.get("ldap"):
            auth_files.append("/etc/trino/ldap.properties")
        
        # Admin file authentication is always enabled
        auth_files.append("/etc/trino/file.properties")
        vars["file_auth_enabled"] = True
        
        admin_pass = ""
        if model.admin_password:
            try:
                admin_pass = decrypt_password(model.admin_password)
            except Exception:
                admin_pass = model.admin_password

        vars["admin_trino_password_hash"] = _deterministic_bcrypt_hash(
            model.name or "trino", admin_pass
        ) if admin_pass else ""



        if auth_files:
            vars["password_authenticator_config_files"] = ",".join(auth_files)

        # jwt_enabled should only be set if dex is enabled project wide.
        # For now, project-wide dex does not exist yet, so we disable it.
        vars["jwt_enabled"] = False

        vars["preferred_catalog"] = await self.get_preferred_catalog(model)

        # Resolve Access Control Rules (rules.json)
        rules = dict(model.rules) if model.rules else {}
        impersonation_rules = rules.get("impersonation", [])
        if not isinstance(impersonation_rules, list):
            impersonation_rules = [impersonation_rules]
        else:
            # Copy to avoid mutating the original dict/list in-place if it is stored in model
            impersonation_rules = list(impersonation_rules)

        # Normalize impersonation rules to snake_case (Trino FileBasedSystemAccessControl standard)
        normalized_impersonation_rules = []
        for rule in impersonation_rules:
            if isinstance(rule, dict):
                norm_rule = dict(rule)
                if "originalUser" in norm_rule and "original_user" not in norm_rule:
                    norm_rule["original_user"] = norm_rule.pop("originalUser")
                if "newUser" in norm_rule and "new_user" not in norm_rule:
                    norm_rule["new_user"] = norm_rule.pop("newUser")
                normalized_impersonation_rules.append(norm_rule)
            else:
                normalized_impersonation_rules.append(rule)
        impersonation_rules = normalized_impersonation_rules

        automated_rule = {
            "original_user": r"CN=.*\.svc\.cluster\.local",
            "new_user": ".*",
            "allow": True,
        }

        # Check if automated rule is already present in impersonation_rules
        is_already_present = any(
            isinstance(rule, dict)
            and rule.get("original_user") == automated_rule["original_user"]
            and rule.get("new_user") == automated_rule["new_user"]
            and rule.get("allow") == automated_rule["allow"]
            for rule in impersonation_rules
        )

        if not is_already_present:
            impersonation_rules.append(automated_rule)

        rules["impersonation"] = impersonation_rules
        vars["rules_json"] = json.dumps(rules, indent=2)

        return vars


    async def deploy(self, model: TrinoPlatform):
        """
        Deploys/upgrades the Trino service.
        """
        db_updated = False
        if not model.admin_password:
            model.admin_password = encrypt_password(generate_password())
            db_updated = True
        if not model.jks_password:
            model.jks_password = encrypt_password(generate_alphanumeric_secret(24))
            db_updated = True
        if db_updated:
            self.session.add(model)
            coro = self.session.flush()
            if asyncio.iscoroutine(coro):
                await coro

        await super().deploy(model)

    async def _run_metadata_sql(self, model: TrinoPlatform, sql: str) -> list[str]:
        """Execute a read-only Trino SQL statement inside the coordinator pod."""
        project = await self.get_project(model.project_id)
        if not project:
            raise RuntimeError(f"Project {model.project_id} not found for Trino cluster '{model.name}'.")
        k8s_cluster = await self.get_k8s_cluster(project.k8s_cluster_id)
        if not k8s_cluster:
            raise RuntimeError(f"Kubernetes cluster not found for Trino cluster '{model.name}'.")
        kubeconfig = decrypt_password(k8s_cluster.kubeconfig)
        namespace = project.namespace

        def _exec() -> list[str]:
            with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
                f.write(kubeconfig)
                kc_path = f.name
            try:
                api_client = config.new_client_from_config(config_file=kc_path)
                core_v1 = client.CoreV1Api(api_client)
                pods = core_v1.list_namespaced_pod(
                    namespace=namespace,
                    label_selector=f"app.kubernetes.io/instance={model.name},app.kubernetes.io/component=coordinator",
                )
                if not pods.items:
                    raise RuntimeError(f"No coordinator pod found for Trino cluster '{model.name}'.")
                pod_name = pods.items[0].metadata.name
                out = k8s_stream(
                    core_v1.connect_get_namespaced_pod_exec,
                    pod_name,
                    namespace,
                    container="trino-coordinator",
                    command=["trino", "--output-format", "TSV", "--execute", sql],
                    stderr=False,
                    stdin=False,
                    stdout=True,
                    tty=False,
                    _request_timeout=15,
                )
                return [line.strip() for line in (out or "").splitlines() if line.strip()]
            finally:
                if os.path.exists(kc_path):
                    os.unlink(kc_path)

        return await asyncio.to_thread(_exec)

    async def list_catalogs(self, model: TrinoPlatform) -> list[str]:
        """List non-system catalogs available on a Trino cluster."""
        lines = await self._run_metadata_sql(model, "SHOW CATALOGS")
        return sorted(c for c in lines if c.lower() != "system")

    async def list_schemas(self, model: TrinoPlatform, catalog: str) -> list[str]:
        """List non-system schemas inside a Trino catalog."""
        safe_cat = _validate_trino_identifier(catalog, "catalog name")
        lines = await self._run_metadata_sql(model, f'SHOW SCHEMAS FROM "{safe_cat}"')
        return sorted(s for s in lines if s.lower() != "information_schema")

    async def list_tables(
        self, model: TrinoPlatform, catalog: str, schema: str
    ) -> list[dict[str, str]]:
        """List tables inside a Trino schema."""
        safe_cat = _validate_trino_identifier(catalog, "catalog name")
        safe_schema = _validate_trino_identifier(schema, "schema name")
        lines = await self._run_metadata_sql(
            model, f'SHOW TABLES FROM "{safe_cat}"."{safe_schema}"'
        )
        return [{"name": t, "table_type": "BASE TABLE"} for t in sorted(lines)]

    async def list_columns(
        self, model: TrinoPlatform, catalog: str, schema: str, table: str
    ) -> list[dict[str, str]]:
        """List columns and data types for a Trino table."""
        safe_cat = _validate_trino_identifier(catalog, "catalog name")
        safe_schema = _validate_trino_identifier(schema, "schema name")
        safe_tbl = _validate_trino_identifier(table, "table name")
        lines = await self._run_metadata_sql(
            model, f'DESCRIBE "{safe_cat}"."{safe_schema}"."{safe_tbl}"'
        )
        cols: list[dict[str, str]] = []
        for line in lines:
            parts = line.split("\t")
            if parts and parts[0]:
                cols.append(
                    {
                        "name": parts[0].strip(),
                        "type": parts[1].strip() if len(parts) > 1 else "",
                    }
                )
        return cols

    async def overview_spec(self, model: TrinoPlatform) -> ServiceOverviewSpec:
        """Return Kubernetes resource discovery selectors for Trino overview."""
        service_names = (
            [f"{model.name}-lb"]
            if getattr(model, "enable_loadbalancer", False)
            else []
        )
        return ServiceOverviewSpec(
            pod_label_selectors=[f"app.kubernetes.io/instance={model.name}"],
            service_names=service_names,
            pvc_label_selectors=[f"app.kubernetes.io/instance={model.name}"],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )

# Register the poller class
from .poller import TrinoPoller
