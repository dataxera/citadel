# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def admin_headers():
    """Return empty headers when auth is disabled in test mode."""
    return {}


@pytest.fixture
def smtp_config_data():
    """Return a valid SMTP configuration payload."""
    return {
        "name": "test-smtp",
        "title": "Test SMTP",
        "host": "smtp.example.com",
        "port": 587,
        "username": "mailer@example.com",
        "password": "supersecretpassword",
        "from_email": "noreply@example.com",
        "from_name": "Citadel Notifications",
        "encryption": "starttls",
        "verify_ssl": True,
    }


def test_create_smtp_config(client: TestClient, smtp_config_data, admin_headers):
    """Test creating a valid SMTP configuration and redacting its password."""
    response = client.post("/api/v1/smtp_configs", json=smtp_config_data, headers=admin_headers)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["name"] == "test-smtp"
    assert data["host"] == "smtp.example.com"
    assert data["port"] == 587
    assert data["from_email"] == "noreply@example.com"
    assert data["encryption"] == "starttls"
    assert data["verify_ssl"] is True
    assert data["password"] == "__REDACTED__"


def test_update_smtp_config_preserve_and_change_password(
    client: TestClient, smtp_config_data, admin_headers
):
    """Test updating SMTP config while preserving, changing, and clearing password."""
    resp = client.post("/api/v1/smtp_configs", json=smtp_config_data, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    config_id = resp.json()["data"]["id"]

    # 1. Update without changing password
    update_data = {
        **smtp_config_data,
        "title": "Updated Test SMTP",
        "password": "__REDACTED__",
    }
    resp = client.put(f"/api/v1/smtp_configs/{config_id}", json=update_data, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["title"] == "Updated Test SMTP"
    assert resp.json()["data"]["password"] == "__REDACTED__"

    verify_resp = client.post(
        f"/api/v1/smtp_configs/{config_id}/_verify-encrypted",
        json={"password": "supersecretpassword"},
        headers=admin_headers,
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json() is True

    # 2. Update with a new password
    resp = client.put(
        f"/api/v1/smtp_configs/{config_id}",
        json={**update_data, "password": "newsecretpassword"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["password"] == "__REDACTED__"

    verify_resp = client.post(
        f"/api/v1/smtp_configs/{config_id}/_verify-encrypted",
        json={"password": "newsecretpassword"},
        headers=admin_headers,
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json() is True

    # 3. Clear password
    resp = client.put(
        f"/api/v1/smtp_configs/{config_id}",
        json={**update_data, "password": "__CLEAR__"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    verify_resp = client.post(
        f"/api/v1/smtp_configs/{config_id}/_verify-encrypted",
        json={"password": "newsecretpassword"},
        headers=admin_headers,
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json() is False


def test_create_invalid_host(client: TestClient, smtp_config_data, admin_headers):
    """Test creating SMTP config with empty or scheme-prefixed host fails with 422."""
    smtp_config_data["host"] = "   "
    response = client.post("/api/v1/smtp_configs", json=smtp_config_data, headers=admin_headers)
    assert response.status_code == 422

    smtp_config_data["host"] = "smtp://smtp.example.com"
    response = client.post("/api/v1/smtp_configs", json=smtp_config_data, headers=admin_headers)
    assert response.status_code == 422


def test_create_invalid_port(client: TestClient, smtp_config_data, admin_headers):
    """Test creating SMTP config with out-of-range port fails with 422."""
    for bad_port in (0, -1, 65536):
        payload = {**smtp_config_data, "port": bad_port}
        response = client.post("/api/v1/smtp_configs", json=payload, headers=admin_headers)
        assert response.status_code == 422


def test_create_invalid_from_email(client: TestClient, smtp_config_data, admin_headers):
    """Test creating SMTP config with invalid sender email fails with 422."""
    for bad_email in ("", "not-an-email", "user@", "@domain.com", "a b@domain.com"):
        payload = {**smtp_config_data, "from_email": bad_email}
        response = client.post("/api/v1/smtp_configs", json=payload, headers=admin_headers)
        assert response.status_code == 422


def test_create_invalid_encryption(client: TestClient, smtp_config_data, admin_headers):
    """Test creating SMTP config with unsupported encryption mode fails with 422."""
    smtp_config_data["encryption"] = "invalid_mode"
    response = client.post("/api/v1/smtp_configs", json=smtp_config_data, headers=admin_headers)
    assert response.status_code == 422


def test_test_connection_starttls_success(client: TestClient, admin_headers):
    """Test _test-connection succeeds for STARTTLS with mocked smtplib.SMTP."""
    mock_server = MagicMock()
    with patch("citadel.service.smtp_config.views.smtplib.SMTP", return_value=mock_server) as mock_smtp:
        response = client.post(
            "/api/v1/smtp_configs/_test-connection",
            json={
                "host": "smtp.example.com",
                "port": 587,
                "username": "user@example.com",
                "password": "secret",
                "encryption": "starttls",
                "verify_ssl": True,
            },
            headers=admin_headers,
        )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "success"
    mock_smtp.assert_called_once_with("smtp.example.com", 587, timeout=5)
    mock_server.starttls.assert_called_once()
    mock_server.login.assert_called_once_with("user@example.com", "secret")
    mock_server.noop.assert_called_once()
    mock_server.quit.assert_called_once()


def test_test_connection_ssl_success(client: TestClient, admin_headers):
    """Test _test-connection succeeds for SSL/TLS with mocked smtplib.SMTP_SSL."""
    mock_server = MagicMock()
    with patch("citadel.service.smtp_config.views.smtplib.SMTP_SSL", return_value=mock_server) as mock_smtp_ssl:
        response = client.post(
            "/api/v1/smtp_configs/_test-connection",
            json={
                "host": "smtp.example.com",
                "port": 465,
                "encryption": "tls",
                "verify_ssl": False,
            },
            headers=admin_headers,
        )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "success"
    mock_smtp_ssl.assert_called_once()
    mock_server.noop.assert_called_once()
    mock_server.quit.assert_called_once()


def test_test_connection_uses_saved_password(client: TestClient, smtp_config_data, admin_headers):
    """Test _test-connection decrypts stored password when __REDACTED__ is sent with config_id."""
    create_resp = client.post("/api/v1/smtp_configs", json=smtp_config_data, headers=admin_headers)
    assert create_resp.status_code == 200
    config_id = create_resp.json()["data"]["id"]

    mock_server = MagicMock()
    with patch("citadel.service.smtp_config.views.smtplib.SMTP", return_value=mock_server):
        response = client.post(
            "/api/v1/smtp_configs/_test-connection",
            json={
                "config_id": config_id,
                "host": "smtp.example.com",
                "port": 587,
                "username": "mailer@example.com",
                "password": "__REDACTED__",
                "encryption": "starttls",
                "verify_ssl": True,
            },
            headers=admin_headers,
        )
    assert response.status_code == 200, response.text
    mock_server.login.assert_called_once_with("mailer@example.com", "supersecretpassword")


def test_test_connection_failure(client: TestClient, admin_headers):
    """Test _test-connection returns 422 cleanly when SMTP connection fails."""
    response = client.post(
        "/api/v1/smtp_configs/_test-connection",
        json={
            "host": "127.0.0.1",
            "port": 58700,
            "encryption": "none",
        },
        headers=admin_headers,
    )
    assert response.status_code == 422
    assert "connection" in response.text.lower() or "refused" in response.text.lower()


def test_test_connection_missing_host(client: TestClient, admin_headers):
    """Test _test-connection returns 422 when host is missing."""
    response = client.post(
        "/api/v1/smtp_configs/_test-connection",
        json={"port": 587, "encryption": "starttls"},
        headers=admin_headers,
    )
    assert response.status_code == 422


def test_test_connection_routes_through_project_probe(
    client: TestClient, test_project, admin_headers
):
    """Test _test-connection delegates to citadel-probe when project_id is provided."""
    from unittest.mock import AsyncMock

    mock_resp = {
        "status": "success",
        "message": "Successfully connected from cluster",
        "latency_ms": 15,
    }
    with patch(
        "citadel.service.smtp_config.views.probe_smtp",
        new_callable=AsyncMock,
        return_value=mock_resp,
    ) as mock_probe:
        response = client.post(
            "/api/v1/smtp_configs/_test-connection",
            json={
                "host": "smtp.internal",
                "port": 587,
                "encryption": "starttls",
                "project_id": test_project["id"],
            },
            headers=admin_headers,
        )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "success"
    mock_probe.assert_awaited_once()


def test_test_connection_invalid_project_id(client: TestClient, admin_headers):
    """Test _test-connection returns 422 when project_id does not exist."""
    response = client.post(
        "/api/v1/smtp_configs/_test-connection",
        json={
            "host": "smtp.internal",
            "port": 587,
            "encryption": "starttls",
            "project_id": 999999,
        },
        headers=admin_headers,
    )
    assert response.status_code == 422
    assert "not found" in response.text.lower()
