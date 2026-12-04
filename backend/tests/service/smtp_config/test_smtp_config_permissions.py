# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient
from citadel.config import settings
from citadel.fw.permission import (
    All,
    Permission,
    Read as FwRead,
    Write as FwWrite,
    List as FwList,
    View as FwView,
    Create as FwCreate,
    Update as FwUpdate,
    Delete as FwDelete,
    Execute as FwExecute,
    check_user_permission,
    _NAME_TO_PERMISSION,
)
from citadel.service.smtp_config.permission import (
    Manage,
    ManageSmtpConfig,
    SmtpConfig,
    Read,
    List,
    View,
    Write,
    Create,
    Update,
    Delete,
    Execute,
    TestConnection,
    ManageSmtpConfigPermission,
    SmtpConfigPermission,
    SmtpConfigRead,
    SmtpConfigList,
    SmtpConfigView,
    SmtpConfigWrite,
    SmtpConfigCreate,
    SmtpConfigUpdate,
    SmtpConfigDelete,
    SmtpConfigExecute,
    SmtpConfigTestConnection,
)


class DummyUser:
    """Mock user class for permission testing."""

    def __init__(self, is_superadmin: bool = False, permissions: list | None = None):
        """Initialize mock user with superadmin status and permissions list."""
        self.is_superadmin = is_superadmin
        self.permissions = permissions


@pytest.fixture(autouse=True)
def setup_settings():
    """Save and restore auth-related settings around each test."""
    old_admin_user = settings.default_admin_username
    old_admin_pass = settings.default_admin_password
    old_enable_auth = settings.enable_auth
    settings.default_admin_username = "admin"
    settings.default_admin_password = "password123"
    yield
    settings.default_admin_username = old_admin_user
    settings.default_admin_password = old_admin_pass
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


def _create_and_login_user(c: TestClient, admin_headers: dict, username: str) -> dict:
    """Create a regular user and return auth headers."""
    user_resp = c.post(
        "/api/v1/users",
        json={
            "name": username,
            "title": "Engineer",
            "email": f"{username}@example.com",
            "password": "password123",
            "display_name": username.capitalize(),
            "is_superadmin": False,
        },
        headers=admin_headers,
    )
    assert user_resp.status_code == 200

    login_resp = c.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "password123"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_smtp_config_permission_hierarchy():
    """Verify SmtpConfig permission classes inherit correctly from All, Permission, and fw classes."""
    assert issubclass(Manage, Permission)
    assert issubclass(Manage, All)

    assert issubclass(Read, Manage)
    assert issubclass(Read, FwRead)
    assert issubclass(List, Read)
    assert issubclass(List, Manage)
    assert issubclass(List, FwList)
    assert issubclass(View, Read)
    assert issubclass(View, Manage)
    assert issubclass(View, FwView)

    assert issubclass(Write, Manage)
    assert not issubclass(Write, Read)
    assert issubclass(Write, FwWrite)
    assert issubclass(Create, Write)
    assert not issubclass(Create, Read)
    assert issubclass(Create, FwCreate)
    assert issubclass(Update, Write)
    assert not issubclass(Update, Read)
    assert issubclass(Update, FwUpdate)
    assert issubclass(Delete, Write)
    assert not issubclass(Delete, Read)
    assert issubclass(Delete, FwDelete)

    assert issubclass(Execute, Manage)
    assert not issubclass(Execute, Read)
    assert issubclass(Execute, FwExecute)
    assert issubclass(TestConnection, Execute)
    assert not issubclass(TestConnection, Read)

    assert ManageSmtpConfig is Manage
    assert ManageSmtpConfigPermission is Manage
    assert SmtpConfig is Manage
    assert SmtpConfigPermission is Manage
    assert SmtpConfigRead is Read
    assert SmtpConfigList is List
    assert SmtpConfigView is View
    assert SmtpConfigWrite is Write
    assert SmtpConfigCreate is Create
    assert SmtpConfigUpdate is Update
    assert SmtpConfigDelete is Delete
    assert SmtpConfigExecute is Execute
    assert SmtpConfigTestConnection is TestConnection


