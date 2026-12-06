# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime
from typing import Optional

from pydantic import BaseModel
from sqlalchemy import DateTime, Text
from sqlmodel import Field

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
    issued_at: datetime = Field(sa_type=DateTime(timezone=True))
    not_before: datetime = Field(sa_type=DateTime(timezone=True))
    expires_at: datetime = Field(sa_type=DateTime(timezone=True))
    raw_license: str = Field(sa_type=Text())
    uploaded_by: Optional[str] = Field(default=None, nullable=True)
    is_active: bool = Field(default=True, index=True)


class LicenseStatusResponse(BaseModel):
    """Current enterprise license verification status and metadata."""

    status: str  # "active" | "expiring_soon" | "expired" | "not_yet_valid" | "invalid" | "missing"
    deployment_edition: str
    installation_id: Optional[str] = None
    license_id: Optional[str] = None
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    order_ref: Optional[str] = None
    edition: Optional[str] = None
    licensed_vcpu: Optional[int] = None
    max_prod_clusters: Optional[int] = None
    max_dev_clusters: Optional[int] = None
    max_test_clusters: Optional[int] = None
    issued_at: Optional[datetime] = None
    not_before: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    days_remaining: Optional[int] = None
    uploaded_by: Optional[str] = None
    uploaded_at: Optional[datetime] = None
    error: Optional[str] = None


class LicenseHistoryItem(BaseModel):
    """Summary item for uploaded/renewed enterprise license history."""

    id: int
    license_id: str
    customer_name: str
    order_ref: Optional[str] = None
    edition: str
    licensed_vcpu: int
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
