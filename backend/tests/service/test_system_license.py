# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timedelta, timezone
import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from citadel.config import settings
from citadel.fw.auth.license_crypto import generate_keypair, sign_license_payload
from citadel.fw.model import AsyncSession, get_engine
from citadel.service.k8s_cluster.model import (
    K8sCluster,
    K8sClusterEnvironment,
    K8sClusterStatus,
)
from citadel.service.system_license.model import EnterpriseLicense


@pytest.fixture
def ed25519_keys():
    """Generate a fresh Ed25519 keypair and configure settings.license_public_key."""
    private_pem, public_pem = generate_keypair()
    old_key = settings.license_public_key
    old_auth = settings.enable_auth
    old_edition = settings.edition
    settings.license_public_key = public_pem
    settings.enable_auth = True
    settings.edition = "enterprise"
    yield private_pem, public_pem
    settings.license_public_key = old_key
    settings.enable_auth = old_auth
    settings.edition = old_edition


def _get_superadmin_headers(c: TestClient) -> dict:
    """Login as admin superuser and return authorization headers."""
    login_resp = c.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "password123"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _build_payload(
    license_id: str = "LIC-2026-0001",
    customer_name: str = "Acme Corp",
    licensed_vcpu: int = 128,
    edition: str = "enterprise",
    days_valid: int = 365,
    days_offset: int = -1,
    installation_id: str = "INST-TEST",
    clusters: list[dict] | None = None,
) -> dict:
    """Create a sample enterprise license payload dictionary."""
    now = datetime.now(timezone.utc)
    not_before = (now + timedelta(days=days_offset)).isoformat()
    expires_at = (now + timedelta(days=days_valid)).isoformat()
    return {
        "license_id": license_id,
        "installation_id": installation_id,
        "customer_name": customer_name,
        "customer_email": "ops@acme.com",
        "order_ref": "ORD-2026-100",
        "edition": edition,
        "clusters": clusters
        if clusters is not None
        else [
            {
                "cluster_id": "cluster-uid-prod-1",
                "environment": "production",
                "licensed_vcpu": licensed_vcpu,
            }
        ],
        "issued_at": now.isoformat(),
        "not_before": not_before,
        "expires_at": expires_at,
    }


def _get_installation_id(c: TestClient, headers: dict) -> str:
    """Fetch this installation's unique installation_id from /api/v1/system/license."""
    resp = c.get("/api/v1/system/license", headers=headers)
    assert resp.status_code == 200
    inst_id = resp.json()["installation_id"]
    assert inst_id and inst_id.startswith("INST-")
    return inst_id


