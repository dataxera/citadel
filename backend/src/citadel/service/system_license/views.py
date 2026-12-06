# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timedelta, timezone
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import select

from citadel.config import settings
from citadel.fw.auth import User, get_current_user, get_superadmin
from citadel.fw.auth.license_crypto import LicenseValidationError, verify_license_document
from citadel.fw.model import AsyncSession
from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterEnvironment, K8sClusterStatus

from .model import (
    ClusterUtilizationItem,
    EnterpriseLicense,
    EnvironmentUtilizationItem,
    InstallationIdentity,
    LicenseHistoryItem,
    LicenseStatusResponse,
    LicenseUtilizationResponse,
)

router = APIRouter(prefix="/system/license", tags=["system-license"])

EXPIRED_FALLBACK_GRACE_DAYS = 30


async def get_or_create_installation_id(session: AsyncSession) -> str:
    """Return the persistent installation ID for this Citadel deployment, creating it on first run."""
    stmt = select(InstallationIdentity).order_by(InstallationIdentity.id.asc()).limit(1)
    identity = (await session.exec(stmt)).first()
    if identity:
        return identity.installation_id

    new_id = f"INST-{uuid.uuid4().hex.upper()}"
    identity = InstallationIdentity(installation_id=new_id)
    session.add(identity)
    await session.commit()
    await session.refresh(identity)
    return identity.installation_id


async def get_effective_edition(
    session: AsyncSession,
    now: Optional[datetime] = None,
) -> str:
    """Resolve effective edition from active uploaded license or settings.edition fallback.

    - If an active enterprise license is uploaded and valid (or expired <= 30 days): 'enterprise'.
    - If an uploaded license is invalid or expired > 30 days: 'community'.
    - If no license has been uploaded: falls back to settings.edition.
    """
    stmt = (
        select(EnterpriseLicense)
        .where(EnterpriseLicense.is_active == True)  # noqa: E712
        .order_by(EnterpriseLicense.id.desc())
        .limit(1)
    )
    record = (await session.exec(stmt)).first()
    if not record:
        return settings.edition

    current_time = now or datetime.now(timezone.utc)
    inst_id = await get_or_create_installation_id(session)
    try:
        verified = verify_license_document(
            record.raw_license,
            expected_installation_id=inst_id,
            now=current_time,
        )
    except LicenseValidationError:
        return "community"

    if verified.status in ("active", "expiring_soon"):
        return "enterprise"

    if verified.status == "expired":
        if (current_time - verified.expires_at) > timedelta(days=EXPIRED_FALLBACK_GRACE_DAYS):
            return "community"
        return "enterprise"

    return settings.edition


async def _extract_raw_license(request: Request) -> str:
    """Extract raw license JSON string from multipart file upload or JSON request body."""
    content_type = request.headers.get("content-type", "").lower()
    if "multipart/form-data" in content_type:
        form = await request.form()
        uploaded = form.get("file")
        if uploaded is None or not hasattr(uploaded, "read"):
            raise HTTPException(status_code=400, detail="Missing license file.")
        raw_bytes = await uploaded.read()
        try:
            return raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="License file must be UTF-8 encoded.") from exc

    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid request body.") from exc

    if not isinstance(body, dict) or not isinstance(body.get("license_content"), str):
        raise HTTPException(status_code=400, detail="Missing 'license_content' field.")
    return body["license_content"]


