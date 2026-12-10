# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import time
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from citadel.config import settings


def _make_jwt(user_id: int, email: str) -> str:
    payload = {
        "sub": email,
        "user_id": user_id,
        "exp": time.time() + 3600,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def _create_test_users(client: TestClient) -> dict[str, dict]:
    old_auth = settings.enable_auth
    settings.enable_auth = False
    try:
        users = {}
        specs = [
            ("admin", "admin-apikey", "admin-apikey@test.local", True, True),
            ("user1", "user1-apikey", "user1-apikey@test.local", False, True),
            ("user2", "user2-apikey", "user2-apikey@test.local", False, True),
        ]
        for key, name, email, is_superadmin, is_active in specs:
            resp = client.post(
                "/api/v1/users",
                json={
                    "name": name,
                    "title": name,
                    "email": email,
                    "password": "testpassword123",
                    "is_superadmin": is_superadmin,
                    "is_active": is_active,
                },
            )
            assert resp.status_code == 200, resp.text
            data = resp.json()["data"]
            data["jwt"] = _make_jwt(data["id"], data["email"])
            users[key] = data
        return users
    finally:
        settings.enable_auth = old_auth


def test_api_key_crud_and_one_time_reveal(client: TestClient):
    """Creating an API key returns the raw key once; listing never exposes raw key or hash."""
    users = _create_test_users(client)
    old_auth = settings.enable_auth
    settings.enable_auth = True
    try:
        u1_headers = {"Authorization": f"Bearer {users['user1']['jwt']}"}
        u2_headers = {"Authorization": f"Bearer {users['user2']['jwt']}"}

        # Create API key for user1
        resp = client.post(
            "/api/v1/api-keys",
            json={"name": "claude-desktop", "read_only": False},
            headers=u1_headers,
        )
        assert resp.status_code == 200, resp.text
        created = resp.json()["data"]
        assert created["name"] == "claude-desktop"
        assert created["read_only"] is False
        assert created["is_active"] is True
        assert created["user_id"] == users["user1"]["id"]
        assert created["api_key"].startswith("ctd_")
        assert created["key_prefix"] == created["api_key"][:12]
        assert "key_hash" not in created

        # Duplicate name for same user should fail
        dup_resp = client.post(
            "/api/v1/api-keys",
            json={"name": "claude-desktop", "read_only": True},
            headers=u1_headers,
        )
        assert dup_resp.status_code in (400, 409, 422), dup_resp.text

        # Same name for a different user should succeed
        u2_resp = client.post(
            "/api/v1/api-keys",
            json={"name": "claude-desktop", "read_only": True},
            headers=u2_headers,
        )
        assert u2_resp.status_code == 200, u2_resp.text

        # List user1 keys: never expose api_key or key_hash
        list_resp = client.get("/api/v1/api-keys", headers=u1_headers)
        assert list_resp.status_code == 200, list_resp.text
        items = list_resp.json()["data"]
        assert len(items) == 1
        assert items[0]["id"] == created["id"]
        assert items[0]["key_prefix"] == created["key_prefix"]
        assert "api_key" not in items[0]
        assert "key_hash" not in items[0]

        # Update API key (toggle read_only & rename)
        upd_resp = client.put(
            f"/api/v1/api-keys/{created['id']}",
            json={"name": "cursor-ide", "read_only": True, "is_active": False},
            headers=u1_headers,
        )
        assert upd_resp.status_code == 200, upd_resp.text
        updated = upd_resp.json()["data"]
        assert updated["name"] == "cursor-ide"
        assert updated["read_only"] is True
        assert updated["is_active"] is False

        # Delete API key
        del_resp = client.delete(f"/api/v1/api-keys/{created['id']}", headers=u1_headers)
        assert del_resp.status_code == 200, del_resp.text

        list_after = client.get("/api/v1/api-keys", headers=u1_headers)
        assert list_after.status_code == 200
        assert len(list_after.json()["data"]) == 0
    finally:
        settings.enable_auth = old_auth


def test_api_key_user_isolation_and_superadmin(client: TestClient):
    """Regular users can only access their own keys; superadmins can manage all keys."""
    users = _create_test_users(client)
    old_auth = settings.enable_auth
    settings.enable_auth = True
    try:
        u1_headers = {"Authorization": f"Bearer {users['user1']['jwt']}"}
        u2_headers = {"Authorization": f"Bearer {users['user2']['jwt']}"}
        admin_headers = {"Authorization": f"Bearer {users['admin']['jwt']}"}

        resp = client.post(
            "/api/v1/api-keys",
            json={"name": "u1-secret"},
            headers=u1_headers,
        )
        assert resp.status_code == 200
        u1_key_id = resp.json()["data"]["id"]

        # User 2 cannot list user 1's key even with ?all=true
        u2_list = client.get("/api/v1/api-keys?all=true", headers=u2_headers)
        assert u2_list.status_code == 200
        assert all(k["user_id"] == users["user2"]["id"] for k in u2_list.json()["data"])

        # User 2 cannot update or delete user 1's key
        assert (
            client.put(
                f"/api/v1/api-keys/{u1_key_id}",
                json={"is_active": False},
                headers=u2_headers,
            ).status_code
            in (403, 404)
        )
        assert (
            client.delete(
                f"/api/v1/api-keys/{u1_key_id}",
                headers=u2_headers,
            ).status_code
            in (403, 404)
        )

        # Superadmin can list all keys with ?all=true and revoke user 1's key
        admin_list = client.get("/api/v1/api-keys?all=true", headers=admin_headers)
        assert admin_list.status_code == 200
        assert any(k["id"] == u1_key_id for k in admin_list.json()["data"])

        admin_revoke = client.put(
            f"/api/v1/api-keys/{u1_key_id}",
            json={"is_active": False},
            headers=admin_headers,
        )
        assert admin_revoke.status_code == 200
        assert admin_revoke.json()["data"]["is_active"] is False
    finally:
        settings.enable_auth = old_auth


def test_api_key_authentication_and_read_only(client: TestClient):
    """API keys authenticate Bearer & X-API-Key, track last_used_at, and enforce read_only/expiry/revocation."""
    users = _create_test_users(client)
    old_auth = settings.enable_auth
    settings.enable_auth = True
    try:
        u1_headers = {"Authorization": f"Bearer {users['user1']['jwt']}"}

        # Create normal key
        rw_resp = client.post(
            "/api/v1/api-keys",
            json={"name": "rw-key", "read_only": False},
            headers=u1_headers,
        )
        assert rw_resp.status_code == 200
        rw_data = rw_resp.json()["data"]
        rw_key = rw_data["api_key"]

        # Create read-only key
        ro_resp = client.post(
            "/api/v1/api-keys",
            json={"name": "ro-key", "read_only": True},
            headers=u1_headers,
        )
        assert ro_resp.status_code == 200
        ro_key = ro_resp.json()["data"]["api_key"]

        # Create expired key
        past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        exp_resp = client.post(
            "/api/v1/api-keys",
            json={"name": "exp-key", "expires_at": past},
            headers=u1_headers,
        )
        assert exp_resp.status_code == 200
        exp_key = exp_resp.json()["data"]["api_key"]

        # 1. Authenticate via Authorization: Bearer ctd_...
        me_resp = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {rw_key}"},
        )
        assert me_resp.status_code == 200, me_resp.text
        assert me_resp.json()["email"] == users["user1"]["email"]

        # 2. Authenticate via X-API-Key header
        me_x_resp = client.get(
            "/api/v1/auth/me",
            headers={"X-API-Key": rw_key},
        )
        assert me_x_resp.status_code == 200, me_x_resp.text

        # Verify last_used_at is populated
        keys_list = client.get("/api/v1/api-keys", headers=u1_headers).json()["data"]
        rw_listed = next(k for k in keys_list if k["id"] == rw_data["id"])
        assert rw_listed["last_used_at"] is not None

        # 3. Read-only key allows GET, blocks mutating HTTP methods
        assert (
            client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {ro_key}"},
            ).status_code
            == 200
        )
        assert (
            client.put(
                "/api/v1/auth/me",
                json={"display_name": "Hacked"},
                headers={"Authorization": f"Bearer {ro_key}"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/api-keys",
                json={"name": "nested"},
                headers={"Authorization": f"Bearer {ro_key}"},
            ).status_code
            == 403
        )

        # 4. Expired or invalid keys return 401
        assert (
            client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {exp_key}"},
            ).status_code
            == 401
        )
        assert (
            client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer ctd_invalid_key_12345"},
            ).status_code
            == 401
        )

        # 5. Revoked key returns 401
        client.put(
            f"/api/v1/api-keys/{rw_data['id']}",
            json={"is_active": False},
            headers=u1_headers,
        )
        assert (
            client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {rw_key}"},
            ).status_code
            == 401
        )
    finally:
        settings.enable_auth = old_auth