def test_license_status_when_missing(client: TestClient, ed25519_keys):
    """Verify GET /api/v1/system/license returns missing and a stable installation_id."""
    with client as c:
        headers = _get_superadmin_headers(c)
        resp = c.get("/api/v1/system/license", headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "missing"
        assert data["installation_id"].startswith("INST-")
        # Second call returns the exact same installation_id
        resp2 = c.get("/api/v1/system/license", headers=headers)
        assert resp2.json()["installation_id"] == data["installation_id"]


def test_upload_valid_license_and_renew(client: TestClient, ed25519_keys):
    """Verify uploading a valid Ed25519-signed license and renewing it updates history."""
    private_pem, _ = ed25519_keys
    with client as c:
        headers = _get_superadmin_headers(c)
        inst_id = _get_installation_id(c, headers)

        lic1 = sign_license_payload(
            _build_payload(license_id="LIC-1", licensed_vcpu=64, installation_id=inst_id),
            private_pem,
        )
        resp1 = c.post(
            "/api/v1/system/license",
            headers=headers,
            files={"file": ("acme-1.lic", lic1.encode("utf-8"), "application/json")},
        )
        assert resp1.status_code == 200
        data1 = resp1.json()
        assert data1["status"] == "active"
        assert data1["license_id"] == "LIC-1"
        assert data1["licensed_vcpu"] == 64
        assert data1["customer_name"] == "Acme Corp"

        # Renew with a second license (same license_id -> supersedes LIC-1; expiring within 90 days)
        lic2 = sign_license_payload(
            _build_payload(license_id="LIC-1", licensed_vcpu=256, days_valid=60, installation_id=inst_id),
            private_pem,
        )
        resp2 = c.post(
            "/api/v1/system/license",
            headers=headers,
            json={"license_content": lic2},
        )
        assert resp2.status_code == 200
        data2 = resp2.json()
        assert data2["status"] == "expiring_soon"
        assert data2["license_id"] == "LIC-1"
        assert data2["licensed_vcpu"] == 256

        # Upload a second distinct license_id -> both remain active
        lic3 = sign_license_payload(
            _build_payload(
                license_id="LIC-2",
                days_valid=180,
                installation_id=inst_id,
                clusters=[
                    {"cluster_id": "cluster-uid-dev-1", "environment": "development", "licensed_vcpu": 32},
                    {"cluster_id": "cluster-uid-dr-1", "environment": "disaster_recovery", "licensed_vcpu": 64},
                ],
            ),
            private_pem,
        )
        resp3 = c.post(
            "/api/v1/system/license",
            headers=headers,
            json={"license_content": lic3},
        )
        assert resp3.status_code == 200
        assert len(resp3.json()["licenses"]) == 2
        assert resp3.json()["licensed_vcpu"] == 256 + 32 + 64

        # History should contain all 3 records (2 active, 1 superseded)
        hist_resp = c.get("/api/v1/system/license/history", headers=headers)
        assert hist_resp.status_code == 200
        history = hist_resp.json()
        assert len(history) == 3
        assert sum(1 for h in history if h["is_active"]) == 2


def test_reject_tampered_license(client: TestClient, ed25519_keys):
    """Verify modifying any payload field after signing fails Ed25519 verification."""
    private_pem, _ = ed25519_keys
    with client as c:
        headers = _get_superadmin_headers(c)
        inst_id = _get_installation_id(c, headers)
        raw = sign_license_payload(_build_payload(licensed_vcpu=64, installation_id=inst_id), private_pem)
        doc = json.loads(raw)
        doc["payload"]["clusters"][0]["licensed_vcpu"] = 9999  # Tamper vCPU count
        tampered = json.dumps(doc)

        resp = c.post(
            "/api/v1/system/license",
            headers=headers,
            json={"license_content": tampered},
        )
        assert resp.status_code == 400
        assert "signature" in resp.json()["detail"].lower()


def test_reject_untrusted_key_expired_and_wrong_edition(client: TestClient, ed25519_keys):
    """Verify licenses signed by another key, expired, wrong edition, or wrong installation_id are rejected."""
    private_pem, _ = ed25519_keys
    other_private_pem, _ = generate_keypair()

    with client as c:
        headers = _get_superadmin_headers(c)
        inst_id = _get_installation_id(c, headers)

        # Wrong signing key
        wrong_key_lic = sign_license_payload(_build_payload(installation_id=inst_id), other_private_pem)
        r1 = c.post("/api/v1/system/license", headers=headers, json={"license_content": wrong_key_lic})
        assert r1.status_code == 400

        # Expired license
        expired_lic = sign_license_payload(_build_payload(days_valid=-1, days_offset=-30, installation_id=inst_id), private_pem)
        r2 = c.post("/api/v1/system/license", headers=headers, json={"license_content": expired_lic})
        assert r2.status_code == 400
        assert "expired" in r2.json()["detail"].lower()

        # Wrong edition
        comm_lic = sign_license_payload(_build_payload(edition="community", installation_id=inst_id), private_pem)
        r3 = c.post("/api/v1/system/license", headers=headers, json={"license_content": comm_lic})
        assert r3.status_code == 400
        assert "enterprise" in r3.json()["detail"].lower()

        # Wrong installation_id
        wrong_inst_lic = sign_license_payload(_build_payload(installation_id="INST-OTHER"), private_pem)
        r4 = c.post("/api/v1/system/license", headers=headers, json={"license_content": wrong_inst_lic})
        assert r4.status_code == 400
        assert "installation" in r4.json()["detail"].lower()

        # Invalid cluster environment
        bad_env_lic = sign_license_payload(
            _build_payload(
                installation_id=inst_id,
                clusters=[{"cluster_id": "c1", "environment": "staging", "licensed_vcpu": 16}],
            ),
            private_pem,
        )
        r5 = c.post("/api/v1/system/license", headers=headers, json={"license_content": bad_env_lic})
        assert r5.status_code == 400
        assert "environment" in r5.json()["detail"].lower()


def test_non_superadmin_cannot_upload_or_view_history(client: TestClient, ed25519_keys):
    """Verify regular users get 403 on upload and history, while status GET is allowed."""
    with client as c:
        admin_headers = _get_superadmin_headers(c)
        create_resp = c.post(
            "/api/v1/users",
            headers=admin_headers,
            json={
                "name": "bob",
                "email": "bob@example.com",
                "password": "password123",
                "is_superadmin": False,
            },
        )
        assert create_resp.status_code in (200, 201)

        bob_login = c.post(
            "/api/v1/auth/login",
            json={"username": "bob", "password": "password123"},
        )
        bob_headers = {"Authorization": f"Bearer {bob_login.json()['access_token']}"}

        status_resp = c.get("/api/v1/system/license", headers=bob_headers)
        assert status_resp.status_code == 200

        upload_resp = c.post(
            "/api/v1/system/license",
            headers=bob_headers,
            json={"license_content": "{}"},
        )
        assert upload_resp.status_code == 403

        hist_resp = c.get("/api/v1/system/license/history", headers=bob_headers)
        assert hist_resp.status_code == 403

        del_resp = c.delete("/api/v1/system/license", headers=bob_headers)
        assert del_resp.status_code == 403


@pytest.mark.asyncio
async def test_db_tampering_detected_on_read(client: TestClient, ed25519_keys):
    """Verify direct DB tampering of raw_license is detected as status='invalid' on read."""
    private_pem, _ = ed25519_keys
    with client as c:
        headers = _get_superadmin_headers(c)
        inst_id = _get_installation_id(c, headers)
        raw = sign_license_payload(_build_payload(license_id="LIC-DB-1", installation_id=inst_id), private_pem)
        resp = c.post("/api/v1/system/license", headers=headers, json={"license_content": raw})
        assert resp.status_code == 200

        engine = get_engine()
        async with AsyncSession(engine) as session:
            row = (await session.exec(select(EnterpriseLicense).where(EnterpriseLicense.is_active == True))).first()  # noqa: E712
            assert row is not None
            doc = json.loads(row.raw_license)
            doc["payload"]["clusters"][0]["licensed_vcpu"] = 99999
            row.raw_license = json.dumps(doc)
            session.add(row)
            await session.commit()

        status_resp = c.get("/api/v1/system/license", headers=headers)
        assert status_resp.status_code == 200
        assert status_resp.json()["status"] == "invalid"


@pytest.mark.asyncio
async def test_effective_edition_follows_active_and_expired_license(client: TestClient, ed25519_keys):
    """Verify active license sets edition='enterprise' and >30d expired license falls back to 'community'."""
    private_pem, _ = ed25519_keys
    settings.edition = "community"

    with client as c:
        headers = _get_superadmin_headers(c)
        inst_id = _get_installation_id(c, headers)

        # Initially community
        assert c.get("/feature-flags").json()["edition"] == "community"

        # Upload active enterprise license -> effective edition becomes enterprise
        active_lic = sign_license_payload(
            _build_payload(license_id="LIC-EFF-1", days_valid=60, installation_id=inst_id),
            private_pem,
        )
        up_resp = c.post("/api/v1/system/license", headers=headers, json={"license_content": active_lic})
        assert up_resp.status_code == 200
        assert up_resp.json()["deployment_edition"] == "enterprise"
        assert c.get("/feature-flags").json()["edition"] == "enterprise"
        assert c.get("/api/v1/auth/_license").json()["edition"] == "enterprise"

        # Accept enterprise license as admin
        accept_resp = c.post("/api/v1/auth/_accept-license", headers=headers)
        assert accept_resp.status_code == 200
        assert accept_resp.json()["license_accepted"] is True
        assert accept_resp.json()["license_accepted_edition"] == "enterprise"

        # Simulate license expired 10 days ago (within 30-day cure period -> still enterprise)
        exp_10d_lic = sign_license_payload(
            _build_payload(license_id="LIC-EFF-1", days_valid=-10, days_offset=-100, installation_id=inst_id),
            private_pem,
        )
        engine = get_engine()
        async with AsyncSession(engine) as session:
            row = (await session.exec(select(EnterpriseLicense).where(EnterpriseLicense.is_active == True))).first()  # noqa: E712
            row.raw_license = exp_10d_lic
            session.add(row)
            await session.commit()

        assert c.get("/feature-flags").json()["edition"] == "enterprise"
        assert c.get("/api/v1/system/license", headers=headers).json()["status"] == "expired"

        # Simulate license expired 31 days ago (beyond 30-day cure period -> falls back to community)
        exp_31d_lic = sign_license_payload(
            _build_payload(license_id="LIC-EFF-1", days_valid=-31, days_offset=-100, installation_id=inst_id),
            private_pem,
        )
        async with AsyncSession(engine) as session:
            row = (await session.exec(select(EnterpriseLicense).where(EnterpriseLicense.is_active == True))).first()  # noqa: E712
            row.raw_license = exp_31d_lic
            session.add(row)
            await session.commit()

        assert c.get("/feature-flags").json()["edition"] == "community"
        assert c.get("/api/v1/auth/_license").json()["edition"] == "community"
        assert c.get("/api/v1/auth/me", headers=headers).json()["license_accepted"] is False


def test_fleet_overview_shows_alert_when_license_expiring_within_90_days(client: TestClient, ed25519_keys):
    """Verify /api/v1/fleet/_overview includes a license warning when expiring within 90 days."""
    private_pem, _ = ed25519_keys
    with client as c:
        headers = _get_superadmin_headers(c)
        inst_id = _get_installation_id(c, headers)
        lic = sign_license_payload(
            _build_payload(license_id="LIC-90D", days_valid=45, installation_id=inst_id),
            private_pem,
        )
        up_resp = c.post("/api/v1/system/license", headers=headers, json={"license_content": lic})
        assert up_resp.status_code == 200
        assert up_resp.json()["status"] == "expiring_soon"

        fleet_resp = c.get("/api/v1/fleet/_overview", headers=headers)
        assert fleet_resp.status_code == 200
        actions = fleet_resp.json()["data"]["actions_required"]
        lic_actions = [a for a in actions if a["category"] == "license"]
        assert len(lic_actions) == 1
        assert lic_actions[0]["severity"] == "warning"
        assert lic_actions[0]["target_route"] == "/system/license"
        assert "expires in" in lic_actions[0]["title"].lower()


def test_delete_uploaded_license(client: TestClient, ed25519_keys):
    """Verify DELETE /api/v1/system/license removes the active license and reverts edition."""
    private_pem, _ = ed25519_keys
    settings.edition = "community"
    with client as c:
        headers = _get_superadmin_headers(c)
        inst_id = _get_installation_id(c, headers)

        lic = sign_license_payload(
            _build_payload(license_id="LIC-DEL-1", days_valid=180, installation_id=inst_id),
            private_pem,
        )
        up_resp = c.post("/api/v1/system/license", headers=headers, json={"license_content": lic})
        assert up_resp.status_code == 200
        assert c.get("/feature-flags").json()["edition"] == "enterprise"

        del_resp = c.delete("/api/v1/system/license", headers=headers)
        assert del_resp.status_code == 200
        assert del_resp.json()["status"] == "missing"
        assert del_resp.json()["installation_id"] == inst_id
        assert c.get("/feature-flags").json()["edition"] == "community"


@pytest.mark.asyncio
async def test_cluster_compliance_and_delete_by_id(client: TestClient, ed25519_keys):
    """Verify cluster compliance (vCPU & environment) and deleting a specific license by ID."""
    private_pem, _ = ed25519_keys
    with client as c:
        headers = _get_superadmin_headers(c)
        inst_id = _get_installation_id(c, headers)

        engine = get_engine()
        async with AsyncSession(engine) as session:
            c1 = K8sCluster(
                name="prod-k8s",
                title="Prod K8s",
                environment=K8sClusterEnvironment.PRODUCTION,
            )
            c2 = K8sCluster(
                name="test-k8s",
                title="Test K8s",
                environment=K8sClusterEnvironment.TESTING,
            )
            session.add(c1)
            session.add(c2)
            await session.commit()
            await session.refresh(c1)
            await session.refresh(c2)

            session.add(
                K8sClusterStatus(
                    k8s_cluster_id=c1.id,
                    cluster_uid="k8s-uid-prod",
                    status="online",
                    cpu_total=128.0,
                )
            )
            session.add(
                K8sClusterStatus(
                    k8s_cluster_id=c2.id,
                    cluster_uid="k8s-uid-test",
                    status="online",
                    cpu_total=64.0,  # Exceeds 32 licensed below
                )
            )
            await session.commit()

        lic_prod = sign_license_payload(
            _build_payload(
                license_id="LIC-PROD",
                installation_id=inst_id,
                clusters=[{"cluster_id": "k8s-uid-prod", "environment": "production", "licensed_vcpu": 128}],
            ),
            private_pem,
        )
        lic_test = sign_license_payload(
            _build_payload(
                license_id="LIC-TEST",
                installation_id=inst_id,
                clusters=[{"cluster_id": "k8s-uid-test", "environment": "testing", "licensed_vcpu": 32}],
            ),
            private_pem,
        )
        assert c.post("/api/v1/system/license", headers=headers, json={"license_content": lic_prod}).status_code == 200
        up2 = c.post("/api/v1/system/license", headers=headers, json={"license_content": lic_test})
        assert up2.status_code == 200

        managed = {m["name"]: m for m in up2.json()["managed_clusters"]}
        assert managed["prod-k8s"]["compliance_status"] == "compliant"
        assert managed["test-k8s"]["compliance_status"] == "over_capacity"

        # Fleet overview should report the over_capacity alert
        fleet_actions = c.get("/api/v1/fleet/_overview", headers=headers).json()["data"]["actions_required"]
        assert any("exceeds licensed vcpu capacity" in a["title"].lower() for a in fleet_actions)

        # Delete only LIC-TEST by DB ID -> LIC-PROD remains active
        test_lic_db_id = next(l["id"] for l in up2.json()["licenses"] if l["license_id"] == "LIC-TEST")
        del_one = c.delete(f"/api/v1/system/license/{test_lic_db_id}", headers=headers)
        assert del_one.status_code == 200
        assert len(del_one.json()["licenses"]) == 1
        assert del_one.json()["licenses"][0]["license_id"] == "LIC-PROD"


def test_license_utilization_by_environment(client: TestClient, ed25519_keys):
    """Verify GET /api/v1/system/license/utilization aggregates per-cluster allocations across all 4 environments."""
    import asyncio
    from citadel.service.k8s_cluster.model import K8sCluster, K8sClusterEnvironment, K8sClusterStatus, K8sClusterType

    private_pem, _ = ed25519_keys
    with client as c:
        headers = _get_superadmin_headers(c)
        inst_id = _get_installation_id(c, headers)

        # Seed clusters in each of the 4 environments with known cpu_total and cpu_allocated
        async def _seed_clusters():
            engine = get_engine()
            async with AsyncSession(engine) as session:
                c_prod = K8sCluster(
                    name="util-prod-1",
                    title="Prod 1",
                    type=K8sClusterType.IN_CLUSTER,
                    environment=K8sClusterEnvironment.PRODUCTION,
                )
                c_dev = K8sCluster(
                    name="util-dev-1",
                    title="Dev 1",
                    type=K8sClusterType.IN_CLUSTER,
                    environment=K8sClusterEnvironment.DEVELOPMENT,
                )
                c_test = K8sCluster(
                    name="util-test-1",
                    title="Test 1",
                    type=K8sClusterType.IN_CLUSTER,
                    environment=K8sClusterEnvironment.TESTING,
                )
                c_dr = K8sCluster(
                    name="util-dr-1",
                    title="DR 1",
                    type=K8sClusterType.IN_CLUSTER,
                    environment=K8sClusterEnvironment.DISASTER_RECOVERY,
                )
                session.add_all([c_prod, c_dev, c_test, c_dr])
                await session.commit()
                await session.refresh(c_prod)
                await session.refresh(c_dev)
                await session.refresh(c_test)
                await session.refresh(c_dr)

                session.add_all([
                    K8sClusterStatus(k8s_cluster_id=c_prod.id, cluster_uid="uid-prod-1", status="online", cpu_total=60.0, cpu_allocated=24.5),
                    K8sClusterStatus(k8s_cluster_id=c_dev.id, cluster_uid="uid-dev-1", status="online", cpu_total=35.0, cpu_allocated=12.0),
                    K8sClusterStatus(k8s_cluster_id=c_test.id, cluster_uid="uid-test-1", status="online", cpu_total=16.0, cpu_allocated=4.0),
                    K8sClusterStatus(k8s_cluster_id=c_dr.id, cluster_uid="uid-dr-1", status="online", cpu_total=80.0, cpu_allocated=10.0),
                ])
                await session.commit()

        asyncio.run(_seed_clusters())

        # Before license upload -> licensed_vcpu is None and 4 environments returned
        resp_empty = c.get("/api/v1/system/license/utilization", headers=headers)
        assert resp_empty.status_code == 200
        empty_data = resp_empty.json()
        assert empty_data["licensed_vcpu"] is None
        assert len(empty_data["environments"]) == 4

        # Upload license with per-cluster allocations across all 4 environments
        lic = sign_license_payload(
            _build_payload(
                license_id="LIC-UTIL-1",
                installation_id=inst_id,
                clusters=[
                    {"cluster_id": "uid-prod-1", "environment": "production", "licensed_vcpu": 100},
                    {"cluster_id": "uid-dev-1", "environment": "development", "licensed_vcpu": 30},
                    {"cluster_id": "uid-test-1", "environment": "testing", "licensed_vcpu": 20},
                    {"cluster_id": "uid-dr-1", "environment": "disaster_recovery", "licensed_vcpu": 100},
                ],
            ),
            private_pem,
        )
        up_resp = c.post("/api/v1/system/license", headers=headers, json={"license_content": lic})
        assert up_resp.status_code == 200

        util_resp = c.get("/api/v1/system/license/utilization", headers=headers)
        assert util_resp.status_code == 200
        util = util_resp.json()
        assert util["licensed_vcpu"] == 250

        by_env = {e["environment"]: e for e in util["environments"]}
        assert by_env["production"]["allocated_vcpu"] == 100.0
        assert by_env["production"]["used_vcpu"] == 60.0
        assert by_env["production"]["allocated_pod_vcpu"] == 24.5
        assert by_env["production"]["exceeded"] is False
        assert by_env["production"]["cluster_count"] == 1

        assert by_env["development"]["allocated_vcpu"] == 30.0
        assert by_env["development"]["used_vcpu"] == 35.0
        assert by_env["development"]["allocated_pod_vcpu"] == 12.0
        assert by_env["development"]["exceeded"] is True
        assert by_env["development"]["cluster_count"] == 1

        assert by_env["testing"]["allocated_vcpu"] == 20.0
        assert by_env["testing"]["used_vcpu"] == 16.0
        assert by_env["testing"]["allocated_pod_vcpu"] == 4.0
        assert by_env["testing"]["exceeded"] is False
        assert by_env["testing"]["cluster_count"] == 1

        assert by_env["disaster_recovery"]["allocated_vcpu"] == 100.0
        assert by_env["disaster_recovery"]["used_vcpu"] == 80.0
        assert by_env["disaster_recovery"]["allocated_pod_vcpu"] == 10.0
        assert by_env["disaster_recovery"]["exceeded"] is False
        assert by_env["disaster_recovery"]["cluster_count"] == 1

