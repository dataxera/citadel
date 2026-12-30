# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import os
import json
import logging
import asyncio
import tempfile
import secrets
from typing import Any, Optional
from citadel.platform_service.overview import ServiceOverviewSpec
from kubernetes import client, config

from citadel.platform_service.base import PlatformService
from citadel.platform_service.pgsql.service import PgSqlPlatformService
from citadel.service.ldap_config.service import LdapConfigService
from citadel.service.s3_storage.service import S3StorageService
from citadel.service.smtp_config.service import SmtpConfigService
from citadel.crypto import decrypt_password, encrypt_password, generate_fernet_key

from .model import AirflowPlatform, AirflowPlatformState

logger = logging.getLogger(__name__)


class AirflowPlatformService(PlatformService[AirflowPlatform]):
    template_directory: str = os.path.join(os.path.dirname(__file__), "templates")
    state_model: type[AirflowPlatformState] = AirflowPlatformState

    @classmethod
    def model_class(cls) -> type[AirflowPlatform]:
        return AirflowPlatform

    @classmethod
    def service_path(cls) -> str:
        return "/platform/airflow"

    @classmethod
    def internal_fields(cls) -> list[str]:
        return super().internal_fields() + [
            "admin_password",
            "fernet_key",
            "webserver_secret_key",
            "redis_password",
        ]

    @classmethod
    def redacted_fields(cls) -> list[str]:
        return ["admin_password", "fernet_key", "webserver_secret_key", "redis_password"]

    @classmethod
    def storage_size_fields(cls) -> list[str]:
        """Return storage size fields subject to non-shrinking validation."""
        return ["worker_storage_size"]

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for Airflow configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Cluster identity, project assignment, and general options.",
                "order": 0,
                "fields": ["project_id", "name", "title", "load_examples"],
            },
            {
                "id": "web_resources",
                "label": "Web Resources & Scaling",
                "description": "Web (API server) replicas, CPU/memory allocations, and Kubernetes placement.",
                "order": 1,
                "fields": [
                    "web_cluster_role",
                    "web_deployment_method",
                    "web_replicas",
                    "web_cpu_request",
                    "web_cpu_limit",
                    "web_mem_request",
                    "web_mem_limit",
                ],
            },
            {
                "id": "worker_resources",
                "label": "Worker Resources & Scaling",
                "description": "Celery worker replicas, CPU/memory allocations, storage, concurrency, and Kubernetes placement.",
                "order": 2,
                "fields": [
                    "worker_cluster_role",
                    "worker_deployment_method",
                    "worker_replicas",
                    "worker_cpu_request",
                    "worker_cpu_limit",
                    "worker_mem_request",
                    "worker_mem_limit",
                    "worker_storage_size",
                    "worker_concurrency",
                    "parallelism",
                ],
            },
            {
                "id": "scheduler_resources",
                "label": "Scheduler Resources",
                "description": "Scheduler CPU/memory allocations and Kubernetes placement.",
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
                "label": "Integrations & Storage",
                "description": "Metadata database and S3 remote logging configuration.",
                "order": 4,
                "fields": ["platform_pgsql_id", "s3_storage_id", "logs_s3_bucket"],
            },
            {
                "id": "dags",
                "label": "DAGs Git-Sync",
                "description": "Synchronize Airflow DAGs from a Git repository.",
                "order": 5,
                "fields": [
                    "dags_git_sync_enabled",
                    "git_repo_id",
                    "dags_git_branch",
                    "dags_git_subpath",
                ],
            },
            {
                "id": "access",
                "label": "Access & Roles",
                "description": "Map OIDC users or groups to Airflow roles.",
                "order": 6,
                "fields": ["auth_role_mapping"],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        return {
            **super().widgets(),
            **cls.placement_widgets("web", "Web", 27.5),
            **cls.placement_widgets("worker", "Worker", 10.5),
            **cls.placement_widgets("scheduler", "Scheduler", 37.5),
            "load_examples": {
                "order": 8.5,
                "label": "Load Examples",
                "type": "boolean",
            },
            "s3_storage_id": {
                "order": 9,
                "label": "S3 Storage (Remote Logging)",
                "type": "relationship",
                "endpoint": "/api/v1/s3_storages",
                "field": "id",
            },
            "logs_s3_bucket": {
                "order": 9.5,
                "label": "Logs S3 Bucket",
                "type": "string",
            },
            "platform_pgsql_id": {
                "order": 10,
                "label": "PostgreSQL Metadata DB",
                "type": "relationship",
                "endpoint": "/api/v1/platform/pgsql",
                "field": "id",
            },
            "dags_git_sync_enabled": {
                "order": 15,
                "label": "Enable Git-Sync for DAGs",
                "type": "boolean",
            },
            "git_repo_id": {
                "order": 16,
                "label": "DAGs Git Repository",
                "type": "relationship",
                "endpoint": "/api/v1/git_repos",
                "field": "id",
            },
            "dags_git_branch": {
                "order": 17,
                "label": "DAGs Git Branch",
                "type": "string",
            },
            "dags_git_subpath": {
                "order": 18,
                "label": "DAGs Git Subpath",
                "type": "string",
            },
            "worker_storage_size": {
                "order": 11,
                "label": "Worker Storage Size",
            },
            "web_replicas": {
                "order": 28,
                "type": "range",
                "min": 1,
                "max": 10,
                "step": 1,
                "label": "Web Replicas",
            },
            "worker_replicas": {
                "order": 29,
                "type": "range",
                "min": 1,
                "max": 20,
                "step": 1,
                "label": "Worker Replicas",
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
                "max": 64,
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
                "max": 64,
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
                "max": 32,
                "step": 1,
                "label": "Worker Concurrency",
            },
            "parallelism": {
                "order": 37.2,
                "type": "range",
                "min": 1,
                "max": 128,
                "step": 1,
                "label": "Cluster Parallelism",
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
                "max": 64,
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
                "roles": ["Admin", "User", "Op", "Viewer", "Public"],
                "entity_label": "Username",
            },
        }

    async def template_vars(self, model: AirflowPlatform) -> dict:
        vars = model.model_dump()
        self.populate_scheduling_vars(model, vars, pod_labels={"release": model.name})
        resolved_img, resolved_tag = await self.resolve_image(
            model, "airflow", "ghcr.io/kagesenshi/citadel/airflow:3.2.2-rev.5"
        )
        vars["image"] = f"{resolved_img}:{resolved_tag}"
        redis_img, redis_tag = await self.resolve_image(
            model, "airflow", "redis", "7.2-bookworm", image_key="redis"
        )
        vars["redis_image"] = redis_img
        vars["redis_image_tag"] = redis_tag
        statsd_img, statsd_tag = await self.resolve_image(
            model,
            "airflow",
            "quay.io/prometheus/statsd-exporter",
            "v0.30.0",
            image_key="statsd_exporter",
        )
        vars["statsd_image"] = statsd_img
        vars["statsd_image_tag"] = statsd_tag
        git_sync_img, git_sync_tag = await self.resolve_image(
            model,
            "airflow",
            "registry.k8s.io/git-sync/git-sync",
            "v4.4.2",
            image_key="git_sync",
        )
        vars["git_sync_image"] = git_sync_img
        vars["git_sync_image_tag"] = git_sync_tag
        chart_repo, chart_name, chart_version = await self.resolve_chart(
            model, "airflow", "main", "https://airflow.apache.org", "airflow", "1.22.0"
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
        vars["db_host"] = pgsql_state.extra_data.get("pgbouncer_host") if pgsql_state else None
        if vars["db_host"]:
            vars["db_port"] = 5432
        else:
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
        vars["smtp"] = self._build_smtp_vars(None)
        smtp_config_id = getattr(project, "smtp_config_id", None)
        if isinstance(smtp_config_id, int):
            smtp_svc = await SmtpConfigService.get_service(self.request, self.session)
            smtp_config = await smtp_svc.get(smtp_config_id)
            vars["smtp"] = self._build_smtp_vars(smtp_config)

        # 3. Handle custom image (handled above by resolve_image)

        # 4. Merge auth_role_mapping by lowercase username
        merged_mapping = {}
        for m in model.auth_role_mapping:
            entity = getattr(m, "entity", None) or (m.get("entity") if isinstance(m, dict) else None)
            role = getattr(m, "role", None) or (m.get("role") if isinstance(m, dict) else None)

            if not entity or not role:
                continue

            entity_key = entity.strip().lower()
            if not entity_key:
                continue

            if entity_key not in merged_mapping:
                merged_mapping[entity_key] = []
            if role not in merged_mapping[entity_key]:
                merged_mapping[entity_key].append(role)
        vars["auth_role_mapping"] = merged_mapping

        # 5. DAGs git-sync config
        vars["dags_git_sync_enabled"] = model.dags_git_sync_enabled
        vars["dags_git_branch"] = model.dags_git_branch
        vars["dags_git_subpath"] = model.dags_git_subpath
        vars["git_repo"] = None
        vars["ssh_key"] = None
        vars["dags_git_repo"] = ""

        if model.dags_git_sync_enabled and model.git_repo_id:
            from citadel.service.git_repo.service import GitRepoService
            git_repo_svc = await GitRepoService.get_service(self.request, self.session)
            git_repo = await git_repo_svc.get(model.git_repo_id)
            vars["dags_git_repo"] = git_repo.url

            git_repo_dict = git_repo.model_dump()
            if git_repo.password:
                try:
                    git_repo_dict["password"] = decrypt_password(git_repo.password)
                except Exception:
                    git_repo_dict["password"] = git_repo.password
            vars["git_repo"] = git_repo_dict

            if git_repo.ssh_key_id:
                from citadel.service.ssh_key.service import SSHKeyService
                ssh_key_svc = await SSHKeyService.get_service(self.request, self.session)
                ssh_key = await ssh_key_svc.get(git_repo.ssh_key_id)
                ssh_key_dict = ssh_key.model_dump()
                if ssh_key.private_key:
                    try:
                        ssh_key_dict["private_key"] = decrypt_password(ssh_key.private_key)
                    except Exception:
                        ssh_key_dict["private_key"] = ssh_key.private_key
                vars["ssh_key"] = ssh_key_dict

        # 7. Executor (always CeleryExecutor)
        vars["executor"] = "CeleryExecutor"

        # 8. Per-component scheduling / affinity
        self.populate_component_scheduling_vars(
            model,
            vars,
            [
                ("web", {"app.kubernetes.io/instance": model.name, "app.kubernetes.io/component": "web"}),
                ("worker", {"app.kubernetes.io/instance": model.name, "app.kubernetes.io/component": "worker"}),
                ("scheduler", {"app.kubernetes.io/instance": model.name, "app.kubernetes.io/component": "scheduler"}),
            ],
        )

        # 8. Redis (Celery broker) — value must be persisted via create/deploy
        if not vars.get("redis_password"):
            vars["redis_password"] = ""

        # 9. S3 Storage for remote logging
        s3_enabled = bool(model.s3_storage_id and model.logs_s3_bucket)
        vars["s3_enabled"] = s3_enabled
        vars["logs_s3_bucket"] = model.logs_s3_bucket
        if s3_enabled:
            s3_svc = S3StorageService(self.request, self.session)
            s3_storage = await s3_svc.get(model.s3_storage_id)
            vars["s3_region"] = s3_storage.region
            vars["s3_access_key"] = s3_storage.access_key
            if s3_storage.secret_key:
                try:
                    vars["s3_secret_key"] = decrypt_password(s3_storage.secret_key)
                except Exception:
                    vars["s3_secret_key"] = s3_storage.secret_key
            if s3_storage.endpoint_url:
                # Strip protocol from endpoint for S3 connection URI
                endpoint = s3_storage.endpoint_url
                for prefix in ["https://", "http://"]:
                    if endpoint.startswith(prefix):
                        endpoint = endpoint[len(prefix):]
                        break
                endpoint = endpoint.rstrip("/")
                vars["s3_endpoint"] = endpoint
                vars["s3_endpoint_url"] = s3_storage.endpoint_url
        return vars

    @staticmethod
    def _build_smtp_vars(smtp_config: Any) -> Optional[dict[str, Any]]:
        """Build template variables and Airflow connection JSON from an SmtpConfig model."""
        if not smtp_config:
            return None

        smtp_dict = smtp_config.model_dump()
        if smtp_config.password:
            try:
                smtp_dict["password"] = decrypt_password(smtp_config.password)
            except Exception:
                smtp_dict["password"] = smtp_config.password

        from_email = smtp_config.from_email
        if smtp_config.from_name:
            from_email = f"{smtp_config.from_name} <{smtp_config.from_email}>"
        smtp_dict["formatted_from_email"] = from_email

        encryption = (smtp_config.encryption or "starttls").lower()
        smtp_dict["starttls"] = encryption == "starttls"
        smtp_dict["ssl"] = encryption == "tls"
        smtp_dict["ssl_context"] = "default" if smtp_config.verify_ssl else "none"

        conn_payload: dict[str, Any] = {
            "conn_type": "smtp",
            "host": smtp_config.host,
            "port": smtp_config.port,
            "extra": {
                "from_email": from_email,
                "disable_tls": encryption != "starttls",
                "disable_ssl": encryption != "tls",
                "ssl_context": smtp_dict["ssl_context"],
            },
        }
        if smtp_config.username:
            conn_payload["login"] = smtp_config.username
        if smtp_dict.get("password"):
            conn_payload["password"] = smtp_dict["password"]
        smtp_dict["conn_json"] = json.dumps(conn_payload)
        return smtp_dict

    async def deploy(self, model: AirflowPlatform):
        """used to deploy/upgrade the service"""
        # Generate missing internal secrets for legacy records and persist them
        updated = False
        if not model.admin_password:
            model.admin_password = encrypt_password(secrets.token_urlsafe(16))
            updated = True
        if not model.fernet_key:
            model.fernet_key = encrypt_password(generate_fernet_key())
            updated = True
        if not model.webserver_secret_key:
            model.webserver_secret_key = encrypt_password(secrets.token_urlsafe(32))
            updated = True
        if not model.redis_password:
            model.redis_password = encrypt_password(secrets.token_urlsafe(16))
            updated = True
        if updated:
            self.session.add(model)
            coro = self.session.flush()
            if asyncio.iscoroutine(coro):
                await coro
        await super().deploy(model)

    async def overview_spec(self, model: AirflowPlatform) -> ServiceOverviewSpec:
        """Return Helm release selectors for Airflow overview."""
        return ServiceOverviewSpec(
            pod_label_selectors=[
                f"release={model.name}",
                f"app.kubernetes.io/instance={model.name}",
            ],
            service_label_selectors=[f"release={model.name}"],
            pvc_label_selectors=[
                f"release={model.name}",
                f"app.kubernetes.io/instance={model.name}",
            ],
            discover_from_argocd=True,
            alert_match_names=[model.name],
        )

router = AirflowPlatformService.router()

# Register the poller class
from .poller import AirflowPoller