def _build_status_from_record(
    record: EnterpriseLicense,
    installation_id: str,
    deployment_edition: Optional[str] = None,
) -> LicenseStatusResponse:
    """Re-verify a persisted EnterpriseLicense record and build its status response."""
    effective_edition = deployment_edition or settings.edition
    try:
        verified = verify_license_document(
            record.raw_license,
            expected_installation_id=installation_id,
        )
        return LicenseStatusResponse(
            status=verified.status,
            deployment_edition=effective_edition,
            installation_id=installation_id,
            license_id=verified.license_id,
            customer_name=verified.customer_name,
            customer_email=verified.customer_email,
            order_ref=verified.order_ref,
            edition=verified.edition,
            licensed_vcpu=verified.licensed_vcpu,
            max_prod_clusters=verified.max_prod_clusters,
            max_dev_clusters=verified.max_dev_clusters,
            max_test_clusters=verified.max_test_clusters,
            issued_at=verified.issued_at,
            not_before=verified.not_before,
            expires_at=verified.expires_at,
            days_remaining=verified.days_remaining,
            uploaded_by=record.uploaded_by,
            uploaded_at=record.created,
        )
    except LicenseValidationError as exc:
        return LicenseStatusResponse(
            status="invalid",
            deployment_edition=effective_edition,
            installation_id=installation_id,
            license_id=record.license_id,
            customer_name=record.customer_name,
            order_ref=record.order_ref,
            edition=record.edition,
            licensed_vcpu=record.licensed_vcpu,
            issued_at=record.issued_at,
            not_before=record.not_before,
            expires_at=record.expires_at,
            uploaded_by=record.uploaded_by,
            uploaded_at=record.created,
            error=str(exc),
        )


@router.get("", response_model=LicenseStatusResponse)
async def get_license_status(
    session: AsyncSession,
    _user: User = Depends(get_current_user),
):
    """Return the active enterprise license status, re-verifying its Ed25519 signature on read."""
    stmt = (
        select(EnterpriseLicense)
        .where(EnterpriseLicense.is_active == True)  # noqa: E712
        .order_by(EnterpriseLicense.id.desc())
        .limit(1)
    )
    record = (await session.exec(stmt)).first()
    inst_id = await get_or_create_installation_id(session)
    effective_edition = await get_effective_edition(session)
    if not record:
        return LicenseStatusResponse(
            status="missing",
            deployment_edition=effective_edition,
            installation_id=inst_id,
        )
    return _build_status_from_record(
        record,
        installation_id=inst_id,
        deployment_edition=effective_edition,
    )


@router.post("", response_model=LicenseStatusResponse)
async def upload_or_renew_license(
    request: Request,
    session: AsyncSession,
    admin: User = Depends(get_superadmin),
):
    """Validate an Ed25519-signed enterprise license and activate it (replacing any prior active license)."""
    raw_content = await _extract_raw_license(request)
    inst_id = await get_or_create_installation_id(session)
    try:
        verified = verify_license_document(
            raw_content,
            expected_installation_id=inst_id,
        )
    except LicenseValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if verified.status == "expired":
        raise HTTPException(status_code=400, detail="Cannot activate an expired license.")

    # Deactivate existing active license(s) while preserving history
    existing_stmt = select(EnterpriseLicense).where(EnterpriseLicense.is_active == True)  # noqa: E712
    existing_records = (await session.exec(existing_stmt)).all()
    for prev in existing_records:
        prev.is_active = False
        session.add(prev)

    new_record = EnterpriseLicense(
        license_id=verified.license_id,
        customer_name=verified.customer_name,
        customer_email=verified.customer_email,
        order_ref=verified.order_ref,
        edition=verified.edition,
        licensed_vcpu=verified.licensed_vcpu,
        issued_at=verified.issued_at,
        not_before=verified.not_before,
        expires_at=verified.expires_at,
        raw_license=raw_content,
        uploaded_by=admin.name or admin.email if admin else None,
        is_active=True,
    )
    session.add(new_record)
    await session.commit()
    await session.refresh(new_record)

    effective_edition = await get_effective_edition(session)
    return _build_status_from_record(
        new_record,
        installation_id=inst_id,
        deployment_edition=effective_edition,
    )


@router.delete("", response_model=LicenseStatusResponse)
async def delete_active_license(
    session: AsyncSession,
    _admin: User = Depends(get_superadmin),
):
    """Delete the active uploaded enterprise license and revert to configured edition."""
    stmt = select(EnterpriseLicense).where(EnterpriseLicense.is_active == True)  # noqa: E712
    active_records = (await session.exec(stmt)).all()
    for rec in active_records:
        await session.delete(rec)
    await session.commit()

    inst_id = await get_or_create_installation_id(session)
    effective_edition = await get_effective_edition(session)
    return LicenseStatusResponse(
        status="missing",
        deployment_edition=effective_edition,
        installation_id=inst_id,
    )


