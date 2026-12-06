# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel
from sqlalchemy import DateTime, Text, text
from sqlalchemy_utils import JSONType
from sqlmodel import Column, Field

from citadel.fw.model import Base


class InstallationIdentity(Base, table=True):
    """Singleton installation identifier generated on first startup."""

    __tablename__ = "dxc_installation_identity"

    installation_id: str = Field(index=True, unique=True)


class EnterpriseLicense(Base, table=True):
    """Persisted signed enterprise license record."""

    __tablename__ = "dxc_enterprise_license"

    license_id: str = Field(index=True)
    customer_name: str
    customer_email: Optional[str] = Field(default=None, nullable=True)
    order_ref: Optional[str] = Field(default=None, nullable=True)
    edition: str = Field(default="enterprise")
    licensed_vcpu: int
    clusters: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSONType(), nullable=False, server_default=text("'[]'")),
    )
    issued_at: datetime = Field(sa_type=DateTime(timezone=True))
    not_before: datetime = Field(sa_type=DateTime(timezone=True))
    expires_at: datetime = Field(sa_type=DateTime(timezone=True))
    raw_license: str = Field(sa_type=Text())
    uploaded_by: Optional[str] = Field(default=None, nullable=True)
    is_active: bool = Field(default=True, index=True)


class ClusterAllocationSchema(BaseModel):
    """Cluster vCPU and environment allocation inside a license."""

    cluster_id: str
    environment: str
    licensed_vcpu: int


class ClusterComplianceItem(BaseModel):
    """Compliance summary for a managed Kubernetes cluster against active licenses."""

    id: int
    name: str
    title: Optional[str] = None
    environment: str
    cluster_uid: Optional[str] = None
    cpu_total: float = 0.0
    cpu_allocated: float = 0.0
    licensed_vcpu: int = 0
    licensed_environments: list[str] = []
    compliance_status: str  # "compliant" | "over_capacity" | "environment_mismatch" | "unlicensed" | "uid_pending"


class LicenseItemResponse(BaseModel):
    """Verified status and metadata for an individual active license."""

    id: int
    status: str
    license_id: str
    customer_name: str
    customer_email: Optional[str] = None
    order_ref: Optional[str] = None
    edition: str
    licensed_vcpu: int
    clusters: list[ClusterAllocationSchema] = []
    issued_at: datetime
    not_before: datetime
    expires_at: datetime
    days_remaining: Optional[int] = None
    uploaded_by: Optional[str] = None
    uploaded_at: datetime
    error: Optional[str] = None


class LicenseStatusResponse(BaseModel):
    """Aggregate enterprise license verification status, active licenses, and cluster compliance."""

    status: str  # "active" | "expiring_soon" | "expired" | "not_yet_valid" | "invalid" | "missing"
    deployment_edition: str
    installation_id: Optional[str] = None
    license_id: Optional[str] = None
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    order_ref: Optional[str] = None
    edition: Optional[str] = None
    licensed_vcpu: Optional[int] = None
    clusters: list[ClusterAllocationSchema] = []
    issued_at: Optional[datetime] = None
    not_before: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    days_remaining: Optional[int] = None
    uploaded_by: Optional[str] = None
    uploaded_at: Optional[datetime] = None
    error: Optional[str] = None
    licenses: list[LicenseItemResponse] = []
    managed_clusters: list[ClusterComplianceItem] = []


class LicenseHistoryItem(BaseModel):
    """Summary item for uploaded/renewed enterprise license history."""

    id: int
    license_id: str
    customer_name: str
    order_ref: Optional[str] = None
    edition: str
    licensed_vcpu: int
    clusters: list[ClusterAllocationSchema] = []
    not_before: datetime
    expires_at: datetime
    uploaded_by: Optional[str] = None
    is_active: bool
    created: datetime


class ClusterUtilizationItem(BaseModel):
    """Per-cluster vCPU summary for license audit reporting."""

    id: int
    name: str
    title: str
    cpu_total: float
    cpu_allocated: float


class EnvironmentUtilizationItem(BaseModel):
    """License vCPU allocation and utilization for a cluster environment category."""

    environment: str
    label: str
    allocation_ratio: float
    allocated_vcpu: float
    used_vcpu: float
    allocated_pod_vcpu: float
    utilization_pct: float
    exceeded: bool
    cluster_count: int
    clusters: list[ClusterUtilizationItem] = []


class LicenseUtilizationResponse(BaseModel):
    """Enterprise license utilization breakdown across cluster environments."""

    licensed_vcpu: Optional[int] = None
    environments: list[EnvironmentUtilizationItem] = []