def test_smtp_config_permission_string_registration():
    """Verify that SmtpConfig permission names are registered in _NAME_TO_PERMISSION."""
    assert _NAME_TO_PERMISSION.get("smtp_config:manage") is Manage
    assert _NAME_TO_PERMISSION.get("smtp_config:read") is Read
    assert _NAME_TO_PERMISSION.get("smtp_config:list") is List
    assert _NAME_TO_PERMISSION.get("smtp_config:view") is View
    assert _NAME_TO_PERMISSION.get("smtp_config:write") is Write
    assert _NAME_TO_PERMISSION.get("smtp_config:create") is Create
    assert _NAME_TO_PERMISSION.get("smtp_config:update") is Update
    assert _NAME_TO_PERMISSION.get("smtp_config:delete") is Delete
    assert _NAME_TO_PERMISSION.get("smtp_config:execute") is Execute
    assert _NAME_TO_PERMISSION.get("smtp_config:test_connection") is TestConnection


def test_smtp_config_check_user_permission_rules():
    """Verify check_user_permission evaluates SMTP config service permissions accurately."""
    superadmin = DummyUser(is_superadmin=True)
    assert check_user_permission(superadmin, Manage)
    assert check_user_permission(superadmin, Create)
    assert check_user_permission(superadmin, TestConnection)

    smtp_admin = DummyUser(permissions=[Manage])
    assert check_user_permission(smtp_admin, List)
    assert check_user_permission(smtp_admin, View)
    assert check_user_permission(smtp_admin, Create)
    assert check_user_permission(smtp_admin, Update)
    assert check_user_permission(smtp_admin, Delete)
    assert check_user_permission(smtp_admin, TestConnection)

    smtp_reader = DummyUser(permissions=[Read])
    assert check_user_permission(smtp_reader, List)
    assert check_user_permission(smtp_reader, View)
    assert not check_user_permission(smtp_reader, Create)
    assert not check_user_permission(smtp_reader, Update)
    assert not check_user_permission(smtp_reader, Delete)
    assert not check_user_permission(smtp_reader, TestConnection)

    tester = DummyUser(permissions=[TestConnection])
    assert check_user_permission(tester, TestConnection)
    assert not check_user_permission(tester, List)
    assert not check_user_permission(tester, Create)

    default_user = DummyUser()
    assert check_user_permission(default_user, List)
    assert check_user_permission(default_user, View)
    assert not check_user_permission(default_user, Create)
    assert not check_user_permission(default_user, TestConnection)


def test_smtp_config_endpoints_enforce_permissions(client: TestClient):
    """Verify SMTP config endpoints enforce permissions via HTTP API."""
    settings.enable_auth = True
    with client as c:
        admin_headers = _get_superadmin_headers(c)
        reg_headers = _create_and_login_user(c, admin_headers, "regular_smtp_user")

        smtp_payload = {
            "name": "test-smtp-perm",
            "title": "Test Perm SMTP",
            "host": "smtp.example.com",
            "port": 587,
            "username": "mailer@example.com",
            "password": "supersecretpassword",
            "from_email": "noreply@example.com",
            "encryption": "starttls",
            "verify_ssl": True,
        }

        # 1. Regular user cannot create
        resp = c.post("/api/v1/smtp_configs", json=smtp_payload, headers=reg_headers)
        assert resp.status_code == 403
        assert "Permission denied" in resp.text

        # 2. Superadmin can create
        resp = c.post("/api/v1/smtp_configs", json=smtp_payload, headers=admin_headers)
        assert resp.status_code == 200, resp.text
        config_id = resp.json()["data"]["id"]

        # 3. Regular user can list and view
        assert c.get("/api/v1/smtp_configs", headers=reg_headers).status_code == 200
        assert c.get(f"/api/v1/smtp_configs/{config_id}", headers=reg_headers).status_code == 200

        # 4. Regular user cannot update, test connection, or delete
        assert (
            c.put(
                f"/api/v1/smtp_configs/{config_id}",
                json={**smtp_payload, "title": "Hacked"},
                headers=reg_headers,
            ).status_code
            == 403
        )
        assert (
            c.post(
                "/api/v1/smtp_configs/_test-connection",
                json={"host": "smtp.example.com", "port": 587},
                headers=reg_headers,
            ).status_code
            == 403
        )
        assert c.delete(f"/api/v1/smtp_configs/{config_id}", headers=reg_headers).status_code == 403

        # 5. Superadmin can test connection and delete
        mock_server = MagicMock()
        with patch("citadel.service.smtp_config.views.smtplib.SMTP", return_value=mock_server):
            resp = c.post(
                "/api/v1/smtp_configs/_test-connection",
                json={"host": "smtp.example.com", "port": 587, "encryption": "starttls"},
                headers=admin_headers,
            )
            assert resp.status_code == 200

        resp = c.delete(
            f"/api/v1/smtp_configs/{config_id}",
            headers={"X-RESOURCE-NAME": "test-smtp-perm", **admin_headers},
        )
        assert resp.status_code == 200
