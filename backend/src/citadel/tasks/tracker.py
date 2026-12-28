# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from copy import deepcopy
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import JSON, Column, DateTime, and_, column, or_, table
from sqlmodel import Field, SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.fw.model import get_session, ts_now

_PGSQL_PLATFORM_TABLE = table(
    "dxc_pgsql_platform",
    column("id"),
    column("name"),
    column("title"),
    column("project_id"),
)
_KAFKA_PLATFORM_TABLE = table(
    "dxc_kafka_platform",
    column("id"),
    column("name"),
    column("title"),
    column("project_id"),
)
_PROJECT_TABLE = table(
    "dxc_project",
    column("id"),
    column("name"),
    column("title"),
    column("k8s_cluster_id"),
)
_K8S_CLUSTER_TABLE = table(
    "dxc_k8s_cluster",
    column("id"),
    column("name"),
    column("title"),
)


class BackgroundTaskRun(SQLModel, table=True):
    """Unified historical tracker for multi-step background tasks."""

    __tablename__ = "dxc_background_task_run"

    id: Optional[int] = Field(default=None, primary_key=True)
    task_type: str = Field(index=True)
    resource_type: str = Field(index=True)
    resource_id: int = Field(index=True)
    related_resource_type: Optional[str] = Field(default=None, index=True)
    related_resource_id: Optional[int] = Field(default=None, index=True)
    resource_name: Optional[str] = Field(default=None)
    operation: str = Field(default="run")
    status: str = Field(default="in_progress", index=True)
    error: Optional[str] = Field(default=None)
    steps: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    context: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    triggered_by: Optional[str] = Field(default=None)
    started_at: datetime = Field(
        default_factory=ts_now, sa_column=Column(DateTime(timezone=True))
    )
    updated_at: datetime = Field(
        default_factory=ts_now, sa_column=Column(DateTime(timezone=True))
    )
    completed_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )


