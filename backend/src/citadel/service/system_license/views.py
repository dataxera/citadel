# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timedelta, timezone
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import select

from citadel.config import settings
from citadel.fw.auth import User, get_current_user, get_superadmin
from citadel.fw.auth.license_crypto import (
    LicenseValidationError,
    VerifiedLicense,
    verify_license_document,
)
from citadel.fw.model import AsyncSession
from citadel.service.k8s_cluster.model import (
    K8sCluster,
    K8sClusterEnvironment,
    K8sClusterStatus,
)

from .model import (
    ClusterAllocationSchema,
    ClusterComplianceItem,
    ClusterUtilizationItem,
    EnterpriseLicense,
    EnvironmentUtilizationItem,
    InstallationIdentity,
    LicenseHistoryItem,
    LicenseItemResponse,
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
    """Resolve effective edition from active uploaded licenses or settings.edition fallback."""
    stmt = (
        select(EnterpriseLicense)
        .where(EnterpriseLicense.is_active == True)  # noqa: E712
        .order_by(EnterpriseLicense.id.desc())
    )
    records = (await session.exec(stmt)).all()
    if not records:
        return settings.edition

    current_time = now or datetime.now(timezone.utc)
    inst_id = await get_or_create_installation_id(session)
    for record in records:
        try:
            verified = verify_license_document(
                record.raw_license,
                expected_installation_id=inst_id,
                now=current_time,
            )
        except LicenseValidationError:
            continue

        if verified.status in ("active", "expiring_soon"):
            return "enterprise"
        if verified.status == "expired" and (current_time - verified.expires_at) <= timedelta(
            days=EXPIRED_FALLBACK_GRACE_DAYS
        ):
            return "enterprise"

    return "community"


def _verify_record_item(
    record: EnterpriseLicense,
    installation_id: str,
) -> tuple[LicenseItemResponse, Optional[VerifiedLicense]]:
    """Re-verify a persisted EnterpriseLicense record and build its LicenseItemResponse."""
    try:
        verified = verify_license_document(
            record.raw_license,
            expected_installation_id=installation_id,
        )
        allocations = [
            ClusterAllocationSchema(
                cluster_id=c.cluster_id,
                environment=c.environment,
                licensed_vcpu=c.licensed_vcpu,
            )
            for c in verified.clusters
        ]
        return (
            LicenseItemResponse(
                id=record.id,
                status=verified.status,
                license_id=verified.license_id,
                customer_name=verified.customer_name,
                customer_email=verified.customer_email,
                order_ref=verified.order_ref,
                edition=verified.edition,
                licensed_vcpu=verified.licensed_vcpu,
                clusters=allocations,
                issued_at=verified.issued_at,
                not_before=verified.not_before,
                expires_at=verified.expires_at,
                days_remaining=verified.days_remaining,
                uploaded_by=record.uploaded_by,
                uploaded_at=record.created,
            ),
            verified,
        )
    except LicenseValidationError as exc:
        allocations = [
            ClusterAllocationSchema(**c)
            for c in (record.clusters or [])
            if isinstance(c, dict)
        ]
        return (
            LicenseItemResponse(
                id=record.id,
                status="invalid",
                license_id=record.license_id,
                customer_name=record.customer_name,
                customer_email=record.customer_email,
                order_ref=record.order_ref,
                edition=record.edition,
                licensed_vcpu=record.licensed_vcpu,
                clusters=allocations,
                issued_at=record.issued_at,
                not_before=record.not_before,
                expires_at=record.expires_at,
                uploaded_by=record.uploaded_by,
                uploaded_at=record.created,
                error=str(exc),
            ),
            None,
        )


async def compute_cluster_compliance(
    session: AsyncSession,
    verified_licenses: list[VerifiedLicense],
) -> list[ClusterComplianceItem]:
    """Compute per-managed-cluster license compliance against all valid active licenses."""
    clusters = (await session.exec(select(K8sCluster).order_by(K8sCluster.id.asc()))).all()
    statuses = (await session.exec(select(K8sClusterStatus))).all()
    status_by_cluster = {s.k8s_cluster_id: s for s in statuses}

    # Aggregate allocations by cluster_id across valid (non-expired) licenses
    alloc_by_uid: dict[str, dict] = {}
    for lic in verified_licenses:
        if lic.status not in ("active", "expiring_soon"):
            continue
        for c in lic.clusters:
            bucket = alloc_by_uid.setdefault(
                c.cluster_id, {"vcpu": 0, "envs": set()}
            )
            bucket["vcpu"] += c.licensed_vcpu
            bucket["envs"].add(c.environment)

    result: list[ClusterComplianceItem] = []
    for cl in clusters:
        st = status_by_cluster.get(cl.id)
        cluster_uid = st.cluster_uid if st else None
        cpu_total = round(float(st.cpu_total), 2) if st else 0.0
        cpu_allocated = round(float(st.cpu_allocated), 2) if st else 0.0
        env_str = cl.environment.value if hasattr(cl.environment, "value") else str(cl.environment)

        if not cluster_uid:
            result.append(
                ClusterComplianceItem(
                    id=cl.id,
                    name=cl.name,
                    title=cl.title,
                    environment=env_str,
                    cluster_uid=None,
                    cpu_total=cpu_total,
                    cpu_allocated=cpu_allocated,
                    compliance_status="uid_pending",
                )
            )
            continue

        alloc = alloc_by_uid.get(cluster_uid)
        if not alloc:
            result.append(
                ClusterComplianceItem(
                    id=cl.id,
                    name=cl.name,
                    title=cl.title,
                    environment=env_str,
                    cluster_uid=cluster_uid,
                    cpu_total=cpu_total,
                    cpu_allocated=cpu_allocated,
                    compliance_status="unlicensed",
                )
            )
            continue

        licensed_vcpu = alloc["vcpu"]
        licensed_envs = sorted(alloc["envs"])
        if env_str not in alloc["envs"]:
            comp_status = "environment_mismatch"
        elif cpu_total > licensed_vcpu:
            comp_status = "over_capacity"
        else:
            comp_status = "compliant"

        result.append(
            ClusterComplianceItem(
                id=cl.id,
                name=cl.name,
                title=cl.title,
                environment=env_str,
                cluster_uid=cluster_uid,
                cpu_total=cpu_total,
                cpu_allocated=cpu_allocated,
                licensed_vcpu=licensed_vcpu,
                licensed_environments=licensed_envs,
                compliance_status=comp_status,
            )
        )
    return result


async def _build_aggregate_status(session: AsyncSession) -> LicenseStatusResponse:
    """Build aggregate LicenseStatusResponse across all active uploaded licenses."""
    inst_id = await get_or_create_installation_id(session)
    effective_edition = await get_effective_edition(session)
    stmt = (
        select(EnterpriseLicense)
        .where(EnterpriseLicense.is_active == True)  # noqa: E712
        .order_by(EnterpriseLicense.id.desc())
    )
    records = (await session.exec(stmt)).all()

    items: list[LicenseItemResponse] = []
    verified_list: list[VerifiedLicense] = []
    for rec in records:
        item, ver = _verify_record_item(rec, inst_id)
        items.append(item)
        if ver is not None:
            verified_list.append(ver)

    managed_clusters = await compute_cluster_compliance(session, verified_list)

    if not items:
        return LicenseStatusResponse(
            status="missing",
            deployment_edition=effective_edition,
            installation_id=inst_id,
            managed_clusters=managed_clusters,
        )

    # Aggregate overall status priority: active > expiring_soon > not_yet_valid > expired > invalid
    status_priority = {
        "active": 0,
        "expiring_soon": 1,
        "not_yet_valid": 2,
        "expired": 3,
        "invalid": 4,
    }
    primary = min(items, key=lambda x: status_priority.get(x.status, 5))
    all_clusters = [c for it in items for c in it.clusters]
    total_vcpu = sum(it.licensed_vcpu for it in items if it.status in ("active", "expiring_soon"))

    return LicenseStatusResponse(
        status=primary.status,
        deployment_edition=effective_edition,
        installation_id=inst_id,
        license_id=primary.license_id,
        customer_name=primary.customer_name,
        customer_email=primary.customer_email,
        order_ref=primary.order_ref,
        edition=primary.edition,
        licensed_vcpu=total_vcpu or primary.licensed_vcpu,
        clusters=all_clusters,
        issued_at=primary.issued_at,
        not_before=primary.not_before,
        expires_at=primary.expires_at,
        days_remaining=primary.days_remaining,
        uploaded_by=primary.uploaded_by,
        uploaded_at=primary.uploaded_at,
        error=primary.error,
        licenses=items,
        managed_clusters=managed_clusters,
    )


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


@router.get("", response_model=LicenseStatusResponse)
async def get_license_status(
    session: AsyncSession,
    _user: User = Depends(get_current_user),
):
    """Return aggregate enterprise license status, active licenses, and cluster compliance."""
    return await _build_aggregate_status(session)


@router.post("", response_model=LicenseStatusResponse)
async def upload_or_renew_license(
    request: Request,
    session: AsyncSession,
    admin: User = Depends(get_superadmin),
):
    """Validate an Ed25519-signed enterprise license and activate it (renewing if license_id matches)."""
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

    # Deactivate prior active record(s) with the same license_id (renewal), keeping other licenses active
    existing_stmt = select(EnterpriseLicense).where(
        EnterpriseLicense.is_active == True,  # noqa: E712
        EnterpriseLicense.license_id == verified.license_id,
    )
    for prev in (await session.exec(existing_stmt)).all():
        prev.is_active = False
        session.add(prev)

    new_record = EnterpriseLicense(
        license_id=verified.license_id,
        customer_name=verified.customer_name,
        customer_email=verified.customer_email,
        order_ref=verified.order_ref,
        edition=verified.edition,
        licensed_vcpu=verified.licensed_vcpu,
        clusters=[
            {
                "cluster_id": c.cluster_id,
                "environment": c.environment,
                "licensed_vcpu": c.licensed_vcpu,
            }
            for c in verified.clusters
        ],
        issued_at=verified.issued_at,
        not_before=verified.not_before,
        expires_at=verified.expires_at,
        raw_license=raw_content,
        uploaded_by=admin.name or admin.email if admin else None,
        is_active=True,
    )
    session.add(new_record)
    await session.commit()

    return await _build_aggregate_status(session)


@router.delete("", response_model=LicenseStatusResponse)
async def delete_all_active_licenses(
    session: AsyncSession,
    _admin: User = Depends(get_superadmin),
):
    """Delete all active uploaded enterprise licenses and revert to configured edition."""
    stmt = select(EnterpriseLicense).where(EnterpriseLicense.is_active == True)  # noqa: E712
    for rec in (await session.exec(stmt)).all():
        await session.delete(rec)
    await session.commit()
    return await _build_aggregate_status(session)


@router.delete("/{record_id}", response_model=LicenseStatusResponse)
async def delete_license_by_id(
    record_id: int,
    session: AsyncSession,
    _admin: User = Depends(get_superadmin),
):
    """Delete a specific uploaded enterprise license record by ID."""
    record = await session.get(EnterpriseLicense, record_id)
    if not record:
        raise HTTPException(status_code=404, detail="License record not found.")
    await session.delete(record)
    await session.commit()
    return await _build_aggregate_status(session)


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
            clusters=[
                ClusterAllocationSchema(**c)
                for c in (rec.clusters or [])
                if isinstance(c, dict)
            ],
            not_before=rec.not_before,
            expires_at=rec.expires_at,
            uploaded_by=rec.uploaded_by,
            is_active=rec.is_active,
            created=rec.created,
        )
        for rec in records
    ]