@router.get("/history", response_model=list[LicenseHistoryItem])
async def get_license_history(
    session: AsyncSession,
    _admin: User = Depends(get_superadmin),
):
    """List all uploaded and renewed enterprise licenses in reverse chronological order."""
    stmt = select(EnterpriseLicense).order_by(EnterpriseLicense.id.desc())
    records = (await session.exec(stmt)).all()
    return [
        LicenseHistoryItem(
            id=rec.id,
            license_id=rec.license_id,
            customer_name=rec.customer_name,
            order_ref=rec.order_ref,
            edition=rec.edition,
            licensed_vcpu=rec.licensed_vcpu,
            not_before=rec.not_before,
            expires_at=rec.expires_at,
            uploaded_by=rec.uploaded_by,
            is_active=rec.is_active,
            created=rec.created,
        )
        for rec in records
    ]


_ENVIRONMENT_LICENSE_POLICY: tuple[tuple[str, str, float], ...] = (
    (K8sClusterEnvironment.PRODUCTION.value, "Production", 1.0),
    (K8sClusterEnvironment.DEVELOPMENT.value, "Development", 0.30),
    (K8sClusterEnvironment.DISASTER_RECOVERY.value, "Disaster Recovery", 1.0),
)


@router.get("/utilization", response_model=LicenseUtilizationResponse)
async def get_license_utilization(
    session: AsyncSession,
    _user: User = Depends(get_current_user),
):
    """Return vCPU license allocation and utilization across production, development, and DR clusters."""
    stmt = (
        select(EnterpriseLicense)
        .where(EnterpriseLicense.is_active == True)  # noqa: E712
        .order_by(EnterpriseLicense.id.desc())
        .limit(1)
    )
    record = (await session.exec(stmt)).first()
    licensed_vcpu = record.licensed_vcpu if record else None

    clusters = (await session.exec(select(K8sCluster).order_by(K8sCluster.id.asc()))).all()
    statuses = (await session.exec(select(K8sClusterStatus))).all()
    status_by_cluster = {s.k8s_cluster_id: s for s in statuses}

    clusters_by_env: dict[str, list[ClusterUtilizationItem]] = {
        env_key: [] for env_key, _, _ in _ENVIRONMENT_LICENSE_POLICY
    }
    for cluster in clusters:
        env_val = (
            cluster.environment.value
            if isinstance(cluster.environment, K8sClusterEnvironment)
            else str(cluster.environment or K8sClusterEnvironment.PRODUCTION.value)
        )
        if env_val not in clusters_by_env:
            env_val = K8sClusterEnvironment.PRODUCTION.value
        st = status_by_cluster.get(cluster.id)
        clusters_by_env[env_val].append(
            ClusterUtilizationItem(
                id=cluster.id,
                name=cluster.name,
                title=cluster.title or cluster.name,
                cpu_total=round(float(st.cpu_total), 2) if st else 0.0,
                cpu_allocated=round(float(st.cpu_allocated), 2) if st else 0.0,
            )
        )

    environments: list[EnvironmentUtilizationItem] = []
    base_vcpu = float(licensed_vcpu) if licensed_vcpu else 0.0
    for env_key, label, ratio in _ENVIRONMENT_LICENSE_POLICY:
        env_clusters = clusters_by_env[env_key]
        allocated_vcpu = round(base_vcpu * ratio, 2)
        used_vcpu = round(sum(c.cpu_total for c in env_clusters), 2)
        allocated_pod_vcpu = round(sum(c.cpu_allocated for c in env_clusters), 2)
        utilization_pct = (
            round((used_vcpu / allocated_vcpu) * 100.0, 1)
            if allocated_vcpu > 0
            else 0.0
        )
        exceeded = bool(licensed_vcpu and used_vcpu > allocated_vcpu)
        environments.append(
            EnvironmentUtilizationItem(
                environment=env_key,
                label=label,
                allocation_ratio=ratio,
                allocated_vcpu=allocated_vcpu,
                used_vcpu=used_vcpu,
                allocated_pod_vcpu=allocated_pod_vcpu,
                utilization_pct=utilization_pct,
                exceeded=exceeded,
                cluster_count=len(env_clusters),
                clusters=env_clusters,
            )
        )

    return LicenseUtilizationResponse(
        licensed_vcpu=licensed_vcpu,
        environments=environments,
    )
