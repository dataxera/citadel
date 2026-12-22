# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import re
from typing import Any, Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.celery_app import app as celery_app
from citadel.config import settings
from citadel.fw.auth.service import get_current_user
from citadel.fw.permission import has_permission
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
from citadel.service.data_platform.model import (
    DataPlatform,
    build_initial_deploy_state,
)
from citadel.service.fleet.blueprints import BLUEPRINT_CATALOG, BlueprintDefinition
from citadel.service.git_repo.model import GitRepo
from citadel.service.name_tracker.model import NameTracker
from citadel.service.project.model import Project
from citadel.service.s3_storage.model import S3Storage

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

NAME_PREFIX_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,11}$")

ALLOWED_OVERRIDE_FIELDS: set[str] = {
    "instances",
    "replica_count",
    "storage_size",
    "cpu_request",
    "cpu_limit",
    "mem_request",
    "mem_limit",
    "fe_replicas",
    "be_replicas",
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
    "ms_replicas",
    "ms_cpu_request",
    "ms_cpu_limit",
    "ms_mem_request",
    "ms_mem_limit",
    "cluster_controller_count",
    "controller_cpu_request",
    "controller_cpu_limit",
    "controller_mem_request",
    "controller_mem_limit",
    "log_count",
    "log_cpu_request",
    "log_cpu_limit",
    "log_mem_request",
    "log_mem_limit",
    "log_storage_size",
    "storage_count",
    "storage_cpu_request",
    "storage_cpu_limit",
    "storage_mem_request",
    "storage_mem_limit",
    "stateless_count",
    "stateless_cpu_request",
    "stateless_cpu_limit",
    "stateless_mem_request",
    "stateless_mem_limit",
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
    "web_replicas",
    "worker_replicas",
    "worker_storage_size",
}


class BlueprintProvisionRequest(BaseModel):
    """Request payload for one-off blueprint provisioning."""

    blueprint_id: str
    project_id: int
    name_prefix: str = "starter"
    size_preset: Literal["dev", "standard"] = "dev"
    deploy_immediately: bool = True
    s3_storage_id: int | None = None
    s3_location: str | None = None
    git_repo_id: int | None = None
    dags_git_branch: str | None = None
    dags_git_subpath: str | None = None
    step_overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @field_validator("name_prefix")
    @classmethod
    def validate_name_prefix(cls, v: str) -> str:
        """Ensure name_prefix is a valid Kubernetes-safe lowercase prefix."""
        cleaned = v.strip().lower()
        if not NAME_PREFIX_PATTERN.match(cleaned):
            raise ValueError(
                "name_prefix must be 1-12 lowercase alphanumeric characters or hyphens, starting with a letter or digit"
            )
        return cleaned


def _is_blueprint_enabled(blueprint: BlueprintDefinition) -> bool:
    """Return whether all services required by a blueprint are enabled by feature flags."""
    for step in blueprint.steps:
        if (
            step.service_key in ("foundationdb", "doris_disaggregated")
            and not settings.enable_doris_disaggregated
        ):
            return False
    return True


def list_blueprints() -> list[dict[str, Any]]:
    """Return all enabled starter blueprints from the catalog as serialized dictionaries."""
    return [
        bp.model_dump()
        for bp in BLUEPRINT_CATALOG.values()
        if _is_blueprint_enabled(bp)
    ]


def _resolve_fk_wiring(
    fk_wiring: dict[str, str | list[str]], created_ids: dict[str, int]
) -> dict[str, Any]:
    """Resolve declarative upstream step keys into concrete database foreign key IDs."""
    resolved: dict[str, Any] = {}
    for field_name, target in fk_wiring.items():
        if isinstance(target, list):
            resolved[field_name] = [created_ids[key] for key in target]
        else:
            resolved[field_name] = created_ids[target]
    return resolved


