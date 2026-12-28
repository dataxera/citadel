# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from citadel.fw.permission import require

from .service import KafkaPlatformService


class CreateKafkaReplicaPayload(BaseModel):
    """Request body for creating a Kafka DR replica cluster."""

    target_name: str
    target_title: Optional[str] = None
    target_project_id: Optional[int] = None
    replication_policy: str = "identity"
    replica_source_bootstrap: Optional[str] = None
    topics_pattern: Optional[str] = None
    topics_exclude_pattern: Optional[str] = None
    groups_pattern: Optional[str] = None
    groups_exclude_pattern: Optional[str] = None
    sync_group_offsets: bool = True
    mm2_replicas: int = 1
    replica_count: Optional[int] = None
    storage_size: Optional[str] = None
    deploy: bool = True


class PromoteKafkaReplicaPayload(BaseModel):
    """Request body for promoting a Kafka DR replica cluster."""

    reconfigure_source_as_replica: bool = True


@KafkaPlatformService.model_view(
    "POST",
    "/_create-replica",
    dependencies=[require(KafkaPlatformService.get_permission("create"))],
)
async def create_kafka_replica(
    id: int,
    payload: CreateKafkaReplicaPayload,
    svc: KafkaPlatformService = Depends(KafkaPlatformService.get_service),
):
    """Provision a new Kafka DR replica tracking this primary cluster."""
    source_model = await svc.get(id)
    try:
        created = await svc.create_replica(
            source_model,
            target_name=payload.target_name,
            target_title=payload.target_title,
            target_project_id=payload.target_project_id,
            replication_policy=payload.replication_policy,
            replica_source_bootstrap=payload.replica_source_bootstrap,
            topics_pattern=payload.topics_pattern,
            topics_exclude_pattern=payload.topics_exclude_pattern,
            groups_pattern=payload.groups_pattern,
            groups_exclude_pattern=payload.groups_exclude_pattern,
            sync_group_offsets=payload.sync_group_offsets,
            mm2_replicas=payload.mm2_replicas,
            replica_count=payload.replica_count,
            storage_size=payload.storage_size,
            deploy=payload.deploy,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(created)}


@KafkaPlatformService.model_view(
    "POST",
    "/_promote",
    dependencies=[require(KafkaPlatformService.get_permission("execute"))],
)
async def promote_kafka_replica(
    id: int,
    payload: Optional[PromoteKafkaReplicaPayload] = None,
    svc: KafkaPlatformService = Depends(KafkaPlatformService.get_service),
):
    """Enqueue multi-step background promotion of a Kafka DR replica."""
    model = await svc.get(id)
    reconfigure = (
        payload.reconfigure_source_as_replica if payload is not None else True
    )
    try:
        dr_state = await svc.start_promote(
            model, reconfigure_source_as_replica=reconfigure
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(model), "dr_state": dr_state}


@KafkaPlatformService.model_view(
    "POST",
    "/_dr-resume",
    dependencies=[require(KafkaPlatformService.get_permission("execute"))],
)
async def resume_kafka_dr_workflow(
    id: int,
    svc: KafkaPlatformService = Depends(KafkaPlatformService.get_service),
):
    """Resume an interrupted or failed Kafka DR promote workflow."""
    model = await svc.get(id)
    try:
        dr_state = await svc.resume_dr(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"data": await svc.post_process_model(model), "dr_state": dr_state}


@KafkaPlatformService.model_view(
    "GET",
    "/_replication-status",
    dependencies=[require(KafkaPlatformService.get_permission("view"))],
)
async def get_kafka_replication_status(
    id: int,
    svc: KafkaPlatformService = Depends(KafkaPlatformService.get_service),
):
    """Get live MirrorMaker 2 DR replication status for a Kafka replica cluster."""
    model = await svc.get(id)
    try:
        data = await svc.get_replication_status(model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"data": data}
