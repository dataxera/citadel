# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import re
import time
from typing import Optional

import redis.asyncio as aioredis
from fastapi import HTTPException
from kubernetes import client as k8s_client
from kubernetes import config as k8s_config
from kubernetes.client.exceptions import ApiException
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.config import get_current_version, logger, settings
from citadel.fw.model import ts_now
from .model import SystemUpdateRecord

UPGRADE_LOCK_KEY = "citadel:system_update:upgrade_lock"
UPGRADE_LOCK_TTL_SECONDS = 900  # 15 minutes


def get_deployment_mode() -> str:
    """Return 'helm' if running in-cluster with Helm release metadata, else 'standalone'."""
    if not (settings.helm_release_name and settings.helm_namespace):
        return "standalone"
    try:
        k8s_config.load_incluster_config()
        return "helm"
    except Exception:
        return "standalone"


async def _acquire_upgrade_lock() -> bool:
    """Acquire a distributed Redis lock to prevent concurrent upgrade jobs."""
    try:
        client = aioredis.from_url(settings.celery_broker_url, decode_responses=True)
        try:
            return bool(
                await client.set(
                    UPGRADE_LOCK_KEY, "1", ex=UPGRADE_LOCK_TTL_SECONDS, nx=True
                )
            )
        finally:
            await client.aclose()
    except Exception as exc:
        logger.warning(f"Failed to acquire Redis upgrade lock: {exc}")
        return True


async def _release_upgrade_lock() -> None:
    """Release the distributed Redis upgrade lock."""
    try:
        client = aioredis.from_url(settings.celery_broker_url, decode_responses=True)
        try:
            await client.delete(UPGRADE_LOCK_KEY)
        finally:
            await client.aclose()
    except Exception as exc:
        logger.warning(f"Failed to release Redis upgrade lock: {exc}")


def _sanitize_k8s_name(value: str) -> str:
    """Sanitize a version string for use in a Kubernetes Job name."""
    cleaned = re.sub(r"[^a-z0-9-]+", "-", value.lower()).strip("-")
    return cleaned[:32] or "release"


def _build_helm_upgrade_command(
    release_name: str, namespace: str, target_version: str
) -> list[str]:
    """Build the shell command executed inside the detached Helm upgrade Job."""
    insecure_flag = (
        " --insecure-skip-tls-verify" if settings.update_oci_insecure else ""
    )
    cmd = (
        f'helm upgrade "{release_name}" "{settings.update_chart_oci}" '
        f'--namespace "{namespace}" '
        f'--version "{target_version}" '
        f"--reuse-values "
        f'--set image.tag="{target_version}"'
        f"{insecure_flag} "
        f"--wait --timeout 10m"
    )
    return ["sh", "-c", cmd]


