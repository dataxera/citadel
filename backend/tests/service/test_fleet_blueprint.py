# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine, select

from citadel.config import settings
from citadel.platform_service.base import PlatformService
from citadel.platform_service.hive_metastore.model import HiveMetastorePlatform
from citadel.platform_service.pgsql.model import PgSqlPlatform
from citadel.platform_service.superset.model import SupersetPlatform
from citadel.platform_service.trino.model import TrinoPlatform
from citadel.service.name_tracker.model import NameTracker


def _get_sync_engine():
    """Return a synchronous SQLAlchemy engine for test DB verification."""
    return create_engine(settings.db_uri)


def test_list_blueprints(client: TestClient):
    """GET /api/v1/fleet/_blueprints returns all starter blueprints with steps and presets."""
    resp = client.get("/api/v1/fleet/_blueprints")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]

    ids = {bp["id"] for bp in data}
    assert {"pgsql-starter", "lakehouse-starter", "doris-warehouse", "streaming-starter"} <= ids

    lakehouse = next(bp for bp in data if bp["id"] == "lakehouse-starter")
    assert [s["step_key"] for s in lakehouse["steps"]] == [
        "pgsql_hms",
        "hms",
        "trino",
        "pgsql_superset",
        "superset",
    ]
    assert "dev" in lakehouse["estimated_resources"]
    assert "standard" in lakehouse["estimated_resources"]


def test_blueprints_never_share_postgresql_across_metadata_services(client: TestClient):
    """Ensure airflow, superset, and hive_metastore never reference the same pgsql step."""
    resp = client.get("/api/v1/fleet/_blueprints")
    assert resp.status_code == 200
    for bp in resp.json()["data"]:
        pg_consumers = []
        for step in bp["steps"]:
            if step["service_key"] in ("airflow", "superset", "hive_metastore"):
                wiring = step.get("fk_wiring", {})
                for fk_field in ("database_id", "platform_pgsql_id"):
                    if fk_field in wiring:
                        pg_consumers.append(wiring[fk_field])
        assert len(pg_consumers) == len(set(pg_consumers)), (
            f"Blueprint '{bp['id']}' shares a PostgreSQL instance across metadata services"
        )


def test_provision_blueprint_pgsql_starter_no_deploy(
    client: TestClient, test_project: dict
):
    """Provisioning pgsql-starter with deploy_immediately=False creates PgSqlPlatform without deploying."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "pgsql-starter",
            "project_id": test_project["id"],
            "name_prefix": "demo",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 200, resp.text
    services = resp.json()["data"]["services"]
    assert len(services) == 1
    assert services[0]["service_key"] == "pgsql"
    assert services[0]["name"] == "demo-pg"
    assert services[0]["deployed"] is False

    engine = _get_sync_engine()
    with Session(engine) as session:
        pg = session.exec(
            select(PgSqlPlatform).where(PgSqlPlatform.id == services[0]["id"])
        ).one()
        assert pg.project_id == test_project["id"]
        assert pg.instances == 1
        assert pg.storage_size == "5Gi"


def test_provision_blueprint_lakehouse_wires_fks_and_deploys(
    client: TestClient, test_project: dict
):
    """Provisioning lakehouse-starter wires FKs across all 5 services and enqueues background deploy."""
    with patch(
        "citadel.service.fleet.blueprint_service.celery_app.send_task"
    ) as mock_send_task:
        resp = client.post(
            "/api/v1/fleet/_provision-blueprint",
            json={
                "blueprint_id": "lakehouse-starter",
                "project_id": test_project["id"],
                "name_prefix": "lh",
                "size_preset": "dev",
                "deploy_immediately": True,
            },
        )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    services = data["services"]
    assert [s["service_key"] for s in services] == [
        "pgsql",
        "hive_metastore",
        "trino",
        "pgsql",
        "superset",
    ]
    assert mock_send_task.call_count == 1
    mock_send_task.assert_called_once_with(
        "citadel.tasks.data_platform_tasks.deploy_data_platform_task",
        args=[data["data_platform_id"]],
        countdown=1,
    )

    pg_hms_id, hms_id, trino_id, pg_superset_id, superset_id = [s["id"] for s in services]
    assert pg_hms_id != pg_superset_id

    engine = _get_sync_engine()
    with Session(engine) as session:
        hms = session.exec(
            select(HiveMetastorePlatform).where(HiveMetastorePlatform.id == hms_id)
        ).one()
        assert hms.database_id == pg_hms_id

        trino = session.exec(
            select(TrinoPlatform).where(TrinoPlatform.id == trino_id)
        ).one()
        assert trino.hms_ids == [hms_id]

        superset = session.exec(
            select(SupersetPlatform).where(SupersetPlatform.id == superset_id)
        ).one()
        assert superset.platform_pgsql_id == pg_superset_id
        assert superset.trino_ids == [trino_id]


def test_provision_blueprint_unknown_blueprint(client: TestClient, test_project: dict):
    """Requesting an unknown blueprint_id returns 404."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "nonexistent-blueprint",
            "project_id": test_project["id"],
            "name_prefix": "demo",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 404


def test_provision_blueprint_missing_project(client: TestClient):
    """Requesting provisioning for a non-existent project_id returns 404."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "pgsql-starter",
            "project_id": 999999,
            "name_prefix": "demo",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 404


def test_provision_blueprint_rollback_on_failure(
    client: TestClient, test_project: dict
):
    """If a step fails during provisioning, the entire transaction rolls back cleanly."""
    with patch(
        "citadel.service.fleet.blueprint_service.celery_app.send_task",
        side_effect=RuntimeError("Simulated broker error"),
    ):
        with pytest.raises(RuntimeError, match="Simulated broker error"):
            client.post(
                "/api/v1/fleet/_provision-blueprint",
                json={
                    "blueprint_id": "lakehouse-starter",
                    "project_id": test_project["id"],
                    "name_prefix": "failtest",
                    "size_preset": "dev",
                    "deploy_immediately": True,
                },
            )

    engine = _get_sync_engine()
    with Session(engine) as session:
        pgs = session.exec(
            select(PgSqlPlatform).where(PgSqlPlatform.name == "failtest-hms-pg")
        ).all()
        assert pgs == []


def test_provision_blueprint_name_conflict_returns_409(
    client: TestClient, test_project: dict
):
    """If any generated service name is already in NameTracker, return 409 without creating records."""
    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(NameTracker(name="taken-hms", module="dxc_hive_metastore_platform"))
        session.commit()

    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "lakehouse-starter",
            "project_id": test_project["id"],
            "name_prefix": "taken",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 409
    assert "taken-hms" in resp.json()["detail"]


def test_provision_blueprint_ignores_mismatched_x_project_id_header(
    client: TestClient, test_project: dict
):
    """Services and DataPlatform must use payload.project_id even when X-Project-ID header differs."""
    mismatched_header_project_id = test_project["id"] + 9999
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        headers={"X-Project-ID": str(mismatched_header_project_id)},
        json={
            "blueprint_id": "pgsql-starter",
            "project_id": test_project["id"],
            "name_prefix": "hdrtest",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    pg_id = data["services"][0]["id"]

    engine = _get_sync_engine()
    with Session(engine) as session:
        pg = session.exec(select(PgSqlPlatform).where(PgSqlPlatform.id == pg_id)).one()
        assert pg.project_id == test_project["id"]

    with Session(engine) as session:
        pgs = session.exec(
            select(PgSqlPlatform).where(PgSqlPlatform.name == "taken-hms-pg")
        ).all()
        assert pgs == []
