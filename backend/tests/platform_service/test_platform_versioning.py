# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import timedelta
from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine, select

from citadel.config import settings
from citadel.crypto import decrypt_password
from citadel.fw.model import ts_now
from citadel.platform_service.custom_app.model import CustomAppPlatform
from citadel.platform_service.pgsql.model import PgSqlPlatform, PgSqlPlatformState
from citadel.platform_service.pgsql.service import PgSqlPlatformService
from citadel.platform_service.version import PlatformVersion


def _create_pgsql(client: TestClient, project_id: int, name: str = "pg-ver-test") -> dict:
    resp = client.post(
        "/api/v1/platform/pgsql",
        headers={"X-Project-ID": str(project_id)},
        json={
            "project_id": project_id,
            "name": name,
            "title": "Versioned Postgres",
            "instances": 1,
            "cpu_request": 1.0,
            "cpu_limit": 2.0,
            "mem_request": 1,
            "mem_limit": 2,
            "storage_size": "10Gi",
        },
    )
    assert resp.status_code == 200, resp.json()
    return resp.json()["data"]


def test_version_tracking_on_create_and_update(client: TestClient, test_project: dict):
    """Creating and updating a platform service records version snapshots and changed fields."""
    project_id = test_project["id"]
    pg = _create_pgsql(client, project_id)
    pg_id = pg["id"]

    # Check v1 after create
    ver_resp = client.get(
        f"/api/v1/platform/pgsql/{pg_id}/_versions",
        headers={"X-Project-ID": str(project_id)},
    )
    assert ver_resp.status_code == 200, ver_resp.json()
    versions = ver_resp.json()["data"]
    assert len(versions) == 1
    assert versions[0]["version"] == 1
    assert versions[0]["action"] == "create"
    assert versions[0]["is_current"] is True
    assert versions[0]["snapshot"]["cpu_limit"] == 2.0

    # Update cpu_limit and title
    upd_resp = client.put(
        f"/api/v1/platform/pgsql/{pg_id}",
        headers={"X-Project-ID": str(project_id)},
        json={"title": "Updated Postgres", "cpu_limit": 4.0},
    )
    assert upd_resp.status_code == 200, upd_resp.json()

    ver_resp2 = client.get(
        f"/api/v1/platform/pgsql/{pg_id}/_versions",
        headers={"X-Project-ID": str(project_id)},
    )
    assert ver_resp2.status_code == 200
    versions2 = ver_resp2.json()["data"]
    assert len(versions2) == 2
    assert versions2[0]["version"] == 2
    assert versions2[0]["action"] == "update"
    assert versions2[0]["is_current"] is True
    assert set(versions2[0]["changed_fields"]) >= {"title", "cpu_limit"}
    assert versions2[1]["version"] == 1
    assert versions2[1]["is_current"] is False

    # Inspect single version with diff_from_current
    v1_resp = client.get(
        f"/api/v1/platform/pgsql/{pg_id}/_versions/1",
        headers={"X-Project-ID": str(project_id)},
    )
    assert v1_resp.status_code == 200
    v1_data = v1_resp.json()["data"]
    assert v1_data["version"] == 1
    assert "cpu_limit" in v1_data["diff_from_current"]
    assert v1_data["diff_from_current"]["cpu_limit"]["target"] == 2.0
    assert v1_data["diff_from_current"]["cpu_limit"]["current"] == 4.0


def test_rollback_inactive_service(client: TestClient, test_project: dict):
    """Rolling back an inactive service restores fields and creates a rollback version without deploying."""
    project_id = test_project["id"]
    pg = _create_pgsql(client, project_id, name="pg-rb-inactive")
    pg_id = pg["id"]

    client.put(
        f"/api/v1/platform/pgsql/{pg_id}",
        headers={"X-Project-ID": str(project_id)},
        json={"title": "Changed Title", "cpu_limit": 8.0, "mem_limit": 8},
    )

    with patch.object(
        PgSqlPlatformService, "deploy", new_callable=AsyncMock
    ) as mock_deploy:
        rb_resp = client.post(
            f"/api/v1/platform/pgsql/{pg_id}/_rollback",
            headers={"X-Project-ID": str(project_id)},
            json={"version": 1},
        )
        assert rb_resp.status_code == 200, rb_resp.json()
        body = rb_resp.json()
        assert body["status"] == "success"
        assert body["version"] == 3
        assert body["data"]["title"] == "Versioned Postgres"
        assert body["data"]["cpu_limit"] == 2.0
        assert body["data"]["mem_limit"] == 2
        assert body["data"]["storage_size"] == "10Gi"
        mock_deploy.assert_not_awaited()

    ver_resp = client.get(
        f"/api/v1/platform/pgsql/{pg_id}/_versions",
        headers={"X-Project-ID": str(project_id)},
    )
    versions = ver_resp.json()["data"]
    assert len(versions) == 3
    assert versions[0]["version"] == 3
    assert versions[0]["action"] == "rollback"


