# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from fastapi.testclient import TestClient
from citadel.config import settings
from citadel.fw.auth import get_password_hash


@pytest.fixture(autouse=True)
def setup_settings():
    """Enable auth for all tests."""
    old_enable_auth = settings.enable_auth
    settings.enable_auth = True
    yield
    settings.enable_auth = old_enable_auth


def _get_superadmin_headers(c: TestClient) -> dict:
    """Login as admin superuser and return authorization headers."""
    login_resp = c.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "password123"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_local_login_success(client: TestClient):
    """Verify successful local login returns a bearer token."""
    with client as c:
        response = c.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "password123"},
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"


def test_local_login_failure(client: TestClient):
    """Verify login with wrong password returns 401."""
    with client as c:
        _get_superadmin_headers(c)
        response = c.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "wrongpassword"},
        )
        assert response.status_code == 401
        assert "Invalid credentials" in response.json()["detail"]


def test_user_me_with_local_token(client: TestClient):
    """Verify /auth/me returns current user info with redacted password."""
    with client as c:
        headers = _get_superadmin_headers(c)

        response = c.get("/api/v1/auth/me", headers=headers)
        assert response.status_code == 200
        assert response.json()["name"] == "admin"
        # Ensure password is redacted (not in schema or filtered)
        assert response.json()["password"] == "__REDACTED__"


def test_feature_flags_oidc_disabled(client: TestClient):
    """Verify feature flags show oidc_enabled=False and has_users=False on empty DB."""
    old_issuer = settings.oidc_issuer
    settings.oidc_issuer = None
    try:
        response = client.get("/feature-flags")
        assert response.status_code == 200
        data = response.json()
        assert data["oidc_enabled"] is False
        assert data["has_users"] is False
    finally:
        settings.oidc_issuer = old_issuer


def test_feature_flags_oidc_enabled(client: TestClient):
    """Verify feature flags show oidc_enabled=True when issuer is set."""
    old_issuer = settings.oidc_issuer
    settings.oidc_issuer = "http://mock-issuer"
    try:
        response = client.get("/feature-flags")
        assert response.status_code == 200
        assert response.json()["oidc_enabled"] is True
    finally:
        settings.oidc_issuer = old_issuer


def test_first_local_login_creates_superadmin_when_no_users(client: TestClient):
    """First local login on an empty database should create that user as superadmin."""
    with client as c:
        flags_resp = c.get("/feature-flags")
        assert flags_resp.status_code == 200
        assert flags_resp.json()["has_users"] is False

        # Any username/password creates the first superadmin user
        login_resp = c.post(
            "/api/v1/auth/login",
            json={"username": "firstadmin", "password": "anypassword"},
        )
        assert login_resp.status_code == 200
        token = login_resp.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        me_resp = c.get("/api/v1/auth/me", headers=headers)
        assert me_resp.status_code == 200
        assert me_resp.json()["name"] == "firstadmin"
        assert me_resp.json()["is_superadmin"] is True

        # Feature flags should now report has_users=True
        flags_after = c.get("/feature-flags")
        assert flags_after.status_code == 200
        assert flags_after.json()["has_users"] is True

        # Subsequent login with a non-existent user must fail with 401
        fail_resp = c.post(
            "/api/v1/auth/login",
            json={"username": "seconduser", "password": "anypassword"},
        )
        assert fail_resp.status_code == 401


def test_first_local_login_with_custom_email(client: TestClient):
    """First local login should store the user-provided email address when given."""
    with client as c:
        login_resp = c.post(
            "/api/v1/auth/login",
            json={
                "username": "firstadmin",
                "password": "anypassword",
                "email": "admin@example.com",
            },
        )
        assert login_resp.status_code == 200
        token = login_resp.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        me_resp = c.get("/api/v1/auth/me", headers=headers)
        assert me_resp.status_code == 200
        assert me_resp.json()["name"] == "firstadmin"
        assert me_resp.json()["email"] == "admin@example.com"
        assert me_resp.json()["is_superadmin"] is True


def test_first_local_login_rejects_invalid_email(client: TestClient):
    """First local login should reject an invalid email address with 422."""
    with client as c:
        resp = c.post(
            "/api/v1/auth/login",
            json={
                "username": "firstadmin",
                "password": "anypassword",
                "email": "not-an-email",
            },
        )
        assert resp.status_code == 422

        flags_resp = c.get("/feature-flags")
        assert flags_resp.status_code == 200
        assert flags_resp.json()["has_users"] is False