_ENVIRONMENT_DEFINITIONS: tuple[tuple[str, str], ...] = (
    (K8sClusterEnvironment.PRODUCTION.value, "Production"),
    (K8sClusterEnvironment.DEVELOPMENT.value, "Development"),
    (K8sClusterEnvironment.TESTING.value, "Testing"),
    (K8sClusterEnvironment.DISASTER_RECOVERY.value, "Disaster Recovery"),
)


@router.get("/utilization", response_model=LicenseUtilizationResponse)
async def get_license_utilization(
    session: AsyncSession,
    _user: User = Depends(get_current_user),
):
    """Return vCPU license allocation and utilization across production, development, testing, and DR clusters."""
    stmt = (
        select(EnterpriseLicense)
        .where(EnterpriseLicense.is_active == True)  # noqa: E712
        .order_by(EnterpriseLicense.id.desc())
    )
    records = (await session.exec(stmt)).all()
    licensed_vcpu = sum(r.licensed_vcpu for r in records) if records else None

    licensed_vcpu_by_env: dict[str, float] = {
        env_key: 0.0 for env_key, _ in _ENVIRONMENT_DEFINITIONS
    }
    for rec in records:
        for alloc in rec.clusters or []:
            if not isinstance(alloc, dict):
                continue
            alloc_env = str(alloc.get("environment") or "").strip().lower()
            if alloc_env in licensed_vcpu_by_env:
                licensed_vcpu_by_env[alloc_env] += float(alloc.get("licensed_vcpu") or 0)

    clusters = (await session.exec(select(K8sCluster).order_by(K8sCluster.id.asc()))).all()
    statuses = (await session.exec(select(K8sClusterStatus))).all()
    status_by_cluster = {s.k8s_cluster_id: s for s in statuses}

    clusters_by_env: dict[str, list[ClusterUtilizationItem]] = {
        env_key: [] for env_key, _ in _ENVIRONMENT_DEFINITIONS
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
    for env_key, label in _ENVIRONMENT_DEFINITIONS:
        env_clusters = clusters_by_env[env_key]
        allocated_vcpu = round(licensed_vcpu_by_env[env_key], 2)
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
                allocation_ratio=1.0,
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
