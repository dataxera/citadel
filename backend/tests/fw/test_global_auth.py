# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
import jwt
import time
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock
from citadel.config import settings
from citadel.fw.auth import User


@pytest.fixture(autouse=True)
def manage_auth_setting():
    """Save and restore auth-related settings around each test."""
    old_enable_auth = settings.enable_auth
    old_oidc_issuer = settings.oidc_issuer
    old_oidc_client_id = settings.oidc_client_id
    old_oidc_client_secret = settings.oidc_client_secret
    old_jwt_secret = settings.jwt_secret
    old_admin_user = settings.default_admin_username
    old_admin_pass = settings.default_admin_password
    settings.jwt_secret = "a_very_long_secret_key_for_testing_purposes_only_32_bytes"
    settings.default_admin_username = "admin"
    settings.default_admin_password = "password123"
    yield
    settings.enable_auth = old_enable_auth
    settings.oidc_issuer = old_oidc_issuer
    settings.oidc_client_id = old_oidc_client_id
    settings.oidc_client_secret = old_oidc_client_secret
    settings.jwt_secret = old_jwt_secret
    settings.default_admin_username = old_admin_user
    settings.default_admin_password = old_admin_pass


def _get_superadmin_headers(c: TestClient) -> dict:
    """Login as admin superuser and return authorization headers."""
    login_resp = c.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "password123"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_accessible_without_auth(client: TestClient):
    """Health endpoint should be accessible even if auth is enabled."""
    settings.enable_auth = True
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_protected_endpoint_returns_401_no_token(client: TestClient):
    """Protected endpoints should return 401 when no token is provided."""
    settings.enable_auth = True
    response = client.get("/api/v1/projects")
    assert response.status_code == 401
    assert "Not authenticated" in response.text


def test_protected_endpoint_accessible_with_token(
    client: TestClient, test_cluster: dict
):
    """Protected endpoints should return 401 for a valid token but non-existent user."""
    settings.enable_auth = True
    token_payload = {"sub": "test@example.com", "user_id": 1, "exp": time.time() + 3600}
    token = jwt.encode(token_payload, settings.jwt_secret, algorithm="HS256")

    # Create a project (auth disabled by conftest default)
    client.post(
        "/api/v1/projects",
        json={"name": "p1", "title": "P1", "k8s_cluster_id": test_cluster["id"]},
    )

    # Now enable auth and try with token for non-existent user
    settings.enable_auth = True
    headers = {"Authorization": f"Bearer {token}"}
    response = client.get("/api/v1/projects", headers=headers)
    assert response.status_code == 401
    assert "User not found" in response.text


def test_auth_endpoints_exempt(client: TestClient):
    """Auth login and callback endpoints should be accessible without a token."""
    settings.enable_auth = True
    settings.oidc_issuer = "http://mock-issuer"
    settings.oidc_client_id = "mock-client-id"
    settings.oidc_client_secret = "mock-client-secret"

    mock_discovery_resp = MagicMock()
    mock_discovery_resp.status_code = 200
    mock_discovery_resp.json.return_value = {
        "authorization_endpoint": "http://mock-issuer/auth",
        "token_endpoint": "http://mock-issuer/token",
    }

    with patch("httpx.AsyncClient.get", return_value=mock_discovery_resp):
        response = client.get(
            "/api/v1/auth/login",
            params={"redirect_url": "http://localhost/callback"},
            follow_redirects=False,
        )
        assert response.status_code == 307

    mock_token_resp = MagicMock()
    mock_token_resp.status_code = 200
    mock_id_token = jwt.encode(
        {"email": "test@example.com", "name": "Test User"},
        "a_very_long_secret_key_for_testing_purposes_only_32_bytes",
        algorithm="HS256",
    )
    mock_token_resp.json.return_value = {"id_token": mock_id_token}

    with patch("httpx.AsyncClient.get", return_value=mock_discovery_resp), patch(
        "httpx.AsyncClient.post", return_value=mock_token_resp
    ):
        response = client.post(
            "/api/v1/auth/callback",
            params={"code": "abc", "redirect_url": "http://localhost/callback"},
        )
        assert response.status_code != 401


