# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from fastapi.testclient import TestClient
import pytest


def test_database_source_crud(client: TestClient):
    """Test CRUD for global DatabaseSource."""
    # Create without project_id or X-Project-Id
    resp = client.post(
        "/api/v1/database-sources",
        json={
            "name": "test-db",
            "title": "Test DB",
            "engine": "postgresql",
            "host": "localhost",
            "port": 5432,
            "database": "testdb",
            "login": "user",
            "password": "pass",
        },
    )
    resp.raise_for_status()
    data = resp.json()["data"]
    assert data["name"] == "test-db"
    assert data["engine"] == "postgresql"
    assert data["password"] == "__REDACTED__"
    assert "project_id" not in data
    source_id = data["id"]

    # Read
    resp = client.get(f"/api/v1/database-sources/{source_id}")
    assert resp.status_code == 200
    assert resp.json()["data"]["name"] == "test-db"

    # Update
    resp = client.put(
        f"/api/v1/database-sources/{source_id}",
        json={"title": "Updated DB Title"},
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["title"] == "Updated DB Title"

    # Delete
    resp = client.delete(
        f"/api/v1/database-sources/{source_id}",
        headers={"X-RESOURCE-NAME": "test-db"},
    )
    assert resp.status_code == 200


def test_database_source_test_connection_routes_through_project_probe(
    client: TestClient, test_project
):
    """Test database-sources/_test-connection delegates to citadel-probe probe_tcp."""
    from unittest.mock import AsyncMock, patch

    mock_resp = {
        "status": "success",
        "message": "TCP connection to db.internal:5432 succeeded",
        "latency_ms": 7,
    }
    with patch(
        "citadel.datasource_service.base.probe_tcp",
        new_callable=AsyncMock,
        return_value=mock_resp,
    ) as mock_probe:
        resp = client.post(
            "/api/v1/database-sources/_test-connection",
            json={
                "engine": "postgresql",
                "host": "db.internal",
                "enable_ssl": True,
                "verify_ssl": False,
                "probe_project_id": test_project["id"],
            },
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"
    mock_probe.assert_awaited_once()
    payload = mock_probe.call_args[0][2]
    assert payload["host"] == "db.internal"
    assert payload["port"] == 5432
    assert payload["tls"] is True
    assert payload["verify_ssl"] is False


def test_database_source_test_connection_by_id_routes_through_project_probe(
    client: TestClient, test_project
):
    """Test database-sources/{id}/_test-connection delegates to citadel-probe probe_tcp."""
    from unittest.mock import AsyncMock, patch

    create_resp = client.post(
        "/api/v1/database-sources",
        json={
            "name": "probe-db",
            "title": "Probe DB",
            "engine": "mysql",
            "host": "mysql.internal",
            "port": 3307,
            "database": "appdb",
        },
    )
    create_resp.raise_for_status()
    source_id = create_resp.json()["data"]["id"]

    with patch(
        "citadel.datasource_service.base.probe_tcp",
        new_callable=AsyncMock,
        return_value={"status": "success", "message": "TCP ok", "latency_ms": 5},
    ) as mock_probe:
        resp = client.post(
            f"/api/v1/database-sources/{source_id}/_test-connection",
            json={"probe_project_id": test_project["id"]},
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"
    payload = mock_probe.call_args[0][2]
    assert payload["host"] == "mysql.internal"
    assert payload["port"] == 3307

    client.delete(
        f"/api/v1/database-sources/{source_id}",
        headers={"X-RESOURCE-NAME": "probe-db"},
    )


def test_database_source_test_connection_probe_failure(
    client: TestClient, test_project
):
    """Test database-sources/_test-connection returns 422 when in-cluster probe fails."""
    from unittest.mock import AsyncMock, patch

    with patch(
        "citadel.datasource_service.base.probe_tcp",
        new_callable=AsyncMock,
        return_value={"status": "error", "message": "TCP connection refused", "latency_ms": 4},
    ):
        resp = client.post(
            "/api/v1/database-sources/_test-connection",
            json={
                "engine": "postgresql",
                "host": "db.internal",
                "probe_project_id": test_project["id"],
            },
        )

    assert resp.status_code == 422, resp.text
    assert "TCP connection refused" in resp.text

