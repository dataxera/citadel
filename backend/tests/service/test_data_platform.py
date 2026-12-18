# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine, select

from citadel.config import settings
from citadel.platform_service.base import PlatformService
from citadel.platform_service.hive_metastore.model import (
    HiveMetastorePlatform,
    HiveMetastorePlatformState,
)
from citadel.platform_service.pgsql.model import PgSqlPlatform, PgSqlPlatformState
from citadel.platform_service.superset.model import (
    SupersetPlatform,
    SupersetPlatformState,
)
from citadel.platform_service.trino.model import TrinoPlatform, TrinoPlatformState
from citadel.service.data_platform.model import DataPlatform
from citadel.service.name_tracker.model import NameTracker
from citadel.service.s3_storage.model import S3Storage


def _create_s3_storage(name: str) -> int:
    """Insert an S3Storage record for data platform tests and return its ID."""
    engine = _get_sync_engine()
    with Session(engine) as session:
        s3 = S3Storage(
            name=name,
            title=f"S3 {name}",
            region="us-east-1",
            access_key="minioadmin",
            secret_key="minioadmin",
            endpoint_url="http://minio.local:9000",
        )
        session.add(s3)
        session.commit()
        session.refresh(s3)
        return s3.id


def _get_sync_engine():
    """Return a synchronous SQLAlchemy engine for test DB setup/verification."""
    return create_engine(settings.db_uri)


def test_provision_blueprint_creates_data_platform(
    client: TestClient, test_project: dict
):
    """Provisioning a blueprint creates a DataPlatform record and returns its ID and route."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "managed-postgresql",
            "project_id": test_project["id"],
            "name_prefix": "analytics",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    dp_id = data["data_platform_id"]
    assert data["data_platform_route"] == f"/data-platforms/{dp_id}"

    list_resp = client.get("/api/v1/data-platforms")
    assert list_resp.status_code == 200, list_resp.text
    items = list_resp.json()["data"]
    assert any(item["id"] == dp_id and item["name"] == "analytics" for item in items)


def test_data_platform_status_aggregates_services_and_uris(
    client: TestClient, test_project: dict
):
    """GET /api/v1/data-platforms/{id}/_status aggregates live service statuses and quick-access URIs."""
    s3_id = _create_s3_storage("lhstatus-s3")
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "lhstatus",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()["data"]
    dp_id = payload["data_platform_id"]
    services_by_key = {s["step_key"]: s for s in payload["services"]}

    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(
            PgSqlPlatformState(
                platform_id=services_by_key["pgsql_hms"]["id"],
                status="online",
                active=True,
                db_name="hms_db",
                db_user="hms_user",
                extra_data={"load_balancer_ips": ["10.0.0.50"]},
            )
        )
        session.add(
            HiveMetastorePlatformState(
                platform_id=services_by_key["hms"]["id"],
                status="online",
                active=True,
                hms_uri="thrift://lhstatus-hms:9083",
                iceberg_uri="http://lhstatus-hms:8181",
            )
        )
        session.add(
            TrinoPlatformState(
                platform_id=services_by_key["trino"]["id"],
                status="online",
                active=True,
                trino_uri="https://trino.example.com",
            )
        )
        session.add(
            SupersetPlatformState(
                platform_id=services_by_key["superset"]["id"],
                status="pending",
                active=True,
                superset_uri="https://superset.example.com",
            )
        )
        session.commit()

    status_resp = client.get(f"/api/v1/data-platforms/{dp_id}/_status")
    assert status_resp.status_code == 200, status_resp.text
    status_data = status_resp.json()["data"]

    assert status_data["summary"]["total"] == 5
    assert status_data["summary"]["online"] == 3
    assert status_data["summary"]["pending"] == 1
    assert status_data["summary"]["offline"] == 1

    svc_map = {s["step_key"]: s for s in status_data["services"]}
    assert svc_map["pgsql_hms"]["endpoints"] == {"load_balancer": "10.0.0.50:5432"}
    assert "db_name" not in svc_map["pgsql_hms"]["endpoints"]
    assert "db_user" not in svc_map["pgsql_hms"]["endpoints"]
    assert svc_map["hms"]["status"] == "online"
    assert svc_map["hms"]["endpoints"] == {}
    assert svc_map["trino"]["external_url"] == "https://trino.example.com"
    assert svc_map["superset"]["status"] == "pending"
    assert svc_map["superset"]["external_url"] == "https://superset.example.com"

    assert status_data["blueprint"]["id"] == "sql-lakehouse"
    assert status_data["blueprint"]["title"] == "SQL Lakehouse"
    assert status_data["blueprint"]["category"] == "Lakehouse"

    assert svc_map["pgsql_hms"]["internal_endpoints"]["db_name"] == "hms_db"
    assert svc_map["pgsql_hms"]["internal_endpoints"]["db_user"] == "hms_user"
    assert svc_map["hms"]["internal_endpoints"] == {
        "hms_uri": "thrift://lhstatus-hms:9083",
        "iceberg_uri": "http://lhstatus-hms:8181",
    }
    assert svc_map["hms"]["depends_on"] == ["pgsql_hms"]
    assert svc_map["trino"]["depends_on"] == ["hms"]
    assert svc_map["pgsql_hms"]["resources"]["instances"] == 1
    assert svc_map["pgsql_hms"]["resources"]["storage_size"] == "10Gi"
    assert svc_map["pgsql_hms"]["resources"]["cpu_limit"] == 1.0


def test_data_platform_refresh_polls_all_linked_services(
    client: TestClient, test_project: dict
):
    """POST /api/v1/data-platforms/{id}/_refresh polls status of all linked services and returns updated _status."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "managed-postgresql",
            "project_id": test_project["id"],
            "name_prefix": "lhrefresh",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 200, resp.text
    dp_id = resp.json()["data"]["data_platform_id"]

    with patch.object(
        PlatformService, "poll_status", new_callable=AsyncMock
    ) as mock_poll:
        refresh_resp = client.post(f"/api/v1/data-platforms/{dp_id}/_refresh")

    assert refresh_resp.status_code == 200, refresh_resp.text
    assert mock_poll.call_count == 1
    data = refresh_resp.json()["data"]
    assert data["id"] == dp_id
    assert len(data["services"]) == 1