def normalize_tasks_dict_to_steps(tasks: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Convert a dict-keyed sync_state['tasks'] map into a normalized step list."""
    if not isinstance(tasks, dict):
        return []
    normalized: list[dict[str, Any]] = []
    for key, entry in tasks.items():
        if not isinstance(entry, dict):
            continue
        normalized.append(
            {
                "key": key,
                "label": entry.get("label") or key.replace("_", " ").title(),
                "status": entry.get("status") or "pending",
                "message": entry.get("error") or entry.get("message") or "",
                "attempts": entry.get("attempts", 0),
                "updated_at": entry.get("updated_at"),
            }
        )
    return normalized


async def create_task_run(
    session: AsyncSession,
    *,
    task_type: str,
    resource_type: str,
    resource_id: int,
    related_resource_type: str | None = None,
    related_resource_id: int | None = None,
    resource_name: str | None = None,
    operation: str = "run",
    steps: list[dict[str, Any]] | None = None,
    tasks_dict: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
    triggered_by: str | None = None,
) -> BackgroundTaskRun:
    """Create and flush a new BackgroundTaskRun record."""
    resolved_steps = (
        deepcopy(steps)
        if steps is not None
        else normalize_tasks_dict_to_steps(tasks_dict)
    )
    run = BackgroundTaskRun(
        task_type=task_type,
        resource_type=resource_type,
        resource_id=resource_id,
        related_resource_type=related_resource_type,
        related_resource_id=related_resource_id,
        resource_name=resource_name,
        operation=operation,
        status="in_progress",
        steps=resolved_steps,
        context=deepcopy(context or {}),
        triggered_by=triggered_by,
    )
    session.add(run)
    await session.flush()
    return run


async def sync_task_run(
    session: AsyncSession,
    run_id: int | None,
    *,
    status: str | None = None,
    steps: list[dict[str, Any]] | None = None,
    tasks_dict: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
    error: str | None = None,
    completed_at: str | datetime | None = None,
) -> None:
    """Synchronize persisted workflow progress into the corresponding BackgroundTaskRun row."""
    if run_id is None:
        return
    run = await session.get(BackgroundTaskRun, run_id)
    if not run:
        return

    if status is not None:
        run.status = status
    if error is not None or status in ("completed", "in_progress"):
        run.error = error
    if steps is not None:
        run.steps = deepcopy(steps)
    elif tasks_dict is not None:
        run.steps = normalize_tasks_dict_to_steps(tasks_dict)
    if context is not None:
        run.context = deepcopy(context)

    run.updated_at = ts_now()
    if completed_at is not None:
        if isinstance(completed_at, datetime):
            run.completed_at = completed_at
        else:
            try:
                run.completed_at = datetime.fromisoformat(
                    str(completed_at).replace("Z", "+00:00")
                )
            except ValueError:
                run.completed_at = ts_now()
    elif run.status in ("completed", "error", "failed") and run.completed_at is None:
        run.completed_at = ts_now()
    elif run.status == "in_progress":
        run.completed_at = None


def serialize_task_run(run: BackgroundTaskRun) -> dict[str, Any]:
    """Serialize a BackgroundTaskRun model into a JSON-friendly dictionary."""
    return {
        "id": run.id,
        "task_type": run.task_type,
        "resource_type": run.resource_type,
        "resource_id": run.resource_id,
        "related_resource_type": run.related_resource_type,
        "related_resource_id": run.related_resource_id,
        "resource_name": run.resource_name,
        "operation": run.operation,
        "status": run.status,
        "error": run.error,
        "steps": run.steps or [],
        "context": run.context or {},
        "triggered_by": run.triggered_by,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "updated_at": run.updated_at.isoformat() if run.updated_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
    }


async def list_task_runs(
    session: AsyncSession,
    *,
    task_type: str | None = None,
    resource_type: str | None = None,
    resource_id: int | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Query historical BackgroundTaskRun records with optional filters."""
    stmt = select(BackgroundTaskRun)
    if task_type:
        stmt = stmt.where(BackgroundTaskRun.task_type == task_type)
    if status:
        stmt = stmt.where(BackgroundTaskRun.status == status)
    if resource_type and resource_id is not None:
        stmt = stmt.where(
            or_(
                and_(
                    BackgroundTaskRun.resource_type == resource_type,
                    BackgroundTaskRun.resource_id == resource_id,
                ),
                and_(
                    BackgroundTaskRun.related_resource_type == resource_type,
                    BackgroundTaskRun.related_resource_id == resource_id,
                ),
            )
        )
    elif resource_type:
        stmt = stmt.where(
            or_(
                BackgroundTaskRun.resource_type == resource_type,
                BackgroundTaskRun.related_resource_type == resource_type,
            )
        )
    elif resource_id is not None:
        stmt = stmt.where(
            or_(
                BackgroundTaskRun.resource_id == resource_id,
                BackgroundTaskRun.related_resource_id == resource_id,
            )
        )

    stmt = stmt.order_by(BackgroundTaskRun.started_at.desc()).limit(
        max(1, min(limit, 200))
    )
    runs = (await session.exec(stmt)).all()
    items = [serialize_task_run(r) for r in runs]
    await _enrich_pgsql_failover_names(session, items)
    await _enrich_kafka_failover_names(session, items)
    return items


async def _enrich_kafka_failover_names(
    session: AsyncSession, items: list[dict[str, Any]]
) -> None:
    """Backfill source/target cluster, project, and k8s metadata on kafka_failover runs."""
    missing_kafka_ids: set[int] = set()
    for item in items:
        if item.get("task_type") != "kafka_failover":
            continue
        ctx = item.get("context") or {}
        source_id = ctx.get("source_id") or item.get("related_resource_id")
        if source_id and not ctx.get("source_cluster"):
            missing_kafka_ids.add(int(source_id))
        if item.get("resource_id") and not ctx.get("target_cluster"):
            missing_kafka_ids.add(int(item["resource_id"]))

    kafka_map: dict[int, tuple[str, str | None, int | None]] = {}
    project_map: dict[int, tuple[str, str | None, int | None]] = {}
    k8s_map: dict[int, tuple[str, str | None]] = {}

    if missing_kafka_ids:
        kafka_rows = (
            await session.exec(
                select(
                    _KAFKA_PLATFORM_TABLE.c.id,
                    _KAFKA_PLATFORM_TABLE.c.name,
                    _KAFKA_PLATFORM_TABLE.c.title,
                    _KAFKA_PLATFORM_TABLE.c.project_id,
                ).where(_KAFKA_PLATFORM_TABLE.c.id.in_(missing_kafka_ids))
            )
        ).all()
        kafka_map = {row[0]: (row[1], row[2], row[3]) for row in kafka_rows}

        project_ids = {row[3] for row in kafka_rows if row[3] is not None}
        if project_ids:
            project_rows = (
                await session.exec(
                    select(
                        _PROJECT_TABLE.c.id,
                        _PROJECT_TABLE.c.name,
                        _PROJECT_TABLE.c.title,
                        _PROJECT_TABLE.c.k8s_cluster_id,
                    ).where(_PROJECT_TABLE.c.id.in_(project_ids))
                )
            ).all()
            project_map = {row[0]: (row[1], row[2], row[3]) for row in project_rows}

            k8s_ids = {row[3] for row in project_rows if row[3] is not None}
            if k8s_ids:
                k8s_rows = (
                    await session.exec(
                        select(
                            _K8S_CLUSTER_TABLE.c.id,
                            _K8S_CLUSTER_TABLE.c.name,
                            _K8S_CLUSTER_TABLE.c.title,
                        ).where(_K8S_CLUSTER_TABLE.c.id.in_(k8s_ids))
                    )
                ).all()
                k8s_map = {row[0]: (row[1], row[2]) for row in k8s_rows}

    def _build_meta(cluster_id: int | None) -> dict[str, Any] | None:
        if cluster_id is None or cluster_id not in kafka_map:
            return None
        name, title, project_id = kafka_map[cluster_id]
        proj = project_map.get(project_id) if project_id is not None else None
        k8s_id = proj[2] if proj else None
        k8s = k8s_map.get(k8s_id) if k8s_id is not None else None
        return {
            "id": cluster_id,
            "name": name,
            "title": title,
            "project_id": project_id,
            "project_name": proj[0] if proj else None,
            "project_title": proj[1] if proj else None,
            "k8s_cluster_id": k8s_id,
            "k8s_cluster_name": k8s[0] if k8s else None,
            "k8s_cluster_title": k8s[1] if k8s else None,
        }

    for item in items:
        if item.get("task_type") != "kafka_failover":
            continue
        ctx = dict(item.get("context") or {})
        source_id = ctx.get("source_id") or item.get("related_resource_id")
        if source_id and not ctx.get("source_cluster"):
            meta = _build_meta(int(source_id))
            if meta:
                ctx["source_cluster"] = meta
                ctx.setdefault("source_name", meta["name"])
        if item.get("resource_id") and not ctx.get("target_cluster"):
            meta = _build_meta(int(item["resource_id"]))
            if meta:
                ctx["target_cluster"] = meta
                ctx.setdefault("target_name", meta["name"])
        if not ctx.get("target_name") and item.get("resource_name"):
            ctx["target_name"] = item["resource_name"]
        item["context"] = ctx


async def _enrich_pgsql_failover_names(
    session: AsyncSession, items: list[dict[str, Any]]
) -> None:
    """Backfill source/target cluster, project, and k8s metadata on pgsql_failover runs."""
    missing_pgsql_ids: set[int] = set()
    for item in items:
        if item.get("task_type") != "pgsql_failover":
            continue
        ctx = item.get("context") or {}
        source_id = ctx.get("source_id") or item.get("related_resource_id")
        if source_id and not ctx.get("source_cluster"):
            missing_pgsql_ids.add(int(source_id))
        if item.get("resource_id") and not ctx.get("target_cluster"):
            missing_pgsql_ids.add(int(item["resource_id"]))

    pgsql_map: dict[int, tuple[str, str | None, int | None]] = {}
    project_map: dict[int, tuple[str, str | None, int | None]] = {}
    k8s_map: dict[int, tuple[str, str | None]] = {}

    if missing_pgsql_ids:
        pgsql_rows = (
            await session.exec(
                select(
                    _PGSQL_PLATFORM_TABLE.c.id,
                    _PGSQL_PLATFORM_TABLE.c.name,
                    _PGSQL_PLATFORM_TABLE.c.title,
                    _PGSQL_PLATFORM_TABLE.c.project_id,
                ).where(_PGSQL_PLATFORM_TABLE.c.id.in_(missing_pgsql_ids))
            )
        ).all()
        pgsql_map = {row[0]: (row[1], row[2], row[3]) for row in pgsql_rows}

        project_ids = {row[3] for row in pgsql_rows if row[3] is not None}
        if project_ids:
            project_rows = (
                await session.exec(
                    select(
                        _PROJECT_TABLE.c.id,
                        _PROJECT_TABLE.c.name,
                        _PROJECT_TABLE.c.title,
                        _PROJECT_TABLE.c.k8s_cluster_id,
                    ).where(_PROJECT_TABLE.c.id.in_(project_ids))
                )
            ).all()
            project_map = {row[0]: (row[1], row[2], row[3]) for row in project_rows}

            k8s_ids = {row[3] for row in project_rows if row[3] is not None}
            if k8s_ids:
                k8s_rows = (
                    await session.exec(
                        select(
                            _K8S_CLUSTER_TABLE.c.id,
                            _K8S_CLUSTER_TABLE.c.name,
                            _K8S_CLUSTER_TABLE.c.title,
                        ).where(_K8S_CLUSTER_TABLE.c.id.in_(k8s_ids))
                    )
                ).all()
                k8s_map = {row[0]: (row[1], row[2]) for row in k8s_rows}

    def _build_meta(cluster_id: int | None) -> dict[str, Any] | None:
        if cluster_id is None or cluster_id not in pgsql_map:
            return None
        name, title, project_id = pgsql_map[cluster_id]
        proj = project_map.get(project_id) if project_id is not None else None
        k8s_id = proj[2] if proj else None
        k8s = k8s_map.get(k8s_id) if k8s_id is not None else None
        return {
            "id": cluster_id,
            "name": name,
            "title": title,
            "project_id": project_id,
            "project_name": proj[0] if proj else None,
            "project_title": proj[1] if proj else None,
            "k8s_cluster_id": k8s_id,
            "k8s_cluster_name": k8s[0] if k8s else None,
            "k8s_cluster_title": k8s[1] if k8s else None,
        }

    for item in items:
        if item.get("task_type") != "pgsql_failover":
            continue
        ctx = dict(item.get("context") or {})
        source_id = ctx.get("source_id") or item.get("related_resource_id")
        if source_id and not ctx.get("source_cluster"):
            meta = _build_meta(int(source_id))
            if meta:
                ctx["source_cluster"] = meta
                ctx.setdefault("source_name", meta["name"])
        if item.get("resource_id") and not ctx.get("target_cluster"):
            meta = _build_meta(int(item["resource_id"]))
            if meta:
                ctx["target_cluster"] = meta
                ctx.setdefault("target_name", meta["name"])
        if not ctx.get("target_name") and item.get("resource_name"):
            ctx["target_name"] = item["resource_name"]
        item["context"] = ctx


router = APIRouter(prefix="/background-task-runs", tags=["background-task-runs"])


@router.get("")
async def get_background_task_runs(
    task_type: Optional[str] = Query(default=None),
    resource_type: Optional[str] = Query(default=None),
    resource_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
):
    """List historical multi-step background task runs."""
    data = await list_task_runs(
        session,
        task_type=task_type,
        resource_type=resource_type,
        resource_id=resource_id,
        status=status,
        limit=limit,
    )
    return {"data": data}


@router.get("/{run_id}")
async def get_background_task_run(
    run_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Fetch a single BackgroundTaskRun record by ID."""
    run = await session.get(BackgroundTaskRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Background task run not found")
    return {"data": serialize_task_run(run)}
