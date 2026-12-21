# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import copy
import logging
from typing import Any
from fastapi import HTTPException
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import select

from citadel.celery_app import app as celery_app
from citadel.fw.model import ts_now
from citadel.fw.service import Service, before_delete
from citadel.platform_service.airflow.service import AirflowPlatformService
from citadel.platform_service.base import PlatformService
from citadel.platform_service.doris.service import DorisPlatformService
from citadel.platform_service.doris_disaggregated.service import (
    DorisDisaggregatedPlatformService,
)
from citadel.platform_service.foundationdb.service import FoundationDBPlatformService
from citadel.platform_service.hive_metastore.service import HiveMetastorePlatformService
from citadel.platform_service.kafka.service import KafkaPlatformService
from citadel.platform_service.nifi.service import NifiPlatformService
from citadel.platform_service.pgsql.service import PgSqlPlatformService
from citadel.platform_service.superset.service import SupersetPlatformService
from citadel.platform_service.trino.service import TrinoPlatformService
from citadel.service.fleet.blueprints import BLUEPRINT_CATALOG
from citadel.service.fleet.service import PLATFORM_REGISTRY
from citadel.service.git_repo.model import GitRepo
from . import permission
from .model import DataPlatform, build_initial_deploy_state

PLATFORM_KEY_MAP = {
    "hms": "hive_metastore",
}

PLATFORM_SERVICE_MAP: dict[str, type[PlatformService[Any]]] = {
    "pgsql": PgSqlPlatformService,
    "hive_metastore": HiveMetastorePlatformService,
    "trino": TrinoPlatformService,
    "superset": SupersetPlatformService,
    "doris": DorisPlatformService,
    "doris_disaggregated": DorisDisaggregatedPlatformService,
    "foundationdb": FoundationDBPlatformService,
    "kafka": KafkaPlatformService,
    "nifi": NifiPlatformService,
    "airflow": AirflowPlatformService,
}

_REGISTRY_BY_KEY = {
    PLATFORM_KEY_MAP.get(entry["key"], entry["key"]): entry
    for entry in PLATFORM_REGISTRY
}

_ENDPOINT_FIELDS = (
    "kafka_external_url",
    "query_uri",
)

_EXTERNAL_URL_FIELDS = (
    "superset_uri",
    "superset_uri_ipv6",
    "trino_uri",
    "fe_http_uri",
    "nifi_uri",
    "airflow_uri",
    "airflow_uri_ipv6",
    "app_uri",
)

_INTERNAL_ENDPOINT_FIELDS = (
    "hms_uri",
    "iceberg_uri",
    "kafka_url",
    "db_name",
    "db_user",
)

_LB_PORT_BY_SERVICE = {
    "pgsql": 5432,
    "doris": 9030,
    "doris_disaggregated": 9030,
}

logger = logging.getLogger(__name__)