def test_data_platform_deploy_and_decommission_order(
    client: TestClient, test_project: dict
):
    """_deploy initializes deploy_state and enqueues background task; _decommission runs in reverse order."""
    s3_id = _create_s3_storage("lhops-s3")
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "lhops",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
        },
    )
    assert resp.status_code == 200, resp.text
    dp_id = resp.json()["data"]["data_platform_id"]

    with patch(
        "citadel.service.data_platform.service.celery_app.send_task"
    ) as mock_send_task:
        deploy_resp = client.post(f"/api/v1/data-platforms/{dp_id}/_deploy")
        assert deploy_resp.status_code == 200, deploy_resp.text
        deploy_data = deploy_resp.json()["data"]
        assert deploy_data["deploy_state"]["status"] == "in_progress"
        mock_send_task.assert_called_once_with(
            "citadel.tasks.data_platform_tasks.deploy_data_platform_task",
            args=[dp_id],
        )

    status_resp = client.get(f"/api/v1/data-platforms/{dp_id}/_status")
    assert status_resp.status_code == 200
    assert status_resp.json()["data"]["deploy_state"]["status"] == "in_progress"

    with patch(
        "citadel.service.data_platform.service.celery_app.send_task"
    ) as mock_recover:
        resume_resp = client.post(f"/api/v1/data-platforms/{dp_id}/_resume-deploy")
        assert resume_resp.status_code == 200, resume_resp.text
        mock_recover.assert_called_once_with(
            "citadel.tasks.data_platform_tasks.recover_stuck_data_platform_deploy_tasks",
            kwargs={"stale_seconds": 0},
        )

    with patch.object(
        PlatformService, "decommission", new_callable=AsyncMock
    ) as mock_decomm:
        decomm_resp = client.post(f"/api/v1/data-platforms/{dp_id}/_decommission")
        assert decomm_resp.status_code == 200, decomm_resp.text
        assert mock_decomm.await_count == 5
        decomm_names = [s["name"] for s in decomm_resp.json()["data"]["decommissioned"]]
        assert decomm_names == [
            "lhops-superset",
            "lhops-superset-pg",
            "lhops-trino",
            "lhops-hms",
            "lhops-hms-pg",
        ]