async def launch_helm_upgrade_job(
    session: AsyncSession,
    *,
    target_version: str,
    triggered_by: str,
) -> SystemUpdateRecord:
    """Spawn a detached Kubernetes Job to run `helm upgrade --reuse-values`."""
    if get_deployment_mode() != "helm":
        raise HTTPException(
            status_code=400,
            detail="In-cluster upgrade is only available when deployed via Helm on Kubernetes.",
        )

    acquired = await _acquire_upgrade_lock()
    if not acquired:
        raise HTTPException(
            status_code=409,
            detail="An upgrade is already in progress.",
        )

    release_name = settings.helm_release_name
    namespace = settings.helm_namespace
    current_version = get_current_version()
    sanitized_target = _sanitize_k8s_name(target_version.lstrip("v"))
    job_name = f"citadel-upgrade-{sanitized_target}-{int(time.time())}"

    try:
        k8s_config.load_incluster_config()
        batch_api = k8s_client.BatchV1Api()

        existing_jobs = batch_api.list_namespaced_job(
            namespace=namespace,
            label_selector="app.kubernetes.io/component=citadel-upgrader",
        )
        for job in existing_jobs.items:
            if (job.status.active or 0) > 0:
                await _release_upgrade_lock()
                raise HTTPException(
                    status_code=409,
                    detail=f"Upgrade job {job.metadata.name} is already active.",
                )

        job_manifest = k8s_client.V1Job(
            api_version="batch/v1",
            kind="Job",
            metadata=k8s_client.V1ObjectMeta(
                name=job_name,
                namespace=namespace,
                labels={
                    "app.kubernetes.io/name": "citadel",
                    "app.kubernetes.io/instance": release_name,
                    "app.kubernetes.io/component": "citadel-upgrader",
                },
            ),
            spec=k8s_client.V1JobSpec(
                backoff_limit=0,
                ttl_seconds_after_finished=86400,
                template=k8s_client.V1PodTemplateSpec(
                    metadata=k8s_client.V1ObjectMeta(
                        labels={
                            "app.kubernetes.io/name": "citadel",
                            "app.kubernetes.io/instance": release_name,
                            "app.kubernetes.io/component": "citadel-upgrader",
                        }
                    ),
                    spec=k8s_client.V1PodSpec(
                        restart_policy="Never",
                        service_account_name=settings.service_account or "default",
                        containers=[
                            k8s_client.V1Container(
                                name="helm-upgrader",
                                image=f"{settings.image_repository}:{current_version}",
                                image_pull_policy="IfNotPresent",
                                command=None,
                                args=_build_helm_upgrade_command(
                                    release_name=release_name,
                                    namespace=namespace,
                                    target_version=target_version.lstrip("v"),
                                ),
                            )
                        ],
                    ),
                ),
            ),
        )

        batch_api.create_namespaced_job(namespace=namespace, body=job_manifest)
    except HTTPException:
        raise
    except Exception as exc:
        await _release_upgrade_lock()
        logger.exception("Failed to create detached Helm upgrade Job:")
        raise HTTPException(
            status_code=500, detail=f"Failed to launch upgrade job: {exc}"
        )

    record = SystemUpdateRecord(
        from_version=current_version,
        target_version=target_version.lstrip("v"),
        status="running",
        job_name=job_name,
        namespace=namespace,
        triggered_by=triggered_by,
        message=f"Detached Helm upgrade job '{job_name}' launched.",
    )
    session.add(record)
    await session.flush()
    await session.refresh(record)
    return record


async def reconcile_running_upgrades(session: AsyncSession) -> None:
    """Sync any 'running' SystemUpdateRecord rows with Kubernetes Job status."""
    stmt = select(SystemUpdateRecord).where(SystemUpdateRecord.status == "running")
    running_records = (await session.exec(stmt)).all()
    if not running_records:
        return

    try:
        k8s_config.load_incluster_config()
        batch_api = k8s_client.BatchV1Api()
    except Exception:
        return

    for record in running_records:
        if not record.job_name or not record.namespace:
            continue
        try:
            job = batch_api.read_namespaced_job(
                name=record.job_name, namespace=record.namespace
            )
            if (job.status.succeeded or 0) > 0:
                record.status = "succeeded"
                record.completed_at = ts_now()
                record.message = f"Upgraded cleanly to {record.target_version}."
                session.add(record)
                await _release_upgrade_lock()
            elif (job.status.failed or 0) > 0:
                record.status = "failed"
                record.completed_at = ts_now()
                record.message = "Helm upgrade job failed. Inspect job logs for details."
                session.add(record)
                await _release_upgrade_lock()
        except ApiException as exc:
            if exc.status == 404:
                record.status = "failed"
                record.completed_at = ts_now()
                record.message = "Upgrade job no longer exists in cluster."
                session.add(record)
                await _release_upgrade_lock()
        except Exception as exc:
            logger.debug(f"Could not reconcile job {record.job_name}: {exc}")


def get_upgrade_job_logs(job_name: str, namespace: Optional[str] = None) -> str:
    """Fetch logs from the pod created by a detached upgrade Job."""
    target_ns = namespace or settings.helm_namespace
    if not target_ns:
        raise HTTPException(
            status_code=400, detail="Helm namespace is not configured."
        )
    try:
        k8s_config.load_incluster_config()
        core_api = k8s_client.CoreV1Api()
        pods = core_api.list_namespaced_pod(
            namespace=target_ns,
            label_selector=f"job-name={job_name}",
        )
        if not pods.items:
            raise HTTPException(
                status_code=404, detail=f"No pods found for job '{job_name}'."
            )
        pod_name = pods.items[0].metadata.name
        return core_api.read_namespaced_pod_log(
            name=pod_name, namespace=target_ns, tail_lines=500
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to read job logs: {exc}"
        )