class DataPlatformService(Service[DataPlatform]):
    """Service for managing deployed data platform suites."""

    permissions = permission

    @classmethod
    def model_class(cls) -> type[DataPlatform]:
        return DataPlatform

    @classmethod
    def service_path(cls) -> str:
        return "/data-platforms"

    @classmethod
    def internal_fields(cls) -> list[str]:
        """Mark deploy_state as internal so users cannot overwrite it via CRUD payloads."""
        return super().internal_fields() + ["deploy_state"]

    @classmethod
    def hidden_fields(cls) -> list[str]:
        """Hide deploy_state from DynamicForm schemas."""
        return super().hidden_fields() + ["deploy_state"]

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        """Return logical form fieldsets/tabs for Data Platform suite configuration."""
        return [
            {
                "id": "general",
                "label": "General",
                "description": "Suite identity, project assignment, and description.",
                "order": 0,
                "fields": ["project_id", "name", "title", "description"],
            },
            {
                "id": "blueprint",
                "label": "Blueprint & Sizing",
                "description": "Selected blueprint, resource sizing preset, and service components.",
                "order": 1,
                "fields": ["blueprint_id", "size_preset", "services"],
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Return UI widget metadata for DataPlatform fields."""
        return {
            "project_id": {
                "order": 1,
                "type": "relationship",
                "endpoint": "/projects",
                "label": "Project",
                "immutable": True,
            },
            "name": {
                "order": 2,
                "immutable": True,
            },
            "title": {
                "order": 3,
            },
            "blueprint_id": {
                "order": 4,
                "label": "Blueprint",
                "immutable": True,
            },
            "size_preset": {
                "order": 5,
                "label": "Size Preset",
                "immutable": True,
            },
            "description": {
                "order": 6,
                "type": "textarea",
                "column_span": 2,
            },
            "services": {
                "order": 7,
                "type": "data-platform-services",
                "label": "Provisioned Services",
                "column_span": 2,
                "immutable": True,
            },
        }

    async def get_status(self, model_id: int) -> dict[str, Any]:
        """Aggregate live health, state messages, and quick-access endpoints for all services in a DataPlatform."""
        suite = await self.get(model_id)
        if not suite:
            raise HTTPException(status_code=404, detail="Data platform not found")

        blueprint = BLUEPRINT_CATALOG.get(suite.blueprint_id)
        step_deps_map: dict[str, list[str]] = {}
        if blueprint:
            for step in blueprint.steps:
                deps: list[str] = []
                for dep_val in (step.fk_wiring or {}).values():
                    if isinstance(dep_val, list):
                        deps.extend(str(d) for d in dep_val if d)
                    elif dep_val:
                        deps.append(str(dep_val))
                step_deps_map[step.step_key] = list(dict.fromkeys(deps))

        services_status: list[dict[str, Any]] = []
        counts = {"online": 0, "pending": 0, "error": 0, "offline": 0}

        for entry in suite.services or []:
            svc_key = entry.get("service_key", "")
            svc_id = entry.get("id") or entry.get("service_id")
            step_key = entry.get("step_key")
            reg = _REGISTRY_BY_KEY.get(svc_key)

            status = "offline"
            active = False
            message = None
            endpoints: dict[str, Any] = {}
            internal_endpoints: dict[str, Any] = {}
            resources: dict[str, Any] = {}
            dags_config: dict[str, Any] | None = None
            external_url = None
            node_ports: list[Any] = []

            if reg and svc_id is not None:
                platform_model_cls = reg["model"]
                platform_model = await self.session.get(platform_model_cls, svc_id)
                if platform_model:
                    for res_field in (
                        "instances",
                        "replica_count",
                        "cpu_request",
                        "cpu_limit",
                        "mem_request",
                        "mem_limit",
                        "storage_size",
                        "fe_storage_size",
                        "be_storage_size",
                        "fe_cpu_request",
                        "fe_cpu_limit",
                        "fe_mem_request",
                        "fe_mem_limit",
                        "be_cpu_request",
                        "be_cpu_limit",
                        "be_mem_request",
                        "be_mem_limit",
                        "web_cpu_request",
                        "web_cpu_limit",
                        "web_mem_request",
                        "web_mem_limit",
                        "worker_cpu_request",
                        "worker_cpu_limit",
                        "worker_mem_request",
                        "worker_mem_limit",
                        "scheduler_cpu_request",
                        "scheduler_cpu_limit",
                        "scheduler_mem_request",
                        "scheduler_mem_limit",
                    ):
                        val = getattr(platform_model, res_field, None)
                        if val is not None:
                            resources[res_field] = val

                    if svc_key == "airflow":
                        repo_url = None
                        git_repo_id = getattr(platform_model, "git_repo_id", None)
                        if git_repo_id:
                            git_repo = await self.session.get(GitRepo, git_repo_id)
                            if git_repo:
                                repo_url = git_repo.url
                        dags_config = {
                            "enabled": bool(
                                getattr(platform_model, "dags_git_sync_enabled", False)
                            ),
                            "repo_url": repo_url,
                            "branch": getattr(platform_model, "dags_git_branch", "main"),
                            "subpath": getattr(platform_model, "dags_git_subpath", "dags"),
                        }

                state_model = reg["state_model"]
                stmt = (
                    select(state_model)
                    .where(state_model.platform_id == svc_id)
                    .order_by(state_model.id.desc())
                )
                state = (await self.session.exec(stmt)).first()
                if state:
                    status = state.status or "offline"
                    active = bool(state.active)
                    message = state.message
                    node_ports = list(getattr(state, "node_ports", None) or [])

                    for field in _ENDPOINT_FIELDS:
                        val = getattr(state, field, None)
                        if val:
                            endpoints[field] = val

                    for field in _INTERNAL_ENDPOINT_FIELDS:
                        val = getattr(state, field, None)
                        if val:
                            internal_endpoints[field] = val

                    extra_data = getattr(state, "extra_data", None) or {}
                    lb_ips = (
                        list(getattr(state, "load_balancer_ips", None) or [])
                        or list(extra_data.get("load_balancer_ips") or [])
                    )
                    if lb_ips and "load_balancer" not in endpoints:
                        lb_port = _LB_PORT_BY_SERVICE.get(svc_key)
                        if lb_port:
                            endpoints["load_balancer"] = ", ".join(
                                f"{ip}:{lb_port}" for ip in lb_ips
                            )

                    for url_field in _EXTERNAL_URL_FIELDS:
                        val = getattr(state, url_field, None)
                        if val:
                            external_url = val
                            break

            if status not in counts:
                counts["offline"] += 1
            else:
                counts[status] += 1

            services_status.append(
                {
                    "step_key": step_key,
                    "service_key": svc_key,
                    "label": entry.get("label"),
                    "id": svc_id,
                    "name": entry.get("name"),
                    "title": entry.get("title"),
                    "route": entry.get("route"),
                    "status": status,
                    "active": active,
                    "message": message,
                    "endpoints": endpoints,
                    "internal_endpoints": internal_endpoints,
                    "resources": resources,
                    "depends_on": step_deps_map.get(step_key or "", []),
                    "dags_config": dags_config,
                    "external_url": external_url,
                    "node_ports": node_ports,
                }
            )

        total = len(services_status)
        if counts["error"] > 0:
            health = "critical"
        elif total > 0 and counts["online"] == total:
            health = "healthy"
        elif counts["pending"] > 0 or counts["online"] > 0:
            health = "degraded"
        else:
            health = "offline"

        blueprint_info = (
            {
                "id": blueprint.id,
                "title": blueprint.title,
                "description": blueprint.description,
                "category": blueprint.category,
            }
            if blueprint
            else None
        )

        return {
            "id": suite.id,
            "name": suite.name,
            "title": suite.title,
            "project_id": suite.project_id,
            "blueprint_id": suite.blueprint_id,
            "blueprint": blueprint_info,
            "size_preset": suite.size_preset,
            "deploy_state": suite.deploy_state or {},
            "summary": {
                "total": total,
                "health": health,
                **counts,
            },
            "services": services_status,
        }

    async def refresh_all(self, model_id: int) -> dict[str, Any]:
        """Poll live status for all services linked to this DataPlatform and return updated _status."""
        suite = await self.get(model_id)
        if not suite:
            raise HTTPException(status_code=404, detail="Data platform not found")

        for entry in suite.services or []:
            svc_key = entry.get("service_key", "")
            svc_id = entry.get("id") or entry.get("service_id")
            service_cls = PLATFORM_SERVICE_MAP.get(svc_key)
            if not service_cls or svc_id is None:
                continue

            svc = service_cls(self.request, self.session)
            try:
                model = await svc.get(svc_id)
                if model:
                    await svc.poll_status(model)
            except Exception as exc:
                logger.warning(
                    "Failed to refresh %s(%s) for DataPlatform %s: %s",
                    svc_key,
                    svc_id,
                    model_id,
                    exc,
                )

        return await self.get_status(model_id)

    async def deploy_all(self, model_id: int) -> dict[str, Any]:
        """Initialize deploy_state and enqueue background dependency-ordered deployment."""
        suite = await self.get(model_id)
        if not suite:
            raise HTTPException(status_code=404, detail="Data platform not found")

        suite_id = suite.id
        deploy_state = build_initial_deploy_state(suite.services or [])
        suite.deploy_state = deploy_state
        self.session.add(suite)
        await self.session.flush()
        await self.session.commit()

        celery_app.send_task(
            "citadel.tasks.data_platform_tasks.deploy_data_platform_task",
            args=[suite_id],
        )
        return {"id": suite_id, "deploy_state": deploy_state}

    async def resume_deploy(self, model_id: int) -> dict[str, Any]:
        """Manually trigger recovery for an in_progress or failed DataPlatform deployment."""
        suite = await self.get(model_id)
        if not suite:
            raise HTTPException(status_code=404, detail="Data platform not found")

        status = (suite.deploy_state or {}).get("status")
        if status == "in_progress":
            celery_app.send_task(
                "citadel.tasks.data_platform_tasks.recover_stuck_data_platform_deploy_tasks",
                kwargs={"stale_seconds": 0},
            )
            return {"id": suite.id, "status": "recovery_queued"}

        if status not in ("error", "failed"):
            raise HTTPException(
                status_code=400,
                detail="Deployment is not currently in progress or failed",
            )

        now_iso = ts_now().isoformat()
        state = copy.deepcopy(suite.deploy_state or {})
        state["status"] = "in_progress"
        state["message"] = "Resuming deployment..."
        state["updated_at"] = now_iso
        state.pop("completed_at", None)
        for step_info in (state.get("steps") or {}).values():
            if isinstance(step_info, dict) and step_info.get("status") in (
                "failed",
                "error",
            ):
                step_info["status"] = "pending"
                step_info["message"] = "Queued for retry..."
                step_info["updated_at"] = now_iso

        suite_id = suite.id
        suite.deploy_state = state
        flag_modified(suite, "deploy_state")
        self.session.add(suite)
        await self.session.flush()
        await self.session.commit()

        celery_app.send_task(
            "citadel.tasks.data_platform_tasks.deploy_data_platform_task",
            args=[suite_id],
        )
        return {"id": suite_id, "status": "recovery_queued"}

    async def decommission_all(
        self, model_id: int, force: bool = False
    ) -> dict[str, Any]:
        """Trigger decommission for every service in reverse dependency order."""
        suite = await self.get(model_id)
        if not suite:
            raise HTTPException(status_code=404, detail="Data platform not found")

        decommissioned: list[dict[str, Any]] = []
        for entry in reversed(suite.services or []):
            svc_key = entry.get("service_key", "")
            svc_id = entry.get("id") or entry.get("service_id")
            svc_cls = PLATFORM_SERVICE_MAP.get(svc_key)
            if not svc_cls or svc_id is None:
                continue
            svc = svc_cls(self.request, self.session)
            try:
                model = await svc.get(svc_id)
            except HTTPException as exc:
                if exc.status_code == 404:
                    logger.info(
                        f"Skipping decommission for already deleted service {svc_key} ({svc_id})"
                    )
                    continue
                raise
            if not model:
                continue
            state = await svc.platform_state(model)
            if state is not None and not state.active:
                logger.info(
                    f"Skipping decommission for already decommissioned service {svc_key} ({model.name})"
                )
                continue
            try:
                await svc.decommission(model, force=force)
            except HTTPException as exc:
                if exc.status_code == 404:
                    logger.warning(
                        f"Skipping decommission for {svc_key} ({model.name}) due to missing dependency: {exc.detail}"
                    )
                    continue
                raise
            decommissioned.append(
                {"id": svc_id, "service_key": svc_key, "name": model.name}
            )

        return {"id": suite.id, "decommissioned": decommissioned}

    @before_delete()
    async def _delete_linked_services(self, model: DataPlatform):
        """Delete all linked platform services in reverse dependency order before deleting the DataPlatform."""
        for entry in reversed(model.services or []):
            svc_key = entry.get("service_key", "")
            svc_id = entry.get("id") or entry.get("service_id")
            svc_cls = PLATFORM_SERVICE_MAP.get(svc_key)
            if not svc_cls or svc_id is None:
                continue
            svc = svc_cls(self.request, self.session)
            try:
                linked = await svc.get(svc_id)
                if linked:
                    await svc.delete(svc_id)
            except HTTPException as exc:
                if exc.status_code == 404:
                    logger.info(
                        f"Skipping delete for already deleted service {svc_key} ({svc_id})"
                    )
                    continue
                raise