def test_rollback_active_service_redeploys(client: TestClient, test_project: dict):
    """Rolling back an active service triggers deploy and poll_status."""
    project_id = test_project["id"]
    pg = _create_pgsql(client, project_id, name="pg-rb-active")
    pg_id = pg["id"]

    # Mark service active in DB
    engine = create_engine(settings.db_uri)
    with Session(engine) as session:
        state = PgSqlPlatformState(platform_id=pg_id, active=True, status="online")
        session.add(state)
        session.commit()

    with (
        patch.object(PgSqlPlatformService, "deploy", new_callable=AsyncMock) as mock_deploy,
        patch.object(PgSqlPlatformService, "poll_status", new_callable=AsyncMock) as mock_poll,
    ):
        upd_resp = client.put(
            f"/api/v1/platform/pgsql/{pg_id}",
            headers={"X-Project-ID": str(project_id)},
            json={"cpu_limit": 6.0},
        )
        assert upd_resp.status_code == 200
        mock_deploy.reset_mock()
        mock_poll.reset_mock()

        rb_resp = client.post(
            f"/api/v1/platform/pgsql/{pg_id}/_rollback",
            headers={"X-Project-ID": str(project_id)},
            json={"version": 1},
        )
        assert rb_resp.status_code == 200, rb_resp.json()
        assert rb_resp.json()["data"]["cpu_limit"] == 2.0
        mock_deploy.assert_awaited_once()
        mock_poll.assert_awaited_once()


def test_rollback_negative_cases(
    client: TestClient, test_project: dict, test_cluster: dict
):
    """Rolling back to a missing version or from another project returns 404."""
    project_id = test_project["id"]
    pg = _create_pgsql(client, project_id, name="pg-rb-neg")
    pg_id = pg["id"]

    # Non-existent version
    resp_missing = client.post(
        f"/api/v1/platform/pgsql/{pg_id}/_rollback",
        headers={"X-Project-ID": str(project_id)},
        json={"version": 999},
    )
    assert resp_missing.status_code == 404

    # Another project
    other_proj = client.post(
        "/api/v1/projects",
        json={
            "name": "other-project",
            "title": "Other Project",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "other.example.com",
        },
    ).json()["data"]

    resp_cross = client.get(
        f"/api/v1/platform/pgsql/{pg_id}/_versions",
        headers={"X-Project-ID": str(other_proj["id"])},
    )
    assert resp_cross.status_code == 404

    resp_cross_rb = client.post(
        f"/api/v1/platform/pgsql/{pg_id}/_rollback",
        headers={"X-Project-ID": str(other_proj["id"])},
        json={"version": 1},
    )
    assert resp_cross_rb.status_code == 404