@pytest.mark.asyncio
async def test_data_platform_task_waits_for_dependencies_and_skips_completed(
    client: TestClient, test_project: dict
):
    """Background deploy waits for upstream dependencies to be online and skips already-completed steps."""
    from citadel.tasks.data_platform_tasks import _run_deploy_data_platform
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()
    s3_id = _create_s3_storage("taskwait-s3")
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "taskwait",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()["data"]
    dp_id = payload["data_platform_id"]
    services_by_key = {s["step_key"]: s for s in payload["services"]}

    # Mark pgsql_hms already completed & online; other upstream services become online during polling
    engine = _get_sync_engine()
    with Session(engine) as session:
        dp = session.exec(select(DataPlatform).where(DataPlatform.id == dp_id)).one()
        dp.deploy_state = {
            "status": "in_progress",
            "steps": {
                "pgsql_hms": {"status": "completed", "label": "HMS PostgreSQL", "attempts": 1},
                "hms": {"status": "pending", "label": "Hive Metastore", "attempts": 0},
                "trino": {"status": "pending", "label": "Trino Cluster", "attempts": 0},
                "pgsql_superset": {"status": "pending", "label": "Superset PostgreSQL", "attempts": 0},
                "superset": {"status": "pending", "label": "Apache Superset", "attempts": 0},
            },
        }
        session.add(dp)
        session.add(
            PgSqlPlatformState(
                platform_id=services_by_key["pgsql_hms"]["id"],
                status="pending",
                active=True,
            )
        )
        session.add(
            HiveMetastorePlatformState(
                platform_id=services_by_key["hms"]["id"],
                status="online",
                active=True,
                hms_uri="thrift://taskwait-hms:9083",
            )
        )
        session.add(
            PgSqlPlatformState(
                platform_id=services_by_key["pgsql_superset"]["id"],
                status="online",
                active=True,
                db_name="superset",
            )
        )
        session.commit()

    deployed_names: list[str] = []
    hms_pg_poll_count = 0

    async def fake_deploy(self_svc, model):
        deployed_names.append(model.name)
        state = await self_svc.platform_state(model)
        if state:
            state.status = "online"
            state.active = True
        else:
            state = self_svc.state_model(
                platform_id=model.id, status="online", active=True
            )
            self_svc.session.add(state)
        await self_svc.session.flush()

    async def fake_poll_status(self_svc, model):
        nonlocal hms_pg_poll_count
        state = await self_svc.platform_state(model)
        if (
            isinstance(model, PgSqlPlatform)
            and model.id == services_by_key["pgsql_hms"]["id"]
        ):
            hms_pg_poll_count += 1
            if hms_pg_poll_count >= 2 and state:
                state.status = "online"
                state.db_user = "hms"
                state.db_pass = "secret"
                state.db_name = "hms"
                await self_svc.session.flush()

    with (
        patch.object(PlatformService, "deploy", new=fake_deploy),
        patch.object(PlatformService, "poll_status", new=fake_poll_status),
    ):
        await _run_deploy_data_platform(dp_id, poll_interval=0.01, wait_timeout=5.0)

    # pgsql_hms was skipped; hms waited until pgsql_hms polled twice and became online
    assert hms_pg_poll_count >= 2
    assert deployed_names == [
        "taskwait-hms",
        "taskwait-trino",
        "taskwait-superset-pg",
        "taskwait-superset",
    ]

    with Session(engine) as session:
        dp = session.exec(select(DataPlatform).where(DataPlatform.id == dp_id)).one()
        assert dp.deploy_state["status"] == "completed"
        assert all(
            s["status"] == "completed" for s in dp.deploy_state["steps"].values()
        )


