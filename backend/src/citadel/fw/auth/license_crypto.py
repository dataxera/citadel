# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Ed25519 cryptographic signing and verification for Citadel Enterprise licenses.

NOTE: Keys MUST be Ed25519 (PEM-encoded PKCS#8 private key / SubjectPublicKeyInfo public key).
Ed25519 is not post-quantum safe; the license envelope includes an ``alg`` field so future
versions can introduce post-quantum algorithms (e.g., ML-DSA / FIPS 204).
"""

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from citadel.config import settings

LICENSE_FORMAT_V1 = "citadel-enterprise-license-v1"
LICENSE_ALG_ED25519 = "Ed25519"
EXPIRING_SOON_DAYS = 90
VALID_CLUSTER_ENVIRONMENTS = frozenset(
    {"production", "development", "testing", "disaster_recovery"}
)


class LicenseValidationError(ValueError):
    """Raised when a license document fails structural, cryptographic, or policy validation."""


@dataclass
class ClusterLicenseAllocation:
    """Per-cluster vCPU and environment allocation inside an enterprise license."""

    cluster_id: str
    environment: str
    licensed_vcpu: int


@dataclass
class VerifiedLicense:
    """Validated enterprise license fields and computed status."""

    license_id: str
    installation_id: str
    customer_name: str
    customer_email: Optional[str]
    order_ref: Optional[str]
    edition: str
    licensed_vcpu: int
    clusters: list[ClusterLicenseAllocation]
    max_prod_clusters: int
    max_dev_clusters: int
    max_test_clusters: int
    issued_at: datetime
    not_before: datetime
    expires_at: datetime
    status: str  # "active" | "expiring_soon" | "expired" | "not_yet_valid"
    days_remaining: int


def _b64url_encode(data: bytes) -> str:
    """Encode bytes as unpadded base64url ASCII string."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    """Decode unpadded or padded base64url ASCII string."""
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def canonical_payload_bytes(payload: dict[str, Any]) -> bytes:
    """Serialize license payload deterministically for signing and verification."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def generate_keypair() -> tuple[str, str]:
    """Generate a new Ed25519 keypair and return (private_pem, public_pem)."""
    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return private_pem, public_pem


def load_public_key(pem_or_path: Optional[str] = None) -> Ed25519PublicKey:
    """Load the Ed25519 public key from argument, settings, or bundled resource."""
    source = pem_or_path or settings.license_public_key
    if source:
        candidate = Path(source)
        if "-----BEGIN" not in source and candidate.is_file():
            pem_bytes = candidate.read_bytes()
        else:
            pem_bytes = source.encode("utf-8")
    else:
        default_path = Path(__file__).resolve().parents[2] / "resources" / "licenses" / "koslab-public.pem"
        if not default_path.is_file():
            raise LicenseValidationError("Enterprise license public key is not configured.")
        pem_bytes = default_path.read_bytes()

    try:
        key = serialization.load_pem_public_key(pem_bytes)
    except Exception as exc:
        raise LicenseValidationError(f"Failed to parse license public key: {exc}") from exc

    if not isinstance(key, Ed25519PublicKey):
        raise LicenseValidationError("License public key must be an Ed25519 key.")
    return key


def sign_license_payload(payload: dict[str, Any], private_key_pem: str) -> str:
    """Sign a license payload dictionary with an Ed25519 private key and return JSON string."""
    key = serialization.load_pem_private_key(private_key_pem.encode("utf-8"), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Signing key must be an Ed25519 private key.")
    signature = key.sign(canonical_payload_bytes(payload))
    document = {
        "format": LICENSE_FORMAT_V1,
        "alg": LICENSE_ALG_ED25519,
        "payload": payload,
        "signature": _b64url_encode(signature),
    }
    return json.dumps(document, indent=2)


def _parse_iso_datetime(value: Any, field_name: str) -> datetime:
    """Parse an ISO-8601 datetime string into a timezone-aware UTC datetime."""
    if not isinstance(value, str) or not value.strip():
        raise LicenseValidationError(f"Missing or invalid timestamp for '{field_name}'.")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise LicenseValidationError(f"Invalid ISO-8601 timestamp for '{field_name}': {exc}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def verify_license_document(
    raw_content: str,
    public_key_pem: Optional[str] = None,
    expected_installation_id: Optional[str] = None,
    now: Optional[datetime] = None,
) -> VerifiedLicense:
    """Parse, cryptographically verify (Ed25519), and validate an enterprise license JSON document."""
    try:
        document = json.loads(raw_content)
    except json.JSONDecodeError as exc:
        raise LicenseValidationError(f"License file is not valid JSON: {exc}") from exc

    if not isinstance(document, dict):
        raise LicenseValidationError("License document must be a JSON object.")

    if document.get("format") != LICENSE_FORMAT_V1:
        raise LicenseValidationError(
            f"Unsupported license format. Expected '{LICENSE_FORMAT_V1}'."
        )

    alg = document.get("alg", LICENSE_ALG_ED25519)
    if alg != LICENSE_ALG_ED25519:
        raise LicenseValidationError(
            f"Unsupported signature algorithm '{alg}'. Expected '{LICENSE_ALG_ED25519}'."
        )

    payload = document.get("payload")
    signature_str = document.get("signature")
    if not isinstance(payload, dict) or not isinstance(signature_str, str) or not signature_str:
        raise LicenseValidationError("License document must contain 'payload' and 'signature'.")

    public_key = load_public_key(public_key_pem)
    try:
        signature_bytes = _b64url_decode(signature_str)
        public_key.verify(signature_bytes, canonical_payload_bytes(payload))
    except InvalidSignature as exc:
        raise LicenseValidationError("Invalid license signature.") from exc
    except Exception as exc:
        raise LicenseValidationError(f"Malformed license signature: {exc}") from exc

    license_id = str(payload.get("license_id") or "").strip()
    installation_id = str(payload.get("installation_id") or "").strip()
    customer_name = str(payload.get("customer_name") or "").strip()
    edition = str(payload.get("edition") or "").strip().lower()
    if not license_id or not customer_name or not installation_id:
        raise LicenseValidationError(
            "License payload must include 'license_id', 'installation_id', and 'customer_name'."
        )
    if expected_installation_id and installation_id != expected_installation_id:
        raise LicenseValidationError(
            "License installation ID does not match this Citadel installation."
        )
    if edition != "enterprise":
        raise LicenseValidationError("License edition must be 'enterprise'.")

    raw_clusters = payload.get("clusters")
    if not isinstance(raw_clusters, list) or len(raw_clusters) == 0:
        raise LicenseValidationError(
            "License payload must include a non-empty 'clusters' list."
        )

    clusters: list[ClusterLicenseAllocation] = []
    for idx, entry in enumerate(raw_clusters):
        if not isinstance(entry, dict):
            raise LicenseValidationError(f"Cluster entry #{idx + 1} must be an object.")
        c_id = str(entry.get("cluster_id") or "").strip()
        c_env = str(entry.get("environment") or "").strip().lower()
        try:
            c_vcpu = int(entry.get("licensed_vcpu", 0))
        except (TypeError, ValueError) as exc:
            raise LicenseValidationError(
                f"Invalid 'licensed_vcpu' for cluster entry #{idx + 1}."
            ) from exc
        if not c_id:
            raise LicenseValidationError(
                f"Cluster entry #{idx + 1} must include 'cluster_id'."
            )
        if c_env not in VALID_CLUSTER_ENVIRONMENTS:
            raise LicenseValidationError(
                f"Cluster entry #{idx + 1} has invalid environment '{c_env}'. "
                f"Must be one of: {', '.join(sorted(VALID_CLUSTER_ENVIRONMENTS))}."
            )
        if c_vcpu <= 0:
            raise LicenseValidationError(
                f"Cluster entry #{idx + 1} must have positive 'licensed_vcpu'."
            )
        clusters.append(
            ClusterLicenseAllocation(
                cluster_id=c_id,
                environment=c_env,
                licensed_vcpu=c_vcpu,
            )
        )

    licensed_vcpu = sum(c.licensed_vcpu for c in clusters)

    issued_at = _parse_iso_datetime(payload.get("issued_at"), "issued_at")
    not_before = _parse_iso_datetime(payload.get("not_before"), "not_before")
    expires_at = _parse_iso_datetime(payload.get("expires_at"), "expires_at")

    if expires_at <= not_before:
        raise LicenseValidationError("'expires_at' must be after 'not_before'.")

    current_time = now or datetime.now(timezone.utc)
    if current_time < not_before:
        status = "not_yet_valid"
    elif current_time >= expires_at:
        status = "expired"
    elif (expires_at - current_time).total_seconds() <= EXPIRING_SOON_DAYS * 86400:
        status = "expiring_soon"
    else:
        status = "active"

    days_remaining = max(0, int((expires_at - current_time).total_seconds() // 86400))

    return VerifiedLicense(
        license_id=license_id,
        installation_id=installation_id,
        customer_name=customer_name,
        customer_email=payload.get("customer_email"),
        order_ref=payload.get("order_ref"),
        edition=edition,
        licensed_vcpu=licensed_vcpu,
        clusters=clusters,
        max_prod_clusters=int(payload.get("max_prod_clusters", 1)),
        max_dev_clusters=int(payload.get("max_dev_clusters", 1)),
        max_test_clusters=int(payload.get("max_test_clusters", 1)),
        issued_at=issued_at,
        not_before=not_before,
        expires_at=expires_at,
        status=status,
        days_remaining=days_remaining,
    )
