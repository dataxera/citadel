# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from fastapi.testclient import TestClient

from citadel.config import Settings, settings


@pytest.fixture(autouse=True)
def setup_settings():
    """Enable auth and restore edition setting after each test."""
    old_enable_auth = settings.enable_auth
    old_edition = settings.edition
    settings.enable_auth = True
    settings.edition = "community"
    yield
    settings.enable_auth = old_enable_auth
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


def test_settings_edition_validation():
    """Verify Settings.edition normalizes valid values and rejects invalid ones."""
    assert Settings(edition="community").edition == "community"
    assert Settings(edition="ENTERPRISE").edition == "enterprise"
    assert Settings(edition="  Enterprise ").edition == "enterprise"

    with pytest.raises(ValueError, match="edition must be 'community' or 'enterprise'"):
        Settings(edition="invalid")


def test_feature_flags_includes_edition(client: TestClient):
    """Verify /feature-flags returns the configured edition and feature flags."""
    settings.edition = "enterprise"
    resp = client.get("/feature-flags")
    assert resp.status_code == 200
    assert resp.json()["edition"] == "enterprise"
    assert resp.json()["enable_doris_disaggregated"] is False

    settings.edition = "community"
    resp = client.get("/feature-flags")
    assert resp.status_code == 200
    assert resp.json()["edition"] == "community"


def test_feature_flags_doris_disaggregated(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """Verify /feature-flags toggles enable_doris_disaggregated."""
    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    resp = client.get("/feature-flags")
    assert resp.status_code == 200
    assert resp.json()["enable_doris_disaggregated"] is True
    assert "enable_foundationdb" not in resp.json()


def test_get_license_community_and_enterprise(client: TestClient):
    """Verify GET /api/v1/auth/_license returns the right license for each edition."""
    settings.edition = "community"
    comm_resp = client.get("/api/v1/auth/_license")
    assert comm_resp.status_code == 200
    comm_data = comm_resp.json()
    assert comm_data["edition"] == "community"
    assert "AGPLv3" in comm_data["title"]
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in comm_data["content"]

    settings.edition = "enterprise"
    ent_resp = client.get("/api/v1/auth/_license")
    assert ent_resp.status_code == 200
    ent_data = ent_resp.json()
    assert ent_data["edition"] == "enterprise"
    assert "Enterprise License Agreement" in ent_data["title"]
    assert ent_data["version"] == "1.0.0"
    assert "KOSLAB ENTERPRISE LICENSE AGREEMENT" in ent_data["content"]


def test_accept_license_requires_authentication(client: TestClient):
    """Verify POST /api/v1/auth/_accept-license returns 401 without bearer token."""
    with client as c:
        resp = c.post("/api/v1/auth/_accept-license")
        assert resp.status_code == 401


def test_accept_license_superadmin_and_regular_user(client: TestClient):
    """Verify both superadmin and regular users can accept the active license."""
    with client as c:
        admin_headers = _get_superadmin_headers(c)

        me_before = c.get("/api/v1/auth/me", headers=admin_headers)
        assert me_before.status_code == 200
        assert me_before.json()["license_accepted"] is False
        assert me_before.json()["license_accepted_at"] is None
        assert me_before.json()["license_accepted_edition"] is None

        settings.edition = "enterprise"
        accept_resp = c.post("/api/v1/auth/_accept-license", headers=admin_headers)
        assert accept_resp.status_code == 200
        accepted_data = accept_resp.json()
        assert accepted_data["license_accepted"] is True
        assert accepted_data["license_accepted_at"] is not None
        assert accepted_data["license_accepted_edition"] == "enterprise"
        assert accepted_data["password"] == "__REDACTED__"

        me_after = c.get("/api/v1/auth/me", headers=admin_headers)
        assert me_after.status_code == 200
        assert me_after.json()["license_accepted"] is True
        assert me_after.json()["license_accepted_edition"] == "enterprise"

        # Create a regular (non-superadmin) user and verify they can also accept
        create_resp = c.post(
            "/api/v1/users",
            headers=admin_headers,
            json={
                "name": "alice",
                "email": "alice@example.com",
                "password": "password123",
                "is_superadmin": False,
            },
        )
        assert create_resp.status_code in (200, 201)

        alice_login = c.post(
            "/api/v1/auth/login",
            json={"username": "alice", "password": "password123"},
        )
        assert alice_login.status_code == 200
        alice_headers = {"Authorization": f"Bearer {alice_login.json()['access_token']}"}

        settings.edition = "community"
        alice_accept = c.post("/api/v1/auth/_accept-license", headers=alice_headers)
        assert alice_accept.status_code == 200
        assert alice_accept.json()["license_accepted"] is True
        assert alice_accept.json()["license_accepted_edition"] == "community"


def test_edition_change_requires_reacceptance(client: TestClient):
    """Verify switching edition (community <-> enterprise) resets license_accepted on /auth/me."""
    with client as c:
        headers = _get_superadmin_headers(c)

        # Accept under community edition
        settings.edition = "community"
        resp = c.post("/api/v1/auth/_accept-license", headers=headers)
        assert resp.status_code == 200
        assert resp.json()["license_accepted"] is True
        assert resp.json()["license_accepted_edition"] == "community"

        # Switch deployment to enterprise -> /auth/me must report license_accepted=False
        settings.edition = "enterprise"
        me_ent = c.get("/api/v1/auth/me", headers=headers)
        assert me_ent.status_code == 200
        assert me_ent.json()["license_accepted"] is False
        assert me_ent.json()["license_accepted_edition"] == "community"

        # Accept under enterprise
        resp_ent = c.post("/api/v1/auth/_accept-license", headers=headers)
        assert resp_ent.status_code == 200
        assert resp_ent.json()["license_accepted"] is True
        assert resp_ent.json()["license_accepted_edition"] == "enterprise"

        # Switch deployment back to community -> /auth/me must again report license_accepted=False
        settings.edition = "community"
        me_comm = c.get("/api/v1/auth/me", headers=headers)
        assert me_comm.status_code == 200
        assert me_comm.json()["license_accepted"] is False
        assert me_comm.json()["license_accepted_edition"] == "enterprise"
