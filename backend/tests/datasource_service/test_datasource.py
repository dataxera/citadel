# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, MagicMock, patch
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


ALL_ENGINES = [
    ("postgresql", 5432, "SELECT 1"),
    ("mysql", 3306, "SELECT 1"),
    ("mariadb", 3306, "SELECT 1"),
    ("trino", 8080, "SELECT 1"),
    ("mssql", 1433, "SELECT 1"),
    ("oracle", 1521, "SELECT 1 FROM DUAL"),
    ("mongodb", 27017, "ping"),
]


@pytest.mark.parametrize(
    "engine,default_port,expected_query",
    [
        ("postgresql", 5432, "SELECT 1"),
        ("mysql", 3306, "SELECT 1"),
        ("mariadb", 3306, "SELECT 1"),
        ("mssql", 1433, "SELECT 1"),
        ("oracle", 1521, "SELECT 1 FROM DUAL"),
    ],
)
def test_database_source_direct_probe_sql_engines(
    client: TestClient, engine: str, default_port: int, expected_query: str
):
    """Test direct probe for SQLAlchemy-backed database engines."""
    mock_conn = MagicMock()
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn

    with patch(
        "citadel.datasource_service.database_source.service.create_engine",
        return_value=mock_engine,
    ) as mock_create:
        resp = client.post(
            "/api/v1/database-sources/_test-connection",
            json={
                "engine": engine,
                "host": f"{engine}.internal",
                "database": "appdb",
                "login": "dbuser",
                "password": "dbpassword",
                "enable_ssl": True,
                "verify_ssl": False,
            },
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"
    mock_create.assert_called_once()
    url_arg = mock_create.call_args[0][0]
    assert url_arg.host == f"{engine}.internal"
    assert url_arg.port == default_port
    executed_sql = str(mock_conn.execute.call_args[0][0])
    assert expected_query in executed_sql
    mock_engine.dispose.assert_called_once()


def test_database_source_direct_probe_trino(client: TestClient):
    """Test direct probe for Trino engine."""
    mock_cursor = MagicMock()
    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor

    with patch(
        "citadel.datasource_service.database_source.service.trino.dbapi.connect",
        return_value=mock_conn,
    ) as mock_connect:
        resp = client.post(
            "/api/v1/database-sources/_test-connection",
            json={
                "engine": "trino",
                "host": "trino.internal",
                "database": "hive",
                "schema_name": "analytics",
                "login": "trino_user",
                "password": "trino_password",
                "enable_ssl": True,
                "verify_ssl": True,
            },
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"
    mock_connect.assert_called_once()
    kwargs = mock_connect.call_args.kwargs
    assert kwargs["host"] == "trino.internal"
    assert kwargs["port"] == 8080
    assert kwargs["catalog"] == "hive"
    assert kwargs["schema"] == "analytics"
    assert kwargs["http_scheme"] == "https"
    mock_cursor.execute.assert_called_once_with("SELECT 1")
    mock_conn.close.assert_called_once()


def test_database_source_direct_probe_mongodb(client: TestClient):
    """Test direct probe for MongoDB engine."""
    mock_client = MagicMock()

    with patch(
        "citadel.datasource_service.database_source.service.MongoClient",
        return_value=mock_client,
    ) as mock_mongo:
        resp = client.post(
            "/api/v1/database-sources/_test-connection",
            json={
                "engine": "mongodb",
                "host": "mongo.internal",
                "database": "admin",
                "login": "mongouser",
                "password": "mongopassword",
                "enable_ssl": True,
                "verify_ssl": False,
            },
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"
    kwargs = mock_mongo.call_args.kwargs
    assert kwargs["host"] == "mongo.internal"
    assert kwargs["port"] == 27017
    assert kwargs["tls"] is True
    assert kwargs["tlsAllowInvalidCertificates"] is True
    mock_client.admin.command.assert_called_once_with("ping")
    mock_client.close.assert_called_once()


def test_database_source_direct_probe_negative_cases(client: TestClient):
    """Test direct probe validation and connection failure handling."""
    resp = client.post(
        "/api/v1/database-sources/_test-connection",
        json={"engine": "", "host": "localhost"},
    )
    assert resp.status_code == 422

    resp = client.post(
        "/api/v1/database-sources/_test-connection",
        json={"engine": "invalid-engine", "host": "localhost"},
    )
    assert resp.status_code == 422

    resp = client.post(
        "/api/v1/database-sources/_test-connection",
        json={"engine": "postgresql", "host": ""},
    )
    assert resp.status_code == 422

    with patch(
        "citadel.datasource_service.database_source.service.MongoClient",
        side_effect=RuntimeError("Mongo server selection timeout"),
    ):
        resp = client.post(
            "/api/v1/database-sources/_test-connection",
            json={"engine": "mongodb", "host": "unreachable.internal"},
        )
    assert resp.status_code == 422
    assert "Mongo server selection timeout" in resp.text


@pytest.mark.parametrize("engine,default_port,_query", ALL_ENGINES)
def test_database_source_test_connection_routes_through_project_probe(
    client: TestClient, test_project, engine: str, default_port: int, _query: str
):
    """Test database-sources/_test-connection delegates all engines to citadel-probe probe_db."""
    mock_resp = {
        "status": "success",
        "message": f"Successfully connected to {engine} at db.internal:{default_port}",
        "latency_ms": 7,
    }
    with patch(
        "citadel.datasource_service.base.probe_db",
        new_callable=AsyncMock,
        return_value=mock_resp,
    ) as mock_probe:
        resp = client.post(
            "/api/v1/database-sources/_test-connection",
            json={
                "engine": engine,
                "host": "db.internal",
                "database": "appdb",
                "schema_name": "public",
                "login": "dbuser",
                "password": "dbpassword",
                "enable_ssl": True,
                "verify_ssl": False,
                "probe_project_id": test_project["id"],
            },
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"
    mock_probe.assert_awaited_once()
    payload = mock_probe.call_args[0][2]
    assert payload["engine"] == engine
    assert payload["host"] == "db.internal"
    assert payload["port"] == default_port
    assert payload["database"] == "appdb"
    assert payload["schema_name"] == "public"
    assert payload["login"] == "dbuser"
    assert payload["password"] == "dbpassword"
    assert payload["enable_ssl"] is True
    assert payload["verify_ssl"] is False


def test_database_source_test_connection_by_id_routes_through_project_probe(
    client: TestClient, test_project
):
    """Test database-sources/{id}/_test-connection decrypts stored password and delegates to probe_db."""
    create_resp = client.post(
        "/api/v1/database-sources",
        json={
            "name": "probe-db",
            "title": "Probe DB",
            "engine": "mysql",
            "host": "mysql.internal",
            "port": 3307,
            "database": "appdb",
            "login": "appuser",
            "password": "stored-secret-password",
        },
    )
    create_resp.raise_for_status()
    source_id = create_resp.json()["data"]["id"]

    try:
        with patch(
            "citadel.datasource_service.base.probe_db",
            new_callable=AsyncMock,
            return_value={"status": "success", "message": "MySQL ok", "latency_ms": 5},
        ) as mock_probe:
            resp = client.post(
                f"/api/v1/database-sources/{source_id}/_test-connection",
                json={
                    "password": "__REDACTED__",
                    "probe_project_id": test_project["id"],
                },
            )

        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "success"
        payload = mock_probe.call_args[0][2]
        assert payload["engine"] == "mysql"
        assert payload["host"] == "mysql.internal"
        assert payload["port"] == 3307
        assert payload["password"] == "stored-secret-password"
    finally:
        client.delete(
            f"/api/v1/database-sources/{source_id}",
            headers={"X-RESOURCE-NAME": "probe-db"},
        )


def test_database_source_test_connection_probe_failure(
    client: TestClient, test_project
):
    """Test database-sources/_test-connection returns 422 when in-cluster probe fails."""
    with patch(
        "citadel.datasource_service.base.probe_db",
        new_callable=AsyncMock,
        return_value={"status": "error", "message": "Authentication failed", "latency_ms": 4},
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
    assert "Authentication failed" in resp.text


def test_database_source_test_connection_invalid_probe_project_id(
    client: TestClient
):
    """Test database-sources/_test-connection returns 422 when probe_project_id does not exist."""
    resp = client.post(
        "/api/v1/database-sources/_test-connection",
        json={
            "engine": "postgresql",
            "host": "db.internal",
            "probe_project_id": 999999,
        },
    )
    assert resp.status_code == 422, resp.text