def test_version_redacts_secrets_and_restores_without_double_encryption(
    client: TestClient, test_project: dict
):
    """Version snapshots redact secrets in API responses and restore original encrypted secrets on rollback."""
    project_id = test_project["id"]
    create_resp = client.post(
        "/api/v1/platform/custom-app",
        headers={"X-Project-ID": str(project_id)},
        json={
            "project_id": project_id,
            "name": "app-secret-ver",
            "title": "Secret App",
            "container_url": "nginx:1.25",
            "port": 8080,
            "env_secrets": {"API_KEY": "secret-v1"},
        },
    )
    assert create_resp.status_code == 200, create_resp.json()
    app_id = create_resp.json()["data"]["id"]

    # Update secret to v2
    upd_resp = client.put(
        f"/api/v1/platform/custom-app/{app_id}",
        headers={"X-Project-ID": str(project_id)},
        json={"env_secrets": {"API_KEY": "secret-v2"}},
    )
    assert upd_resp.status_code == 200, upd_resp.json()

    # Versions API must redact env_secrets
    ver_resp = client.get(
        f"/api/v1/platform/custom-app/{app_id}/_versions",
        headers={"X-Project-ID": str(project_id)},
    )
    assert ver_resp.status_code == 200
    for v in ver_resp.json()["data"]:
        assert v["snapshot"]["env_secrets"]["API_KEY"] == "__REDACTED__"

    # Rollback to v1 and verify plaintext decryption matches secret-v1
    rb_resp = client.post(
        f"/api/v1/platform/custom-app/{app_id}/_rollback",
        headers={"X-Project-ID": str(project_id)},
        json={"version": 1},
    )
    assert rb_resp.status_code == 200, rb_resp.json()
    assert rb_resp.json()["data"]["env_secrets"]["API_KEY"] == "__REDACTED__"

    engine = create_engine(settings.db_uri)
    with Session(engine) as session:
        db_app = session.exec(
            select(CustomAppPlatform).where(CustomAppPlatform.id == app_id)
        ).one()
        assert decrypt_password(db_app.env_secrets["API_KEY"]) == "secret-v1"


def test_version_retention_prunes_expired_versions(
    client: TestClient, test_project: dict, monkeypatch: pytest.MonkeyPatch
):
    """Versions older than platform_version_retention_days are pruned on new version creation."""
    monkeypatch.setattr(settings, "platform_version_retention_days", 365)
    project_id = test_project["id"]
    pg = _create_pgsql(client, project_id, name="pg-retention")
    pg_id = pg["id"]

    # Backdate v1 to 400 days ago
    engine = create_engine(settings.db_uri)
    with Session(engine) as session:
        v1 = session.exec(
            select(PlatformVersion).where(
                PlatformVersion.platform_id == pg_id,
                PlatformVersion.version == 1,
            )
        ).one()
        v1.created = ts_now() - timedelta(days=400)
        session.add(v1)
        session.commit()

    # Trigger an update -> records v2 and prunes v1 (> 365 days)
    upd_resp = client.put(
        f"/api/v1/platform/pgsql/{pg_id}",
        headers={"X-Project-ID": str(project_id)},
        json={"cpu_limit": 4.0},
    )
    assert upd_resp.status_code == 200

    ver_resp = client.get(
        f"/api/v1/platform/pgsql/{pg_id}/_versions",
        headers={"X-Project-ID": str(project_id)},
    )
    versions = ver_resp.json()["data"]
    assert len(versions) == 1
    assert versions[0]["version"] == 2


def test_delete_cleans_up_platform_versions(client: TestClient, test_project: dict):
    """Deleting a platform service removes all its PlatformVersion records."""
    project_id = test_project["id"]
    pg = _create_pgsql(client, project_id, name="pg-del-ver")
    pg_id = pg["id"]

    del_resp = client.delete(
        f"/api/v1/platform/pgsql/{pg_id}",
        headers={
            "X-Project-ID": str(project_id),
            "X-RESOURCE-NAME": "pg-del-ver",
        },
    )
    assert del_resp.status_code == 200

    engine = create_engine(settings.db_uri)
    with Session(engine) as session:
        remaining = session.exec(
            select(PlatformVersion).where(PlatformVersion.platform_id == pg_id)
        ).all()
        assert remaining == []


def test_rollback_endpoint_requires_update_permission_only():
    """Verify _rollback route uses Update permission dependency (not Execute)."""
    router = PgSqlPlatformService.router()
    rollback_routes = [
        r for r in router.routes if getattr(r, "path", "").endswith("/_rollback")
    ]
    assert len(rollback_routes) == 1
    route = rollback_routes[0]
    assert "POST" in route.methods
    update_perm = PgSqlPlatformService.get_permission("update")
    execute_perm = PgSqlPlatformService.get_permission("execute")
    closure_vals = [
        cell.cell_contents
        for d in route.dependencies
        for cell in (getattr(d.dependency, "__closure__", None) or ())
    ]
    assert update_perm in closure_vals
    assert execute_perm not in closure_vals