def test_first_local_login_rejects_empty_credentials(client: TestClient):
    """Empty username or password on an empty DB must fail with 400 and not create a user."""
    with client as c:
        for payload in [
            {"username": "   ", "password": "password123"},
            {"username": "admin", "password": ""},
        ]:
            resp = c.post("/api/v1/auth/login", json=payload)
            assert resp.status_code == 400

        flags_resp = c.get("/feature-flags")
        assert flags_resp.status_code == 200
        assert flags_resp.json()["has_users"] is False


def test_user_management_crud(client: TestClient):
    """Verify full CRUD lifecycle for user management as superadmin."""
    with client as c:
        headers = _get_superadmin_headers(c)

        # Create user
        response = c.post(
            "/api/v1/users",
            json={
                "name": "newuser",
                "title": "New User",
                "email": "newuser@example.com",
                "password": "password123",
                "display_name": "New User",
            },
            headers=headers,
        )
        assert response.status_code == 200
        user_data = response.json()["data"]
        user_id = user_data["id"]
        assert "picture" not in user_data
        assert user_data["password"] == "__REDACTED__"

        # List users
        response = c.get("/api/v1/users", headers=headers)
        assert response.status_code == 200
        users = response.json()["data"]
        assert any(u["name"] == "newuser" for u in users)
        for u in users:
            assert "picture" not in u
            assert u["password"] == "__REDACTED__"

        # Update user
        response = c.put(
            f"/api/v1/users/{user_id}",
            json={"display_name": "Updated User"},
            headers=headers,
        )
        assert response.status_code == 200
        assert "picture" not in response.json()["data"]
        assert response.json()["data"]["password"] == "__REDACTED__"

        # Get individual user
        response = c.get(f"/api/v1/users/{user_id}", headers=headers)
        assert response.status_code == 200
        assert "picture" not in response.json()["data"]
        assert response.json()["data"]["password"] == "__REDACTED__"

        # Delete user
        headers.update({"X-RESOURCE-NAME": "newuser"})
        response = c.delete(f"/api/v1/users/{user_id}", headers=headers)
        assert response.status_code == 200


def test_non_superadmin_cannot_manage_users(client: TestClient):
    """Non-superadmin users should get 403 when trying to manage users."""
    with client as c:
        admin_headers = _get_superadmin_headers(c)

        # Create a regular (non-superadmin) user
        response = c.post(
            "/api/v1/users",
            json={
                "name": "regularuser",
                "title": "Regular User",
                "email": "regular@example.com",
                "password": "password123",
                "display_name": "Regular User",
            },
            headers=admin_headers,
        )
        assert response.status_code == 200

        # Login as regular user
        login_resp = c.post(
            "/api/v1/auth/login",
            json={"username": "regularuser", "password": "password123"},
        )
        assert login_resp.status_code == 200
        regular_token = login_resp.json()["access_token"]
        regular_headers = {"Authorization": f"Bearer {regular_token}"}

        # Regular user should NOT be able to create users
        response = c.post(
            "/api/v1/users",
            json={
                "name": "anotheruser",
                "title": "Another User",
                "email": "another@example.com",
                "password": "password123",
            },
            headers=regular_headers,
        )
        assert response.status_code == 403


def test_cannot_delete_final_admin_by_default_and_deleted_user_logged_out(client: TestClient):
    """Deleting the final admin is blocked by default, and deleting a user invalidates their token."""
    old_flag = settings.allow_delete_final_admin
    settings.allow_delete_final_admin = False
    try:
        with client as c:
            admin_headers = _get_superadmin_headers(c)
            me_resp = c.get("/api/v1/auth/me", headers=admin_headers)
            assert me_resp.status_code == 200
            admin_id = me_resp.json()["id"]

            # Attempt to delete the only admin -> blocked with 400
            del_resp = c.delete(
                f"/api/v1/users/{admin_id}",
                headers={**admin_headers, "X-RESOURCE-NAME": "admin"},
            )
            assert del_resp.status_code == 400
            assert "final admin" in del_resp.json()["detail"].lower()

            # Create a second superadmin
            create_resp = c.post(
                "/api/v1/users",
                json={
                    "name": "admin2",
                    "title": "Second Admin",
                    "email": "admin2@example.com",
                    "password": "password123",
                    "is_superadmin": True,
                },
                headers=admin_headers,
            )
            assert create_resp.status_code == 200
            admin2_id = create_resp.json()["data"]["id"]

            # Login as admin2 (simulating another session/browser)
            login2_resp = c.post(
                "/api/v1/auth/login",
                json={"username": "admin2", "password": "password123"},
            )
            assert login2_resp.status_code == 200
            admin2_headers = {"Authorization": f"Bearer {login2_resp.json()['access_token']}"}

            # Now deleting admin1 succeeds because admin2 exists
            del1_resp = c.delete(
                f"/api/v1/users/{admin_id}",
                headers={**admin_headers, "X-RESOURCE-NAME": "admin"},
            )
            assert del1_resp.status_code == 200

            # Deleted user's token is rejected with 401 on next request
            next_req = c.get("/api/v1/auth/me", headers=admin_headers)
            assert next_req.status_code == 401

            # Trying to delete admin2 (now the final admin) is blocked
            del2_resp = c.delete(
                f"/api/v1/users/{admin2_id}",
                headers={**admin2_headers, "X-RESOURCE-NAME": "admin2"},
            )
            assert del2_resp.status_code == 400
    finally:
        settings.allow_delete_final_admin = old_flag