@pytest.mark.asyncio
async def test_data_platform_task_tolerates_transient_dependency_error_before_trino(
    client: TestClient, test_project: dict
):
    """Transient dependency error states (e.g. ArgoCD Health: Missing) do not immediately abort Trino."""
    from citadel.platform_service.base import PlatformService
    from citadel.platform_service.hive_metastore.model import HiveMetastorePlatform
    from citadel.tasks.data_platform_tasks import _run_deploy_data_platform
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()
    s3_id = _create_s3_storage("transienterr-s3")

    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "transienterr",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
        },
    )
    assert resp.status_code == 200
    payload = resp.json()["data"]
    dp_id = payload["data_platform_id"]
    services_by_key = {s["step_key"]: s for s in payload["services"]}

    deployed_names: list[str] = []
    hms_poll_count = 0

    async def fake_deploy(self_svc, model):
        deployed_names.append(model.name)
        state = await self_svc.platform_state(model)
        if not state:
            state = self_svc.state_model(
                platform_id=model.id,
                status="pending" if isinstance(model, HiveMetastorePlatform) else "online",
                active=True,
            )
            self_svc.session.add(state)
        else:
            state.status = "pending" if isinstance(model, HiveMetastorePlatform) else "online"
            state.active = True
        await self_svc.session.flush()

    async def fake_poll_status(self_svc, model):
        nonlocal hms_poll_count
        state = await self_svc.platform_state(model)
        if (
            isinstance(model, HiveMetastorePlatform)
            and model.id == services_by_key["hms"]["id"]
            and state
        ):
            hms_poll_count += 1
            if hms_poll_count <= 2:
                state.status = "error"
                state.message = "Sync: OutOfSync, Health: Missing"
            else:
                state.status = "online"
                state.active = True
                state.message = "Sync: Synced, Health: Healthy"
            await self_svc.session.flush()

    with (
        patch.object(PlatformService, "deploy", new=fake_deploy),
        patch.object(PlatformService, "poll_status", new=fake_poll_status),
    ):
        await _run_deploy_data_platform(dp_id, poll_interval=0.01, wait_timeout=5.0)

    assert hms_poll_count >= 3
    assert "transienterr-trino" in deployed_names

    engine = _get_sync_engine()
    with Session(engine) as session:
        dp = session.exec(select(DataPlatform).where(DataPlatform.id == dp_id)).one()
        assert dp.deploy_state["status"] == "completed"


@pytest.mark.asyncio
async def test_recover_stuck_data_platform_deploy_tasks(
    client: TestClient, test_project: dict
):
    """Recovery sweeps re-dispatch stale unlocked in_progress DataPlatform deployments."""
    from citadel.tasks.data_platform_tasks import _recover_stuck_data_platform_deploy_tasks
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "managed-postgresql",
            "project_id": test_project["id"],
            "name_prefix": "recoverdp",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 200
    dp_id = resp.json()["data"]["data_platform_id"]

    engine = _get_sync_engine()
    with Session(engine) as session:
        dp = session.exec(select(DataPlatform).where(DataPlatform.id == dp_id)).one()
        dp.deploy_state = {
            "status": "in_progress",
            "updated_at": "2020-01-01T00:00:00+00:00",
            "steps": {
                "pgsql": {"status": "pending", "label": "CloudNativePG", "attempts": 0}
            },
        }
        session.add(dp)
        session.commit()

    with patch(
        "citadel.tasks.data_platform_tasks.deploy_data_platform_task.delay"
    ) as mock_delay:
        dispatched = await _recover_stuck_data_platform_deploy_tasks(stale_seconds=60)

    assert dispatched == 1
    mock_delay.assert_called_once_with(dp_id)


