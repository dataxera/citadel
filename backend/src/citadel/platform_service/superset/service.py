# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import os
import logging
import asyncio
import tempfile
import base64
from email.utils import formataddr
from typing import Any, Optional
from citadel.platform_service.overview import ServiceOverviewSpec
from kubernetes import client, config
from pydantic import ValidationError
from sqlalchemy.engine import URL

from citadel.fw.exc import FieldValidationError
from citadel.platform_service.base import PlatformService
from citadel.platform_service.pgsql.service import PgSqlPlatformService
from citadel.service.ldap_config.service import LdapConfigService
from citadel.service.smtp_config.service import SmtpConfigService
from citadel.datasource_service import DatabaseSourceService
from citadel.platform_service.trino.service import TrinoPlatformService
from citadel.platform_service.doris.service import DorisPlatformService
from citadel.platform_service.doris_disaggregated.service import (
    DorisDisaggregatedPlatformService,
)
from citadel.crypto import decrypt_password

from .model import SupersetPlatform, SupersetPlatformState

logger = logging.getLogger(__name__)


class SupersetPlatformService(PlatformService[SupersetPlatform]):
    template_directory: str = os.path.join(os.path.dirname(__file__), "templates")
    state_model: type[SupersetPlatformState] = SupersetPlatformState

    @classmethod
    def model_class(cls) -> type[SupersetPlatform]:
        return SupersetPlatform

    @classmethod
    def service_path(cls) -> str:
        return "/platform/superset"

    @classmethod
    def internal_fields(cls) -> list[str]:
        return super().internal_fields() + ["admin_password", "superset_secret_key"]

    @classmethod
    def redacted_fields(cls) -> list[str]:
        return ["admin_password", "superset_secret_key"]

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for Superset configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Instance identity, project assignment, and feature toggles.",
                "order": 0,
                "fields": [
                    "project_id",
                    "name",
                    "title",
                    "sqllab_enabled",
                    "load_examples",
                ],
            },
            {
                "id": "web_resources",
                "label": "Web Resources",
                "description": "Superset web server CPU/memory allocations and Kubernetes placement.",
                "order": 1,
                "fields": [
                    "web_cluster_role",
                    "web_deployment_method",
                    "web_cpu_request",
                    "web_cpu_limit",
                    "web_mem_request",
                    "web_mem_limit",
                ],
            },
            {
                "id": "worker_resources",
                "label": "Worker Resources",
                "description": "Celery worker CPU/memory allocations, concurrency limits, and Kubernetes placement.",
                "order": 2,
                "fields": [
                    "worker_cluster_role",
                    "worker_deployment_method",
                    "worker_cpu_request",
                    "worker_cpu_limit",
                    "worker_mem_request",
                    "worker_mem_limit",
                    "worker_concurrency",
                    "worker_max_tasks_per_child",
                ],
            },
            {
                "id": "scheduler_resources",
                "label": "Scheduler Resources",
                "description": "Celery beat scheduler CPU/memory allocations and Kubernetes placement.",
                "order": 3,
                "fields": [
                    "scheduler_cluster_role",
                    "scheduler_deployment_method",
                    "scheduler_cpu_request",
                    "scheduler_cpu_limit",
                    "scheduler_mem_request",
                    "scheduler_mem_limit",
                ],
            },
            {
                "id": "integrations",
                "label": "Data Sources & Platforms",
                "description": "Metadata database and connected analytical engines.",
                "order": 4,
                "fields": [
                    "platform_pgsql_id",
                    "database_source_ids",
                    "trino_ids",
                    "doris_ids",
                    "doris_disaggregated_ids",
                ],
            },
            {
                "id": "access",
                "label": "Access & Roles",
                "description": "Map OIDC users or groups to Superset roles.",
                "order": 5,
                "fields": ["auth_role_mapping"],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        return {
            **super().widgets(),
            **cls.placement_widgets("web", "Web", 29.5),
            **cls.placement_widgets("worker", "Worker", 33.5),
            **cls.placement_widgets("scheduler", "Scheduler", 37.5),
            "override_image": {
                "order": 6,
                "label": "Override Image",
                "type": "boolean",
            },
            "platform_pgsql_id": {
                "order": 10,
                "label": "PostgreSQL Metadata DB",
                "type": "relationship",
                "endpoint": "/api/v1/platform/pgsql",
                "field": "id",
            },
            "database_source_ids": {
                "order": 20,
                "label": "Database Sources",
                "type": "relationship",
                "endpoint": "/api/v1/database-sources",
                "field": "id",
                "multiselect": True,
            },
            "trino_ids": {
                "order": 21,
                "label": "Trino Platforms",
                "type": "relationship",
                "endpoint": "/api/v1/platform/trino",
                "field": "id",
                "multiselect": True,
            },
            "doris_ids": {
                "order": 22,
                "label": "Doris Platforms",
                "type": "relationship",
                "endpoint": "/api/v1/platform/doris",
                "field": "id",
                "multiselect": True,
            },
            "doris_disaggregated_ids": {
                "order": 23,
                "label": "Doris (Disaggregated) Platforms",
                "type": "relationship",
                "endpoint": "/api/v1/platform/doris-disaggregated",
                "field": "id",
                "multiselect": True,
            },
            "web_cpu_request": {
                "order": 30,
                "type": "range",
                "min": 0.1,
                "max": 8,
                "step": 0.1,
                "label": "Web CPU Request",
            },
            "web_cpu_limit": {
                "order": 31,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
                "label": "Web CPU Limit",
            },
            "web_mem_request": {
                "order": 32,
                "type": "range",
                "min": 0.5,
                "max": 32,
                "step": 0.5,
                "label": "Web Memory Request (Gi)",
            },
            "web_mem_limit": {
                "order": 33,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "Web Memory Limit (Gi)",
            },
            "worker_cpu_request": {
                "order": 34,
                "type": "range",
                "min": 0.1,
                "max": 8,
                "step": 0.1,
                "label": "Worker CPU Request",
            },
            "worker_cpu_limit": {
                "order": 35,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
                "label": "Worker CPU Limit",
            },
            "worker_mem_request": {
                "order": 36,
                "type": "range",
                "min": 0.5,
                "max": 32,
                "step": 0.5,
                "label": "Worker Memory Request (Gi)",
            },
            "worker_mem_limit": {
                "order": 37,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "Worker Memory Limit (Gi)",
            },
            "worker_concurrency": {
                "order": 37.1,
                "type": "range",
                "min": 1,
                "max": 16,
                "step": 1,
                "label": "Worker Concurrency",
            },
            "worker_max_tasks_per_child": {
                "order": 37.2,
                "type": "range",
                "min": 10,
                "max": 1000,
                "step": 10,
                "label": "Max Tasks Per Worker Child",
            },
            "scheduler_cpu_request": {
                "order": 38,
                "type": "range",
                "min": 0.1,
                "max": 8,
                "step": 0.1,
                "label": "Scheduler CPU Request",
            },
            "scheduler_cpu_limit": {
                "order": 39,
                "type": "range",
                "min": 0.1,
                "max": 16,
                "step": 0.1,
                "label": "Scheduler CPU Limit",
            },
            "scheduler_mem_request": {
                "order": 40,
                "type": "range",
                "min": 0.5,
                "max": 32,
                "step": 0.5,
                "label": "Scheduler Memory Request (Gi)",
            },
            "scheduler_mem_limit": {
                "order": 41,
                "type": "range",
                "min": 0.5,
                "max": 64,
                "step": 0.5,
                "label": "Scheduler Memory Limit (Gi)",
            },
            "auth_role_mapping": {
                "order": 25,
                "label": "Auth Role Mapping",
                "type": "auth-role-mapping",
                "roles": ["Admin", "Alpha", "Gamma", "sql_lab", "Public"],
                "entity_label": "Username",
            },
            "sqllab_enabled": {
                "order": 27,
                "label": "Enable SQL Lab",
                "type": "boolean",
            },
            "load_examples": {
                "order": 28,
                "label": "Load Examples",
                "type": "boolean",
            },
        }

    async def template_vars(self, model: SupersetPlatform) -> dict:
        vars = model.model_dump()
        self.populate_component_scheduling_vars(
            model,
            vars,
            [
                ("web", {"release": model.name, "app": "superset"}),
                ("worker", {"release": model.name, "app": "superset-worker"}),
                ("scheduler", {"release": model.name, "app": "superset-celerybeat"}),
            ],
        )
        resolved_img, resolved_tag = await self.resolve_image(
            model, "superset", "ghcr.io/kagesenshi/citadel/superset:6.1.0-rev.1"
        )
        vars["image"] = f"{resolved_img}:{resolved_tag}"
        redis_img, redis_tag = await self.resolve_image(
            model, "superset", "bitnamilegacy/redis", "7.0.10-debian-11-r4", image_key="redis"
        )
        vars["redis_image"] = redis_img
        vars["redis_image_tag"] = redis_tag
        init_img, init_tag = await self.resolve_image(
            model, "superset", "apache/superset", "dockerize", image_key="init"
        )
        vars["init_image"] = init_img
        vars["init_image_tag"] = init_tag
        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model, "superset", "main", "https://apache.github.io/superset", "superset", "0.15.0"
        )
        vars["chart_repo"] = chart_repo
        vars["chart_name"] = chart_name
        vars["chart_version"] = chart_version
        vars["override_image"] = True
        vars["namespace"] = await self._resolve_namespace(model)
        project = await self.project(model)
        vars["ingress_domain"] = project.ingress_domain
        vars["project_name"] = project.name

        # 0. Decrypt internal secrets
        for field in self.redacted_fields():
            val = getattr(model, field, None)
            if val:
                try:
                    vars[field] = decrypt_password(val)
                except Exception:
                    vars[field] = val

        # 1. Resolve PostgreSQL
        pgsql_svc = await PgSqlPlatformService.get_service(self.request, self.session)
        pgsql_model = await pgsql_svc.get(model.platform_pgsql_id)
        pgsql_state = await pgsql_svc.platform_state(pgsql_model)

        if not getattr(self, "_decommissioning", False) and (not pgsql_state or not pgsql_state.active):
            raise ValueError(f"Selected PostgreSQL {pgsql_model.name} is not active")

        # 1.1 Determine Host and Port
        # Prefer pgbouncer if host is available in extra_data
        vars["db_host"] = pgsql_state.extra_data.get("pgbouncer_host") if pgsql_state else None
        if vars["db_host"]:
            vars["db_port"] = 5432  # Default pgbouncer port in our templates
        else:
            # Fallback to direct cluster service
            pgsql_ns = await pgsql_svc._resolve_namespace(pgsql_model)
            vars["db_host"] = f"{pgsql_model.name}-rw.{pgsql_ns}.svc.cluster.local"
            vars["db_port"] = 5432

        # 1.2 Credentials
        vars["db_user"] = (pgsql_state.db_user or "app") if pgsql_state else "app"
        vars["db_name"] = (pgsql_state.db_name or "app") if pgsql_state else "app"

        db_pass_enc = (pgsql_state.db_pass or "") if pgsql_state else ""
        if db_pass_enc:
            try:
                vars["db_pass"] = decrypt_password(db_pass_enc)
            except Exception:
                vars["db_pass"] = db_pass_enc
        else:
            vars["db_pass"] = ""

        # 2. Resolve LDAP from Project
        project = await self.project(model)
        if project.ldap_config_id:
            ldap_svc = await LdapConfigService.get_service(self.request, self.session)
            ldap_config = await ldap_svc.get(project.ldap_config_id)
            vars["ldap"] = ldap_config.model_dump()
            if ldap_config.bind_password:
                try:
                    vars["ldap"]["bind_password"] = decrypt_password(
                        ldap_config.bind_password
                    )
                except Exception:
                    vars["ldap"]["bind_password"] = ldap_config.bind_password

        # 2.1 Resolve SMTP from Project
        smtp_config_id = getattr(project, "smtp_config_id", None)
        if smtp_config_id and "mock" not in str(type(smtp_config_id)).lower():
            smtp_svc = await SmtpConfigService.get_service(self.request, self.session)
            smtp_config = await smtp_svc.get(smtp_config_id)
            if smtp_config:
                smtp_vars = smtp_config.model_dump()
                if smtp_config.password:
                    try:
                        smtp_vars["password"] = decrypt_password(smtp_config.password)
                    except Exception:
                        smtp_vars["password"] = smtp_config.password
                from_name = (smtp_config.from_name or "").strip()
                if from_name:
                    smtp_vars["mail_from"] = formataddr((from_name, smtp_config.from_email))
                else:
                    smtp_vars["mail_from"] = smtp_config.from_email
                vars["smtp"] = smtp_vars

        # 3. Resolve Data Sources
        datasources = []
        if model.database_source_ids:
            ds_svc = await DatabaseSourceService.get_service(self.request, self.session)
            for ds_id in model.database_source_ids:
                ds = await ds_svc.get(ds_id)
                engine = ds.engine
                if engine == "postgresql":
                    engine = "postgresql+psycopg2"
                elif engine in ("mysql", "mariadb"):
                    engine = "mysql+pymysql"
                elif engine == "mssql":
                    engine = "mssql+pymssql"
                elif engine == "oracle":
                    engine = "oracle+oracledb"
                url_kwargs = {
                    "drivername": engine,
                    "username": ds.login,
                    "password": decrypt_password(ds.password) if ds.password else None,
                    "host": ds.host,
                    "port": ds.port,
                    "database": ds.database,
                }
                url_kwargs = {k: v for k, v in url_kwargs.items() if v is not None}
                sqlalchemy_uri = URL.create(**url_kwargs).render_as_string(hide_password=False)
                datasources.append(
                    {
                        "database_name": ds.name,
                        "sqlalchemy_uri": sqlalchemy_uri,
                        "expose_in_sqllab": model.sqllab_enabled,
                    }
                )

        if model.trino_ids:
            trino_svc = await TrinoPlatformService.get_service(
                self.request, self.session
            )
            for trino_id in model.trino_ids:
                trino_model = await trino_svc.get(trino_id)
                trino_state = await trino_svc.platform_state(trino_model)
                if trino_state and trino_state.active:
                    # Use internal URI for Superset -> Trino communication
                    trino_namespace = await trino_svc._resolve_namespace(trino_model)
                    sqlalchemy_uri = f"trino://admin@{trino_model.name}.{trino_namespace}.svc.cluster.local:8443/"
                    extra_dict = {
                        "metadata_params": {},
                        "engine_params": {
                            "connect_args": {
                                "http_scheme": "https",
                                "verify": "/etc/ssl/certs/citadel-ca.crt"
                            }
                        },
                        "allow_multi_catalog": True
                    }
                    encrypted_extra_dict = {
                        "auth_method": "certificate",
                        "auth_params": {
                            "cert": "/etc/superset/trino-certs/tls.crt",
                            "key": "/etc/superset/trino-certs/tls.key"
                        }
                    }
                    datasources.append(
                        {
                            "database_name": trino_model.name,
                            "sqlalchemy_uri": sqlalchemy_uri,
                            "expose_in_sqllab": model.sqllab_enabled,
                            "impersonate_user": True,
                            "extra": extra_dict,
                            "encrypted_extra": encrypted_extra_dict,
                            "is_trino": True,
                        }
                    )

        if model.doris_ids:
            doris_svc = await DorisPlatformService.get_service(
                self.request, self.session
            )
            for doris_id in model.doris_ids:
                doris_model = await doris_svc.get(doris_id)
                doris_state = await doris_svc.platform_state(doris_model)
                if doris_state and doris_state.active:
                    doris_namespace = await doris_svc._resolve_namespace(doris_model)
                    admin_pass = doris_model.admin_password
                    if admin_pass:
                        try:
                            admin_pass = decrypt_password(admin_pass)
                        except Exception:
                            admin_pass = doris_model.admin_password
                    else:
                        admin_pass = None

                    url_kwargs = {
                        "drivername": "mysql+pymysql",
                        "username": "root",
                        "password": admin_pass,
                        "host": f"{DorisPlatformService.fe_service_name(doris_model)}.{doris_namespace}.svc.cluster.local",
                        "port": 9030,
                        "database": "",
                    }
                    url_kwargs = {k: v for k, v in url_kwargs.items() if v is not None}
                    sqlalchemy_uri = URL.create(**url_kwargs).render_as_string(hide_password=False)
                    datasources.append(
                        {
                            "database_name": doris_model.name,
                            "sqlalchemy_uri": sqlalchemy_uri,
                            "expose_in_sqllab": model.sqllab_enabled,
                        }
                    )

        if model.doris_disaggregated_ids:
            doris_disagg_svc = await DorisDisaggregatedPlatformService.get_service(
                self.request, self.session
            )
            for doris_id in model.doris_disaggregated_ids:
                doris_model = await doris_disagg_svc.get(doris_id)
                doris_state = await doris_disagg_svc.platform_state(doris_model)
                if doris_state and doris_state.active:
                    doris_namespace = await doris_disagg_svc._resolve_namespace(
                        doris_model
                    )
                    admin_pass = doris_model.admin_password
                    if admin_pass:
                        try:
                            admin_pass = decrypt_password(admin_pass)
                        except Exception:
                            admin_pass = doris_model.admin_password
                    else:
                        admin_pass = None

                    url_kwargs = {
                        "drivername": "mysql+pymysql",
                        "username": "root",
                        "password": admin_pass,
                        "host": f"{DorisDisaggregatedPlatformService.fe_service_name(doris_model)}.{doris_namespace}.svc.cluster.local",
                        "port": 9030,
                        "database": "",
                    }
                    url_kwargs = {k: v for k, v in url_kwargs.items() if v is not None}
                    sqlalchemy_uri = URL.create(**url_kwargs).render_as_string(
                        hide_password=False
                    )
                    datasources.append(
                        {
                            "database_name": doris_model.name,
                            "sqlalchemy_uri": sqlalchemy_uri,
                            "expose_in_sqllab": model.sqllab_enabled,
                        }
                    )

        vars["datasources"] = datasources

        # 4. Handle custom image (handled above by resolve_image)

        # 5. Merge auth_role_mapping by lowercase username
        merged_mapping = {}
        for m in model.auth_role_mapping:
            # Handle both object and dict for resilience
            entity = getattr(m, "entity", None) or (m.get("entity") if isinstance(m, dict) else None)
            role = getattr(m, "role", None) or (m.get("role") if isinstance(m, dict) else None)

            if not entity or not role:
                continue

            entity_key = entity.strip().lower()
            if not entity_key:
                continue

            if role == "sql_lab" and not model.sqllab_enabled:
                continue

            if entity_key not in merged_mapping:
                merged_mapping[entity_key] = []
            if role not in merged_mapping[entity_key]:
                merged_mapping[entity_key].append(role)
        vars["auth_role_mapping"] = merged_mapping

        return vars

    async def overview_spec(self, model: SupersetPlatform) -> ServiceOverviewSpec:
        """Return Helm release selectors for Superset overview."""
        return ServiceOverviewSpec(
            pod_label_selectors=[
                f"app.kubernetes.io/instance={model.name}",
                f"release={model.name}",
            ],
            service_label_selectors=[
                f"release={model.name}",
                f"app.kubernetes.io/instance={model.name}",
            ],
            pvc_label_selectors=[
                f"release={model.name}",
                f"app.kubernetes.io/instance={model.name}",
            ],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )

# Register the poller class
from .poller import SupersetPoller