async def provision_blueprint(
    request: Request,
    session: AsyncSession,
    payload: BlueprintProvisionRequest,
) -> dict[str, Any]:
    """Provision and optionally deploy all services in a blueprint atomically in dependency order."""
    blueprint: BlueprintDefinition | None = BLUEPRINT_CATALOG.get(payload.blueprint_id)
    if not blueprint:
        raise HTTPException(
            status_code=404, detail=f"Blueprint '{payload.blueprint_id}' not found"
        )
    if not _is_blueprint_enabled(blueprint):
        raise HTTPException(
            status_code=403,
            detail=f"Blueprint '{payload.blueprint_id}' is disabled by feature flags",
        )

    project = await session.get(Project, payload.project_id)
    if not project:
        raise HTTPException(
            status_code=404, detail=f"Project {payload.project_id} not found"
        )

    if blueprint.requires_s3_storage:
        if payload.s3_storage_id is None:
            raise HTTPException(
                status_code=422,
                detail="An S3 storage connection is required for this blueprint",
            )
        s3_storage = await session.get(S3Storage, payload.s3_storage_id)
        if not s3_storage:
            raise HTTPException(
                status_code=404,
                detail=f"S3 storage {payload.s3_storage_id} not found",
            )

    requires_s3_location = any(
        s.service_key == "doris_disaggregated" for s in blueprint.steps
    )
    if requires_s3_location:
        loc = (payload.s3_location or "").strip()
        if not loc.startswith("s3://") or loc == "s3://" or not loc[5:].split("/", 1)[0]:
            raise HTTPException(
                status_code=422,
                detail="A valid S3 location URI (e.g. s3://bucket/prefix) is required for disaggregated Doris blueprints",
            )

    if blueprint.requires_git_repo:
        if payload.git_repo_id is None:
            raise HTTPException(
                status_code=422,
                detail="A Git repository connection is required for this blueprint",
            )
        git_repo = await session.get(GitRepo, payload.git_repo_id)
        if not git_repo:
            raise HTTPException(
                status_code=404,
                detail=f"Git repository {payload.git_repo_id} not found",
            )

    user = await get_current_user(request, session) if settings.enable_auth else None

    # Validate RBAC permissions for every service in the blueprint before creating any records
    for step in blueprint.steps:
        service_cls = PLATFORM_SERVICE_MAP.get(step.service_key)
        if not service_cls:
            raise HTTPException(
                status_code=500,
                detail=f"Unsupported blueprint service '{step.service_key}'",
            )
        if settings.enable_auth and user and not user.is_superadmin:
            if not await has_permission(
                request,
                service_cls.get_permission("create"),
                context=project,
                user=user,
                session=session,
            ):
                raise HTTPException(
                    status_code=403,
                    detail=f"Missing create permission for {step.label}",
                )
            if payload.deploy_immediately and not await has_permission(
                request,
                service_cls.get_permission("execute"),
                context=project,
                user=user,
                session=session,
            ):
                raise HTTPException(
                    status_code=403,
                    detail=f"Missing deploy permission for {step.label}",
                )

    created_ids: dict[str, int] = {}
    provisioned_services: list[dict[str, Any]] = []

    # Pre-check NameTracker and X.509 64-byte CN FQDN length for all generated service names
    namespace = (project.k8s_namespace or project.name).strip()
    candidate_names = [f"{payload.name_prefix}{step.name_suffix}" for step in blueprint.steps]
    for candidate_name in candidate_names:
        fqdn = f"{candidate_name}.{namespace}.svc.cluster.local"
        if len(candidate_name) > 32 or len(fqdn) > 64:
            max_prefix_len = max(
                1,
                min(32, 64 - len(f".{namespace}.svc.cluster.local"))
                - max(len(s.name_suffix) for s in blueprint.steps),
            )
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Generated service name '{candidate_name}' is too long for namespace "
                    f"'{namespace}' (FQDN exceeds 64 characters; max name_prefix length is "
                    f"{max_prefix_len} for this project)."
                ),
            )
    existing_name = (
        await session.exec(
            select(NameTracker).where(NameTracker.name.in_(candidate_names))
        )
    ).first()
    if existing_name:
        raise HTTPException(
            status_code=409,
            detail=f"Name '{existing_name.name}' is already in use. Please choose a different Resource Name Prefix.",
        )

    for step in blueprint.steps:
        service_cls = PLATFORM_SERVICE_MAP[step.service_key]
        svc = service_cls(request, session)
        # Ensure services are always bound to payload.project_id, never overridden by a stale X-Project-ID header
        svc.get_project_id = lambda pid=payload.project_id: pid
        model_cls = service_cls.model_class()

        step_data: dict[str, Any] = {
            "project_id": payload.project_id,
            "name": f"{payload.name_prefix}{step.name_suffix}",
            "title": f"{payload.name_prefix.upper()} {step.title_suffix}",
        }
        step_data.update(step.presets.get(payload.size_preset, {}))
        raw_overrides = payload.step_overrides.get(step.step_key, {})
        for field_key, field_val in raw_overrides.items():
            if field_key in ALLOWED_OVERRIDE_FIELDS and field_val is not None:
                step_data[field_key] = field_val
        step_data.update(_resolve_fk_wiring(step.fk_wiring, created_ids))
        if (
            blueprint.requires_s3_storage
            and step.service_key == "hive_metastore"
            and payload.s3_storage_id is not None
        ):
            step_data["s3_storage_id"] = payload.s3_storage_id
        if step.service_key == "doris_disaggregated":
            if payload.s3_storage_id is not None:
                step_data["s3_storage_id"] = payload.s3_storage_id
            if payload.s3_location is not None and payload.s3_location.strip():
                step_data["s3_location"] = payload.s3_location.strip()
        if (
            blueprint.requires_git_repo
            and step.service_key == "airflow"
            and payload.git_repo_id is not None
        ):
            step_data["dags_git_sync_enabled"] = True
            step_data["git_repo_id"] = payload.git_repo_id
            if payload.dags_git_branch is not None and payload.dags_git_branch.strip():
                step_data["dags_git_branch"] = payload.dags_git_branch.strip()
            if payload.dags_git_subpath is not None:
                step_data["dags_git_subpath"] = payload.dags_git_subpath.strip()

        model_instance = model_cls(**step_data)
        created = await svc.create(model_instance)
        created_ids[step.step_key] = created.id

        provisioned_services.append(
            {
                "step_key": step.step_key,
                "service_key": step.service_key,
                "label": step.label,
                "id": created.id,
                "name": created.name,
                "title": created.title,
                "route": f"{step.route_prefix}/{created.id}",
                "deployed": False,
            }
        )

    deploy_state = (
        build_initial_deploy_state(provisioned_services)
        if payload.deploy_immediately
        else {}
    )

    data_platform = DataPlatform(
        name=payload.name_prefix,
        title=f"{payload.name_prefix.upper()} ({blueprint.title})",
        project_id=payload.project_id,
        blueprint_id=blueprint.id,
        size_preset=payload.size_preset,
        description=blueprint.description,
        services=provisioned_services,
        deploy_state=deploy_state,
    )
    session.add(data_platform)
    await session.flush()
    await session.refresh(data_platform)
    dp_id = data_platform.id

    if payload.deploy_immediately:
        celery_app.send_task(
            "citadel.tasks.data_platform_tasks.deploy_data_platform_task",
            args=[dp_id],
            countdown=1,
        )

    return {
        "blueprint_id": blueprint.id,
        "project_id": payload.project_id,
        "size_preset": payload.size_preset,
        "data_platform_id": dp_id,
        "data_platform_route": f"/data-platforms/{dp_id}",
        "deploy_state": deploy_state,
        "services": provisioned_services,
    }