def test_data_platform_status_not_found(client: TestClient):
    """Requesting status for a non-existent DataPlatform returns 404."""
    resp = client.get("/api/v1/data-platforms/999999/_status")
    assert resp.status_code == 404


def test_delete_data_platform_deletes_linked_services(
    client: TestClient, test_project: dict
):
    """Deleting a DataPlatform deletes all linked services in reverse order and frees their names."""
    s3_id = _create_s3_storage("deltest-s3")
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "deltest",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
        },
    )
    assert resp.status_code == 200, resp.text
    dp_id = resp.json()["data"]["data_platform_id"]

    del_resp = client.delete(
        f"/api/v1/data-platforms/{dp_id}",
        headers={"X-RESOURCE-NAME": "deltest"},
    )
    assert del_resp.status_code == 200, del_resp.text

    engine = _get_sync_engine()
    with Session(engine) as session:
        assert session.exec(select(PgSqlPlatform)).all() == []
        assert session.exec(select(HiveMetastorePlatform)).all() == []
        assert session.exec(select(TrinoPlatform)).all() == []
        assert session.exec(select(SupersetPlatform)).all() == []
        assert session.exec(
            select(NameTracker).where(NameTracker.name == "deltest-hms")
        ).first() is None


def test_delete_data_platform_fails_when_linked_service_active(
    client: TestClient, test_project: dict
):
    """Deleting a DataPlatform fails with 422 if any linked service is still active."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "managed-postgresql",
            "project_id": test_project["id"],
            "name_prefix": "activedp",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    dp_id = data["data_platform_id"]
    pg_id = data["services"][0]["id"]

    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(
            PgSqlPlatformState(platform_id=pg_id, status="online", active=True)
        )
        session.commit()

    del_resp = client.delete(
        f"/api/v1/data-platforms/{dp_id}",
        headers={"X-RESOURCE-NAME": "activedp"},
    )
    assert del_resp.status_code == 422
    with Session(engine) as session:
        assert len(session.exec(select(PgSqlPlatform)).all()) == 1


def test_data_platform_service_maps_include_all_blueprint_services():
    """Every service_key used in BLUEPRINT_CATALOG must be registered in all DataPlatform service maps."""
    from citadel.service.data_platform.service import PLATFORM_SERVICE_MAP as DP_MAP
    from citadel.service.fleet.blueprint_service import PLATFORM_SERVICE_MAP as BP_MAP
    from citadel.service.fleet.blueprints import BLUEPRINT_CATALOG
    from citadel.tasks.data_platform_tasks import _PLATFORM_SERVICE_MAP as TASK_MAP

    blueprint_service_keys = {
        step.service_key
        for bp in BLUEPRINT_CATALOG.values()
        for step in bp.steps
    }
    assert blueprint_service_keys <= set(BP_MAP.keys())
    assert blueprint_service_keys <= set(DP_MAP.keys())
    assert blueprint_service_keys <= set(TASK_MAP.keys())


@pytest.mark.asyncio
async def test_data_platform_task_waits_for_each_service_to_become_online(
    client: TestClient, test_project: dict
):
    """Background deploy waits for each deployed service itself to become online before marking completed."""
    from citadel.tasks.data_platform_tasks import _run_deploy_data_platform
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "managed-postgresql",
            "project_id": test_project["id"],
            "name_prefix": "waiton",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 200, resp.text
    dp_id = resp.json()["data"]["data_platform_id"]

    poll_count = 0

    async def fake_deploy(self_svc, model):
        state = await self_svc.platform_state(model)
        if not state:
            state = self_svc.state_model(
                platform_id=model.id, status="pending", active=True
            )
            self_svc.session.add(state)
        else:
            state.status = "pending"
            state.active = True
        await self_svc.session.flush()

    async def fake_poll_status(self_svc, model):
        nonlocal poll_count
        poll_count += 1
        state = await self_svc.platform_state(model)
        if poll_count >= 2 and state:
            state.status = "online"
            state.active = True
            await self_svc.session.flush()

    with (
        patch.object(PlatformService, "deploy", new=fake_deploy),
        patch.object(PlatformService, "poll_status", new=fake_poll_status),
    ):
        await _run_deploy_data_platform(dp_id, poll_interval=0.01, wait_timeout=5.0)

    assert poll_count >= 2
    engine = _get_sync_engine()
    with Session(engine) as session:
        dp = session.exec(select(DataPlatform).where(DataPlatform.id == dp_id)).one()
        assert dp.deploy_state["status"] == "completed"
        assert dp.deploy_state["steps"]["pgsql"]["status"] == "completed"
        assert dp.deploy_state["steps"]["pgsql"]["message"] == "CloudNativePG is online"


@pytest.mark.asyncio
async def test_data_platform_task_fails_when_service_times_out_waiting_online(
    client: TestClient, test_project: dict
):
    """Background deploy marks step failed and overall status error if a service never becomes online."""
    from citadel.tasks.data_platform_tasks import _run_deploy_data_platform
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "managed-postgresql",
            "project_id": test_project["id"],
            "name_prefix": "waitto",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 200, resp.text
    dp_id = resp.json()["data"]["data_platform_id"]

    async def fake_deploy(self_svc, model):
        state = self_svc.state_model(
            platform_id=model.id, status="pending", active=True
        )
        self_svc.session.add(state)
        await self_svc.session.flush()

    async def fake_poll_status(self_svc, model):
        pass

    with (
        patch.object(PlatformService, "deploy", new=fake_deploy),
        patch.object(PlatformService, "poll_status", new=fake_poll_status),
    ):
        await _run_deploy_data_platform(dp_id, poll_interval=0.01, wait_timeout=0.03)

    engine = _get_sync_engine()
    with Session(engine) as session:
        dp = session.exec(select(DataPlatform).where(DataPlatform.id == dp_id)).one()
        assert dp.deploy_state["status"] == "error"
        assert dp.deploy_state["steps"]["pgsql"]["status"] == "failed"


@pytest.mark.asyncio
async def test_data_platform_task_reports_creating_provisioning_and_completed_phases(
    client: TestClient, test_project: dict
):
    """Deployment task transitions each step through creating, provisioning, and completed phases."""
    from citadel.tasks.data_platform_tasks import _run_deploy_data_platform
    from citadel.tasks.resiliency import clear_memory_locks

    clear_memory_locks()
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "managed-postgresql",
            "project_id": test_project["id"],
            "name_prefix": "phases",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 200, resp.text
    dp_id = resp.json()["data"]["data_platform_id"]

    observed_statuses: list[str] = []
    poll_count = 0
    engine = _get_sync_engine()

    def _record_step_status():
        with Session(engine) as session:
            dp = session.exec(select(DataPlatform).where(DataPlatform.id == dp_id)).one()
            st = dp.deploy_state.get("steps", {}).get("pgsql", {}).get("status")
            if st and (not observed_statuses or observed_statuses[-1] != st):
                observed_statuses.append(st)

    async def fake_deploy(self_svc, model):
        _record_step_status()
        state = self_svc.state_model(
            platform_id=model.id, status="pending", active=True
        )
        self_svc.session.add(state)
        await self_svc.session.flush()

    async def fake_poll_status(self_svc, model):
        nonlocal poll_count
        poll_count += 1
        _record_step_status()
        state = await self_svc.platform_state(model)
        if poll_count >= 2 and state:
            state.status = "online"
            state.active = True
            await self_svc.session.flush()

    with (
        patch.object(PlatformService, "deploy", new=fake_deploy),
        patch.object(PlatformService, "poll_status", new=fake_poll_status),
    ):
        await _run_deploy_data_platform(dp_id, poll_interval=0.01, wait_timeout=5.0)

    _record_step_status()
    assert observed_statuses == ["creating", "provisioning", "completed"]


def test_data_platform_status_includes_airflow_dags_config(
    client: TestClient, test_project: dict
):
    """GET /api/v1/data-platforms/{id}/_status includes Airflow DAGs git-sync config."""
    from citadel.platform_service.airflow.model import AirflowPlatform
    from citadel.service.git_repo.model import GitRepo

    s3_id = _create_s3_storage("afdags-s3")
    engine = _get_sync_engine()
    with Session(engine) as session:
        repo = GitRepo(
            name="airflow-dags-repo",
            title="Airflow DAGs Repo",
            url="https://git.example.com/team/dags.git",
        )
        session.add(repo)
        session.commit()
        session.refresh(repo)
        repo_id = repo.id

    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "batch-orchestration",
            "project_id": test_project["id"],
            "name_prefix": "afdags",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
            "git_repo_id": repo_id,
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()["data"]
    dp_id = payload["data_platform_id"]
    airflow_entry = next(s for s in payload["services"] if s["service_key"] == "airflow")

    with Session(engine) as session:
        af = session.get(AirflowPlatform, airflow_entry["id"])
        af.dags_git_sync_enabled = True
        af.git_repo_id = repo_id
        af.dags_git_branch = "production"
        af.dags_git_subpath = "pipelines/dags"
        session.add(af)
        session.commit()

    status_resp = client.get(f"/api/v1/data-platforms/{dp_id}/_status")
    assert status_resp.status_code == 200, status_resp.text
    svc_map = {s["step_key"]: s for s in status_resp.json()["data"]["services"]}
    assert svc_map["airflow"]["dags_config"] == {
        "enabled": True,
        "repo_url": "https://git.example.com/team/dags.git",
        "branch": "production",
        "subpath": "pipelines/dags",
    }


def test_resume_deploy_from_error_state(client: TestClient, test_project: dict):
    """POST /_resume-deploy resets failed steps to pending and re-enqueues deploy when status is error."""
    from sqlmodel import Session
    from sqlalchemy.orm.attributes import flag_modified
    from citadel.service.data_platform.model import DataPlatform

    engine = _get_sync_engine()

    s3_id = _create_s3_storage("reserr-s3")
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "reserr",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
        },
    )
    assert resp.status_code == 200, resp.text
    dp_id = resp.json()["data"]["data_platform_id"]

    with Session(engine) as session:
        dp = session.get(DataPlatform, dp_id)
        dp.deploy_state = {
            "status": "error",
            "message": "hms failed to deploy",
            "steps": {
                "hms_pg": {"status": "completed", "message": "Online"},
                "hms": {"status": "failed", "message": "Helm timeout"},
                "trino": {"status": "pending", "message": "Pending"},
            },
        }
        flag_modified(dp, "deploy_state")
        session.add(dp)
        session.commit()

    with patch(
        "citadel.service.data_platform.service.celery_app.send_task"
    ) as mock_send_task:
        resume_resp = client.post(f"/api/v1/data-platforms/{dp_id}/_resume-deploy")
        assert resume_resp.status_code == 200, resume_resp.text
        mock_send_task.assert_called_once_with(
            "citadel.tasks.data_platform_tasks.deploy_data_platform_task",
            args=[dp_id],
        )

    with Session(engine) as session:
        dp = session.get(DataPlatform, dp_id)
        assert dp.deploy_state["status"] == "in_progress"
        assert dp.deploy_state["steps"]["hms_pg"]["status"] == "completed"
        assert dp.deploy_state["steps"]["hms"]["status"] == "pending"
        assert dp.deploy_state["steps"]["trino"]["status"] == "pending"

        # Negative test: completed deployment cannot be resumed
        dp.deploy_state = {"status": "completed", "steps": {}}
        flag_modified(dp, "deploy_state")
        session.add(dp)
        session.commit()

    completed_resp = client.post(f"/api/v1/data-platforms/{dp_id}/_resume-deploy")
    assert completed_resp.status_code == 400


def test_decommission_data_platform_skips_deleted_and_decommissioned_children(
    client: TestClient, test_project: dict
):
    """_decommission skips child services that are already deleted or already decommissioned."""
    s3_id = _create_s3_storage("lhskip-s3")
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "lhskip",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()["data"]
    dp_id = payload["data_platform_id"]
    services_by_key = {s["step_key"]: s for s in payload["services"]}

    trino_id = services_by_key["trino"]["id"]
    hms_id = services_by_key["hms"]["id"]

    # Delete trino child directly
    del_trino = client.delete(
        f"/api/v1/platform/trino/{trino_id}",
        headers={"X-RESOURCE-NAME": "lhskip-trino"},
    )
    assert del_trino.status_code == 200, del_trino.text

    # Mark hms child as already decommissioned (active=False, status="offline")
    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(
            HiveMetastorePlatformState(
                platform_id=hms_id,
                status="offline",
                active=False,
                message="Decommissioned",
            )
        )
        session.commit()

    with patch.object(
        PlatformService, "decommission", new_callable=AsyncMock
    ) as mock_decomm:
        decomm_resp = client.post(f"/api/v1/data-platforms/{dp_id}/_decommission")
        assert decomm_resp.status_code == 200, decomm_resp.text
        assert mock_decomm.await_count == 3
        decomm_names = [
            s["name"] for s in decomm_resp.json()["data"]["decommissioned"]
        ]
        assert decomm_names == [
            "lhskip-superset",
            "lhskip-superset-pg",
            "lhskip-hms-pg",
        ]


def test_decommission_data_platform_skips_child_with_missing_dependency_404(
    client: TestClient, test_project: dict
):
    """_decommission proceeds to next child if decommission raises 404 for a missing dependency."""
    from citadel.fw.exc import NotFoundError

    s3_id = _create_s3_storage("lhdep404-s3")
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "lhdep404",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
        },
    )
    assert resp.status_code == 200, resp.text
    dp_id = resp.json()["data"]["data_platform_id"]

    async def _decomm_side_effect(self, model, force=False):
        if model.name == "lhdep404-hms":
            raise NotFoundError(message="PgSqlPlatform(999)")

    with patch.object(
        PlatformService, "decommission", autospec=True, side_effect=_decomm_side_effect
    ):
        decomm_resp = client.post(f"/api/v1/data-platforms/{dp_id}/_decommission")
        assert decomm_resp.status_code == 200, decomm_resp.text
        decomm_names = [
            s["name"] for s in decomm_resp.json()["data"]["decommissioned"]
        ]
        assert decomm_names == [
            "lhdep404-superset",
            "lhdep404-superset-pg",
            "lhdep404-trino",
            "lhdep404-hms-pg",
        ]


def test_delete_data_platform_skips_deleted_and_decommissioned_children(
    client: TestClient, test_project: dict
):
    """Deleting a DataPlatform succeeds when some children are already deleted or decommissioned."""
    s3_id = _create_s3_storage("delpart-s3")
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "delpart",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()["data"]
    dp_id = payload["data_platform_id"]
    services_by_key = {s["step_key"]: s for s in payload["services"]}

    trino_id = services_by_key["trino"]["id"]
    hms_id = services_by_key["hms"]["id"]

    # Delete trino child directly
    del_trino = client.delete(
        f"/api/v1/platform/trino/{trino_id}",
        headers={"X-RESOURCE-NAME": "delpart-trino"},
    )
    assert del_trino.status_code == 200, del_trino.text

    # Mark hms child as decommissioned
    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(
            HiveMetastorePlatformState(
                platform_id=hms_id,
                status="offline",
                active=False,
                message="Decommissioned",
            )
        )
        session.commit()

    del_resp = client.delete(
        f"/api/v1/data-platforms/{dp_id}",
        headers={"X-RESOURCE-NAME": "delpart"},
    )
    assert del_resp.status_code == 200, del_resp.text

    with Session(engine) as session:
        assert session.get(DataPlatform, dp_id) is None
        assert session.exec(select(PgSqlPlatform)).all() == []
        assert session.exec(select(HiveMetastorePlatform)).all() == []
        assert session.exec(select(TrinoPlatform)).all() == []
        assert session.exec(select(SupersetPlatform)).all() == []