def test_auth_callback_prompts_registration_and_first_user_is_admin(client: TestClient):
    """OIDC callback for a new user should prompt for username and make the first user superadmin."""
    settings.enable_auth = True
    settings.oidc_issuer = "http://mock-issuer"
    settings.oidc_client_id = "mock-client-id"
    settings.oidc_client_secret = "mock-client-secret"

    mock_discovery_resp = MagicMock()
    mock_discovery_resp.status_code = 200
    mock_discovery_resp.json.return_value = {
        "authorization_endpoint": "http://mock-issuer/auth",
        "token_endpoint": "http://mock-issuer/token",
    }

    mock_token_resp = MagicMock()
    mock_token_resp.status_code = 200
    mock_id_token = jwt.encode(
        {
            "email": "newuser@example.com",
            "preferred_username": "suggested_name",
            "name": "New User",
        },
        "a_very_long_secret_key_for_testing_purposes_only_32_bytes",
        algorithm="HS256",
    )
    mock_token_resp.json.return_value = {"id_token": mock_id_token}

    with patch("httpx.AsyncClient.get", return_value=mock_discovery_resp), patch(
        "httpx.AsyncClient.post", return_value=mock_token_resp
    ):
        response = client.post(
            "/api/v1/auth/callback",
            params={"code": "abc", "redirect_url": "http://localhost/callback"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["requires_registration"] is True
        assert data["suggested_username"] == "suggested_name"
        assert data["is_first_user"] is True
        assert data["access_token"] is None
        registration_token = data["registration_token"]

    # Complete registration with a custom chosen username (not preferred_username)
    reg_resp = client.post(
        "/api/v1/auth/oidc/register",
        json={"registration_token": registration_token, "username": "chosen_admin"},
    )
    assert reg_resp.status_code == 200
    token_data = reg_resp.json()
    assert "access_token" in token_data

    # Verify user was created with chosen username and is_superadmin=True
    me_resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token_data['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "newuser@example.com"
    assert me_resp.json()["name"] == "chosen_admin"
    assert me_resp.json()["is_superadmin"] is True

    # Subsequent OIDC login for existing user should return access_token directly
    with patch("httpx.AsyncClient.get", return_value=mock_discovery_resp), patch(
        "httpx.AsyncClient.post", return_value=mock_token_resp
    ):
        login_again = client.post(
            "/api/v1/auth/callback",
            params={"code": "def", "redirect_url": "http://localhost/callback"},
        )
        assert login_again.status_code == 200
        again_data = login_again.json()
        assert again_data["requires_registration"] is False
        assert again_data["access_token"] is not None


def test_auth_oidc_register_handles_username_conflict_and_non_admin(client: TestClient):
    """OIDC registration should reject taken usernames with 409 and not grant superadmin to subsequent users."""
    with client as c:
        settings.enable_auth = True
        admin_headers = _get_superadmin_headers(c)

        # Pre-create a user that will conflict, authenticated as superadmin
        response = c.post(
            "/api/v1/users",
            json={
                "name": "conflicted",
                "title": "Existing User",
                "email": "existing@example.com",
                "password": "password123",
            },
            headers=admin_headers,
        )
        assert response.status_code == 200

        settings.oidc_issuer = "http://mock-issuer"
        settings.oidc_client_id = "mock-client-id"
        settings.oidc_client_secret = "mock-client-secret"

        mock_discovery_resp = MagicMock()
        mock_discovery_resp.status_code = 200
        mock_discovery_resp.json.return_value = {
            "authorization_endpoint": "http://mock-issuer/auth",
            "token_endpoint": "http://mock-issuer/token",
        }

        mock_token_resp = MagicMock()
        mock_token_resp.status_code = 200
        mock_id_token = jwt.encode(
            {
                "email": "newuser@example.com",
                "preferred_username": "conflicted",
                "name": "New User",
            },
            "a_very_long_secret_key_for_testing_purposes_only_32_bytes",
            algorithm="HS256",
        )
        mock_token_resp.json.return_value = {"id_token": mock_id_token}

        with patch("httpx.AsyncClient.get", return_value=mock_discovery_resp), patch(
            "httpx.AsyncClient.post", return_value=mock_token_resp
        ):
            response = c.post(
                "/api/v1/auth/callback",
                params={"code": "abc", "redirect_url": "http://localhost/callback"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data["requires_registration"] is True
            assert data["suggested_username"].startswith("conflicted-")
            assert data["suggested_username"].split("-")[1].isdigit()
            assert data["is_first_user"] is False
            registration_token = data["registration_token"]

        # Submitting the conflicting username should fail with 409
        conflict_resp = c.post(
            "/api/v1/auth/oidc/register",
            json={"registration_token": registration_token, "username": "conflicted"},
        )
        assert conflict_resp.status_code == 409

        # Choosing a different username succeeds and creates a non-superadmin user
        reg_resp = c.post(
            "/api/v1/auth/oidc/register",
            json={"registration_token": registration_token, "username": "unique_user"},
        )
        assert reg_resp.status_code == 200
        token_data = reg_resp.json()

        response = c.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token_data['access_token']}"},
        )
        assert response.status_code == 200
        res_data = response.json()
        assert res_data["email"] == "newuser@example.com"
        assert res_data["name"] == "unique_user"
        assert res_data["is_superadmin"] is False


def test_oidc_register_rejects_invalid_tampered_and_replayed_tokens(client: TestClient):
    """OIDC registration must reject forged, expired, wrong-purpose, empty-username, and replayed tokens."""
    with client as c:
        settings.enable_auth = True
        admin_headers = _get_superadmin_headers(c)
        admin_token = admin_headers["Authorization"].split(" ")[1]

        # 1. Malformed token
        resp = c.post(
            "/api/v1/auth/oidc/register",
            json={"registration_token": "not-a-jwt", "username": "attacker"},
        )
        assert resp.status_code == 400

        # 2. Forged token signed with wrong secret
        forged_token = jwt.encode(
            {
                "purpose": "oidc_registration",
                "email": "attacker@example.com",
                "exp": time.time() + 600,
            },
            "wrong-secret-key",
            algorithm="HS256",
        )
        resp = c.post(
            "/api/v1/auth/oidc/register",
            json={"registration_token": forged_token, "username": "attacker"},
        )
        assert resp.status_code == 400

        # 3. Expired registration token
        expired_token = jwt.encode(
            {
                "purpose": "oidc_registration",
                "email": "expired@example.com",
                "exp": time.time() - 60,
            },
            settings.jwt_secret,
            algorithm="HS256",
        )
        resp = c.post(
            "/api/v1/auth/oidc/register",
            json={"registration_token": expired_token, "username": "expireduser"},
        )
        assert resp.status_code == 400

        # 4. Token confusion: normal access token cannot be used as registration_token
        resp = c.post(
            "/api/v1/auth/oidc/register",
            json={"registration_token": admin_token, "username": "confused"},
        )
        assert resp.status_code == 400

        # 5. Valid registration token with empty/whitespace username
        valid_token = jwt.encode(
            {
                "purpose": "oidc_registration",
                "email": "valid@example.com",
                "display_name": "Valid User",
                "exp": time.time() + 600,
            },
            settings.jwt_secret,
            algorithm="HS256",
        )
        resp = c.post(
            "/api/v1/auth/oidc/register",
            json={"registration_token": valid_token, "username": "   "},
        )
        assert resp.status_code == 400

        # 6. Complete registration once, then replay the same token -> 409
        first_reg = c.post(
            "/api/v1/auth/oidc/register",
            json={"registration_token": valid_token, "username": "validuser"},
        )
        assert first_reg.status_code == 200

        replay_reg = c.post(
            "/api/v1/auth/oidc/register",
            json={"registration_token": valid_token, "username": "validuser2"},
        )
        assert replay_reg.status_code == 409


def test_feature_flags_exempt(client: TestClient):
    """Feature flags endpoint should be accessible even if auth is enabled."""
    settings.enable_auth = True
    response = client.get("/feature-flags")
    assert response.status_code == 200