def test_allow_delete_final_admin_when_enabled(client: TestClient):
    """Deleting the final admin succeeds when allow_delete_final_admin is True."""
    old_flag = settings.allow_delete_final_admin
    settings.allow_delete_final_admin = True
    try:
        with client as c:
            admin_headers = _get_superadmin_headers(c)
            admin_id = c.get("/api/v1/auth/me", headers=admin_headers).json()["id"]

            del_resp = c.delete(
                f"/api/v1/users/{admin_id}",
                headers={**admin_headers, "X-RESOURCE-NAME": "admin"},
            )
            assert del_resp.status_code == 200

            # Token is immediately invalid on next request
            assert c.get("/api/v1/auth/me", headers=admin_headers).status_code == 401
    finally:
        settings.allow_delete_final_admin = old_flag


def test_deleted_regular_user_logged_out_on_next_request(client: TestClient):
    """Deleting a regular user invalidates their active session on any subsequent request."""
    with client as c:
        admin_headers = _get_superadmin_headers(c)

        # Create regular user
        create_resp = c.post(
            "/api/v1/users",
            json={
                "name": "tempuser",
                "title": "Temp User",
                "email": "temp@example.com",
                "password": "password123",
                "is_superadmin": False,
            },
            headers=admin_headers,
        )
        assert create_resp.status_code == 200
        temp_user_id = create_resp.json()["data"]["id"]

        # Regular user logs in (simulating a separate browser/session)
        login_resp = c.post(
            "/api/v1/auth/login",
            json={"username": "tempuser", "password": "password123"},
        )
        assert login_resp.status_code == 200
        temp_headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

        # Confirm regular user session works before deletion
        assert c.get("/api/v1/auth/me", headers=temp_headers).status_code == 200
        assert c.get("/api/v1/projects", headers=temp_headers).status_code == 200

        # Admin deletes the regular user
        del_resp = c.delete(
            f"/api/v1/users/{temp_user_id}",
            headers={**admin_headers, "X-RESOURCE-NAME": "tempuser"},
        )
        assert del_resp.status_code == 200

        # Regular user's next requests fail with 401 (logged out)
        me_after = c.get("/api/v1/auth/me", headers=temp_headers)
        assert me_after.status_code == 401
        assert "User not found" in me_after.json()["detail"]

        projects_after = c.get("/api/v1/projects", headers=temp_headers)
        assert projects_after.status_code == 401
        assert "User not found" in projects_after.json()["detail"]


def test_deleted_user_with_multiple_sessions_all_invalidated(client: TestClient):
    """All active tokens/sessions for a deleted user are rejected with 401."""
    with client as c:
        admin_headers = _get_superadmin_headers(c)

        create_resp = c.post(
            "/api/v1/users",
            json={
                "name": "multisession",
                "title": "Multi Session User",
                "email": "multi@example.com",
                "password": "password123",
                "is_superadmin": False,
            },
            headers=admin_headers,
        )
        assert create_resp.status_code == 200
        user_id = create_resp.json()["data"]["id"]

        # Simulate two separate browser sessions
        session1 = c.post(
            "/api/v1/auth/login",
            json={"username": "multisession", "password": "password123"},
        )
        session2 = c.post(
            "/api/v1/auth/login",
            json={"username": "multisession", "password": "password123"},
        )
        headers1 = {"Authorization": f"Bearer {session1.json()['access_token']}"}
        headers2 = {"Authorization": f"Bearer {session2.json()['access_token']}"}

        assert c.get("/api/v1/auth/me", headers=headers1).status_code == 200
        assert c.get("/api/v1/auth/me", headers=headers2).status_code == 200

        # Delete the user
        del_resp = c.delete(
            f"/api/v1/users/{user_id}",
            headers={**admin_headers, "X-RESOURCE-NAME": "multisession"},
        )
        assert del_resp.status_code == 200

        # Both sessions are immediately rejected with 401
        assert c.get("/api/v1/auth/me", headers=headers1).status_code == 401
        assert c.get("/api/v1/auth/me", headers=headers2).status_code == 401
