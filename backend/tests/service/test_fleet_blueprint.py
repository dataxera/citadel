# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine, select

from citadel.config import settings
from citadel.platform_service.airflow.model import AirflowPlatform
from citadel.platform_service.base import PlatformService
from citadel.platform_service.doris.model import DorisPlatform
from citadel.platform_service.doris_disaggregated.model import (
    DorisDisaggregatedPlatform,
)
from citadel.platform_service.foundationdb.model import FoundationDBPlatform
from citadel.platform_service.hive_metastore.model import HiveMetastorePlatform
from citadel.platform_service.pgsql.model import PgSqlPlatform
from citadel.platform_service.superset.model import SupersetPlatform
from citadel.platform_service.trino.model import TrinoPlatform
from citadel.service.k8s_cluster.model import K8sCluster
from citadel.service.name_tracker.model import NameTracker
from citadel.service.s3_storage.model import S3Storage
from citadel.service.stack.model import Stack


def _create_s3_storage(name: str = "test-lakehouse-s3") -> int:
    """Insert an S3Storage record for blueprint tests and return its ID."""
    engine = _get_sync_engine()
    with Session(engine) as session:
        s3 = S3Storage(
            name=name,
            title="Test Lakehouse S3",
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
    """Return a synchronous SQLAlchemy engine for test DB verification."""
    return create_engine(settings.db_uri)


def test_list_blueprints(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """GET /api/v1/fleet/_blueprints hides decoupled blueprint by default and shows it when flags are enabled."""
    # Disabled by default
    resp_default = client.get("/api/v1/fleet/_blueprints")
    assert resp_default.status_code == 200, resp_default.text
    default_ids = {bp["id"] for bp in resp_default.json()["data"]}
    assert "analytical-warehouse-decoupled" not in default_ids

    # Enabled when feature flag is on
    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    resp = client.get("/api/v1/fleet/_blueprints")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]

    ids = {bp["id"] for bp in data}
    assert {
        "managed-postgresql",
        "sql-lakehouse",
        "analytical-warehouse",
        "analytical-warehouse-decoupled",
        "realtime-streaming",
        "batch-orchestration",
        "data-engineering",
    } <= ids

    decoupled_dw = next(bp for bp in data if bp["id"] == "analytical-warehouse-decoupled")
    assert [s["step_key"] for s in decoupled_dw["steps"]] == [
        "foundationdb",
        "doris_disaggregated",
        "pgsql_superset",
        "superset",
    ]
    assert decoupled_dw["requires_s3_storage"] is True
    assert decoupled_dw["requires_git_repo"] is False
    assert decoupled_dw["category"] == "Data Warehouse"

    lakehouse = next(bp for bp in data if bp["id"] == "sql-lakehouse")
    assert [s["step_key"] for s in lakehouse["steps"]] == [
        "pgsql_hms",
        "hms",
        "trino",
        "pgsql_superset",
        "superset",
    ]
    assert "dev" in lakehouse["estimated_resources"]
    assert "standard" in lakehouse["estimated_resources"]
    assert lakehouse["requires_s3_storage"] is True

    pgsql = next(bp for bp in data if bp["id"] == "managed-postgresql")
    assert pgsql["requires_s3_storage"] is False
    assert pgsql["requires_git_repo"] is False
    assert pgsql["recommended"] is False
    assert pgsql["steps"][0]["presets"]["dev"]["enable_loadbalancer"] is True
    assert pgsql["steps"][0]["presets"]["standard"]["enable_loadbalancer"] is True

    data_eng = next(bp for bp in data if bp["id"] == "data-engineering")
    assert data_eng["recommended"] is True
    assert data_eng["requires_git_repo"] is True
    assert data[0]["id"] == "data-engineering"

    batch_wf = next(bp for bp in data if bp["id"] == "batch-orchestration")
    assert batch_wf["requires_git_repo"] is True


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
            "blueprint_id": "managed-postgresql",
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
        assert pg.storage_size == "10Gi"
        assert pg.enable_loadbalancer is True


def test_provision_blueprint_lakehouse_wires_fks_and_deploys(
    client: TestClient, test_project: dict
):
    """Provisioning lakehouse-starter wires FKs across all 5 services and enqueues background deploy."""
    s3_id = _create_s3_storage("lh-s3")
    with patch(
        "citadel.service.fleet.blueprint_service.celery_app.send_task"
    ) as mock_send_task:
        resp = client.post(
            "/api/v1/fleet/_provision-blueprint",
            json={
                "blueprint_id": "sql-lakehouse",
                "project_id": test_project["id"],
                "name_prefix": "lh",
                "size_preset": "dev",
                "deploy_immediately": True,
                "s3_storage_id": s3_id,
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
        assert hms.s3_storage_id == s3_id

        trino = session.exec(
            select(TrinoPlatform).where(TrinoPlatform.id == trino_id)
        ).one()
        assert trino.hms_ids == [hms_id]

        superset = session.exec(
            select(SupersetPlatform).where(SupersetPlatform.id == superset_id)
        ).one()
        assert superset.platform_pgsql_id == pg_superset_id
        assert superset.trino_ids == [trino_id]


def test_provision_blueprint_lakehouse_requires_s3_storage(
    client: TestClient, test_project: dict
):
    """Provisioning lakehouse-starter without s3_storage_id returns 422."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "nos3",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 422


def test_provision_blueprint_lakehouse_missing_s3_storage(
    client: TestClient, test_project: dict
):
    """Provisioning lakehouse-starter with a non-existent s3_storage_id returns 404."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "bads3",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": 999999,
        },
    )
    assert resp.status_code == 404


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
            "blueprint_id": "managed-postgresql",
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
    s3_id = _create_s3_storage("failtest-s3")
    with patch(
        "citadel.service.fleet.blueprint_service.celery_app.send_task",
        side_effect=RuntimeError("Simulated broker error"),
    ):
        with pytest.raises(RuntimeError, match="Simulated broker error"):
            client.post(
                "/api/v1/fleet/_provision-blueprint",
                json={
                    "blueprint_id": "sql-lakehouse",
                    "project_id": test_project["id"],
                    "name_prefix": "failtest",
                    "size_preset": "dev",
                    "deploy_immediately": True,
                    "s3_storage_id": s3_id,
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
    s3_id = _create_s3_storage("taken-s3")
    engine = _get_sync_engine()
    with Session(engine) as session:
        session.add(NameTracker(name="taken-hms", module="dxc_hive_metastore_platform"))
        session.commit()

    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "taken",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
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
            "blueprint_id": "managed-postgresql",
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


def test_provision_blueprint_with_step_overrides(
    client: TestClient, test_project: dict
):
    """step_overrides customizes resource allocations (replicas, CPU, RAM, storage) per step."""
    s3_id = _create_s3_storage("ovr-s3")
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": test_project["id"],
            "name_prefix": "ovr",
            "size_preset": "dev",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
            "step_overrides": {
                "pgsql_hms": {
                    "instances": 3,
                    "storage_size": "50Gi",
                    "cpu_limit": 2.0,
                    "mem_limit": 4.0,
                },
                "hms": {
                    "replica_count": 3,
                    "cpu_request": 1.0,
                    "cpu_limit": 4.0,
                    "mem_request": 2.0,
                    "mem_limit": 8.0,
                },
            },
        },
    )
    assert resp.status_code == 200, resp.text
    services_by_key = {s["step_key"]: s["id"] for s in resp.json()["data"]["services"]}

    engine = _get_sync_engine()
    with Session(engine) as session:
        pg_hms = session.exec(
            select(PgSqlPlatform).where(PgSqlPlatform.id == services_by_key["pgsql_hms"])
        ).one()
        assert pg_hms.instances == 3
        assert pg_hms.storage_size == "50Gi"
        assert pg_hms.cpu_limit == 2.0
        assert pg_hms.mem_limit == 4.0

        hms = session.exec(
            select(HiveMetastorePlatform).where(HiveMetastorePlatform.id == services_by_key["hms"])
        ).one()
        assert hms.replica_count == 3
        assert hms.cpu_request == 1.0
        assert hms.cpu_limit == 4.0
        assert hms.mem_request == 2.0
        assert hms.mem_limit == 8.0


def test_provision_blueprint_step_overrides_ignores_non_resource_fields(
    client: TestClient, test_project: dict
):
    """step_overrides must not allow overriding project_id, name, or FK wiring."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "managed-postgresql",
            "project_id": test_project["id"],
            "name_prefix": "ovrsafe",
            "size_preset": "dev",
            "deploy_immediately": False,
            "step_overrides": {
                "pgsql": {
                    "project_id": test_project["id"] + 9999,
                    "name": "hijacked-name",
                    "instances": 3,
                },
            },
        },
    )
    assert resp.status_code == 200, resp.text
    pg_id = resp.json()["data"]["services"][0]["id"]

    engine = _get_sync_engine()
    with Session(engine) as session:
        pg = session.exec(select(PgSqlPlatform).where(PgSqlPlatform.id == pg_id)).one()
        assert pg.project_id == test_project["id"]
        assert pg.name == "ovrsafe-pg"
        assert pg.instances == 3


def test_provision_blueprint_batch_workflow_wires_fks(
    client: TestClient, test_project: dict
):
    """Provisioning batch-orchestration creates dedicated PostgreSQL and wires Airflow with git-sync."""
    git_repo_id = _create_git_repo(client, name="wf-dags-repo")
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "batch-orchestration",
            "project_id": test_project["id"],
            "name_prefix": "wf",
            "size_preset": "dev",
            "deploy_immediately": False,
            "git_repo_id": git_repo_id,
            "dags_git_branch": "production",
            "dags_git_subpath": "airflow/dags",
        },
    )
    assert resp.status_code == 200, resp.text
    services = resp.json()["data"]["services"]
    assert [s["service_key"] for s in services] == ["pgsql", "airflow"]
    by_key = {s["step_key"]: s["id"] for s in services}

    engine = _get_sync_engine()
    with Session(engine) as session:
        airflow = session.exec(
            select(AirflowPlatform).where(AirflowPlatform.id == by_key["airflow"])
        ).one()
        assert airflow.project_id == test_project["id"]
        assert airflow.name == "wf-airflow"
        assert airflow.platform_pgsql_id == by_key["pgsql_airflow"]
        assert airflow.web_cpu_request == 0.5
        assert airflow.web_mem_request == 2.0
        assert airflow.worker_cpu_request == 0.5
        assert airflow.scheduler_cpu_request == 0.5
        assert airflow.web_replicas == 1
        assert airflow.worker_replicas == 1
        assert airflow.worker_storage_size == "10Gi"
        assert airflow.dags_git_sync_enabled is True
        assert airflow.git_repo_id == git_repo_id
        assert airflow.dags_git_branch == "production"
        assert airflow.dags_git_subpath == "airflow/dags"


def test_provision_blueprint_batch_workflow_requires_git_repo(
    client: TestClient, test_project: dict
):
    """Provisioning batch-orchestration without git_repo_id returns 422."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "batch-orchestration",
            "project_id": test_project["id"],
            "name_prefix": "wfnogit",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 422, resp.text


def test_provision_blueprint_batch_workflow_missing_git_repo_returns_404(
    client: TestClient, test_project: dict
):
    """Provisioning batch-orchestration with a non-existent git_repo_id returns 404."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "batch-orchestration",
            "project_id": test_project["id"],
            "name_prefix": "wfbadgit",
            "size_preset": "dev",
            "deploy_immediately": False,
            "git_repo_id": 999999,
        },
    )
    assert resp.status_code == 404, resp.text


def _create_git_repo(client: TestClient, name: str = "de-dags-repo") -> int:
    """Create a Git repository connection for blueprint tests and return its ID."""
    resp = client.post(
        "/api/v1/git_repos",
        json={
            "name": name,
            "title": "Data Engineering DAGs Repo",
            "url": "https://github.com/example/dags.git",
        },
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["data"]["id"]


def test_provision_blueprint_data_engineering_wires_fks(
    client: TestClient, test_project: dict
):
    """Provisioning data-engineering-starter wires separate PostgreSQLs for Airflow and Superset, plus Doris and Airflow git-sync."""
    git_repo_id = _create_git_repo(client)
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "data-engineering",
            "project_id": test_project["id"],
            "name_prefix": "de",
            "size_preset": "dev",
            "deploy_immediately": False,
            "git_repo_id": git_repo_id,
            "dags_git_branch": "production",
            "dags_git_subpath": "airflow/dags",
        },
    )
    assert resp.status_code == 200, resp.text
    services = resp.json()["data"]["services"]
    assert [s["service_key"] for s in services] == [
        "pgsql",
        "airflow",
        "doris",
        "pgsql",
        "superset",
    ]
    by_key = {s["step_key"]: s["id"] for s in services}
    assert by_key["pgsql_airflow"] != by_key["pgsql_superset"]

    engine = _get_sync_engine()
    with Session(engine) as session:
        airflow = session.exec(
            select(AirflowPlatform).where(AirflowPlatform.id == by_key["airflow"])
        ).one()
        assert airflow.platform_pgsql_id == by_key["pgsql_airflow"]
        assert airflow.dags_git_sync_enabled is True
        assert airflow.git_repo_id == git_repo_id
        assert airflow.dags_git_branch == "production"
        assert airflow.dags_git_subpath == "airflow/dags"

        doris = session.exec(
            select(DorisPlatform).where(DorisPlatform.id == by_key["doris"])
        ).one()
        assert doris.fe_replicas == 1
        assert doris.be_replicas == 1

        superset = session.exec(
            select(SupersetPlatform).where(SupersetPlatform.id == by_key["superset"])
        ).one()
        assert superset.platform_pgsql_id == by_key["pgsql_superset"]
        assert superset.doris_ids == [by_key["doris"]]


def test_provision_blueprint_data_engineering_requires_git_repo(
    client: TestClient, test_project: dict
):
    """Provisioning data-engineering-starter without git_repo_id returns 422."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "data-engineering",
            "project_id": test_project["id"],
            "name_prefix": "denogit",
            "size_preset": "dev",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 422, resp.text


def test_provision_blueprint_data_engineering_missing_git_repo_returns_404(
    client: TestClient, test_project: dict
):
    """Provisioning data-engineering-starter with a non-existent git_repo_id returns 404."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "data-engineering",
            "project_id": test_project["id"],
            "name_prefix": "debadgit",
            "size_preset": "dev",
            "deploy_immediately": False,
            "git_repo_id": 999999,
        },
    )
    assert resp.status_code == 404, resp.text


def _parse_gi(val: str) -> int:
    """Parse a Kubernetes Gi storage string (e.g. '200Gi') into an integer."""
    assert val.endswith("Gi"), f"Expected Gi suffix, got {val}"
    return int(val[:-2])


def test_blueprint_presets_explicit_resources_and_sizing_baselines(client: TestClient):
    """Ensure all blueprints define explicit CPU/RAM presets and sane dev/standard sizing."""
    resp = client.get("/api/v1/fleet/_blueprints")
    assert resp.status_code == 200
    for bp in resp.json()["data"]:
        for preset_name in ("dev", "standard"):
            for step in bp["steps"]:
                preset = step["presets"][preset_name]
                if step["service_key"] in ("doris", "doris_disaggregated"):
                    prefixes = ("fe_", "be_", "ms_") if step["service_key"] == "doris_disaggregated" else ("fe_", "be_")
                    for prefix in prefixes:
                        for field in ("cpu_request", "cpu_limit", "mem_request", "mem_limit"):
                            assert f"{prefix}{field}" in preset, (
                                f"{bp['id']}.{step['step_key']}.{preset_name} missing {prefix}{field}"
                            )
                elif step["service_key"] == "foundationdb":
                    for prefix in ("controller_", "log_", "storage_", "stateless_"):
                        for field in ("cpu_request", "cpu_limit", "mem_request", "mem_limit"):
                            assert f"{prefix}{field}" in preset, (
                                f"{bp['id']}.{step['step_key']}.{preset_name} missing {prefix}{field}"
                            )
                elif step["service_key"] in ("superset", "airflow"):
                    for prefix in ("web_", "worker_", "scheduler_"):
                        for field in ("cpu_request", "cpu_limit", "mem_request", "mem_limit"):
                            assert f"{prefix}{field}" in preset, (
                                f"{bp['id']}.{step['step_key']}.{preset_name} missing {prefix}{field}"
                            )
                else:
                    for field in ("cpu_request", "cpu_limit", "mem_request", "mem_limit"):
                        assert field in preset, (
                            f"{bp['id']}.{step['step_key']}.{preset_name} missing {field}"
                        )

                # Verify dev 3-developer stability baselines
                if preset_name == "dev":
                    if step["service_key"] in ("doris", "doris_disaggregated"):
                        assert preset["fe_mem_limit"] >= 4.0
                        assert preset["be_mem_limit"] >= 4.0
                        assert _parse_gi(preset["be_storage_size"]) >= 30
                    elif step["service_key"] in ("trino", "nifi"):
                        assert preset["mem_limit"] >= 4.0
                    elif step["service_key"] == "pgsql":
                        assert _parse_gi(preset["storage_size"]) >= 10

                # Verify standard 1-year small-org baselines
                if preset_name == "standard":
                    if step["service_key"] in ("doris", "doris_disaggregated"):
                        assert _parse_gi(preset["fe_storage_size"]) >= 20
                        assert _parse_gi(preset["be_storage_size"]) >= 200
                        assert preset["be_mem_limit"] >= 8.0
                    elif step["service_key"] in ("kafka", "nifi"):
                        assert _parse_gi(preset["storage_size"]) >= 100
                    elif step["service_key"] == "trino":
                        assert preset["mem_limit"] >= 8.0
                    elif step["service_key"] == "pgsql":
                        assert _parse_gi(preset["storage_size"]) >= 20


def test_provision_blueprint_rejects_oversized_name_prefix_or_fqdn(
    client: TestClient, test_cluster: dict
):
    """name_prefix > 12 chars or generated service FQDN > 64 chars must be rejected."""
    proj_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "n" * 22,
            "title": "Max NS",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "bpmax.example.com",
        },
    )
    assert proj_resp.status_code == 200, proj_resp.text
    proj_id = proj_resp.json()["data"]["id"]

    # >12 char name_prefix rejected by schema
    resp_prefix = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "managed-postgresql",
            "project_id": proj_id,
            "name_prefix": "a" * 13,
            "deploy_immediately": False,
        },
    )
    assert resp_prefix.status_code == 422, resp_prefix.text

    # 12 char prefix + "-superset-pg" (12) = 24; 24 + 22 + 19 = 65 > 64 -> rejected
    s3_id = _create_s3_storage()
    resp_fqdn = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "sql-lakehouse",
            "project_id": proj_id,
            "name_prefix": "b" * 12,
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
        },
    )
    assert resp_fqdn.status_code == 422, resp_fqdn.text


def _upgrade_cluster_to_stack_0_2_0(cluster_id: int) -> None:
    """Create a 0.2.0 Stack record and assign it to the given cluster."""
    engine = _get_sync_engine()
    with Session(engine) as session:
        stack = Stack(
            name="citadel-0.2.0-test",
            title="Citadel 0.2.0 Test Stack",
            version="0.2.0",
            configuration={},
        )
        session.add(stack)
        session.commit()
        session.refresh(stack)
        cluster = session.get(K8sCluster, cluster_id)
        assert cluster is not None
        cluster.stack_id = stack.id
        session.add(cluster)
        session.commit()


def test_provision_blueprint_analytical_warehouse_decoupled_disabled_by_default(
    client: TestClient, test_project: dict
):
    """Provisioning analytical-warehouse-decoupled is rejected (403) when feature flags are disabled."""
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "analytical-warehouse-decoupled",
            "project_id": test_project["id"],
            "name_prefix": "dwdis",
            "deploy_immediately": False,
        },
    )
    assert resp.status_code == 403, resp.text


def test_provision_blueprint_analytical_warehouse_decoupled_wires_fks_and_s3(
    client: TestClient, test_project: dict, monkeypatch: pytest.MonkeyPatch
):
    """Provisioning analytical-warehouse-decoupled creates FDB, decoupled Doris, PG, Superset with wired FKs."""
    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    _upgrade_cluster_to_stack_0_2_0(test_project["k8s_cluster_id"])
    s3_id = _create_s3_storage("test-decoupled-s3")

    with patch(
        "citadel.service.fleet.blueprint_service.celery_app.send_task"
    ) as mock_send_task:
        resp = client.post(
            "/api/v1/fleet/_provision-blueprint",
            json={
                "blueprint_id": "analytical-warehouse-decoupled",
                "project_id": test_project["id"],
                "name_prefix": "dwdec",
                "size_preset": "dev",
                "deploy_immediately": True,
                "s3_storage_id": s3_id,
                "s3_location": "s3://doris-warehouse/data",
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert body["blueprint_id"] == "analytical-warehouse-decoupled"
    services = {s["step_key"]: s for s in body["services"]}
    assert list(services.keys()) == ["foundationdb", "doris_disaggregated", "pgsql_superset", "superset"]
    assert services["foundationdb"]["route"] == f"/platform/foundationdb/{services['foundationdb']['id']}"
    assert services["doris_disaggregated"]["route"] == f"/platform/doris-disaggregated/{services['doris_disaggregated']['id']}"
    mock_send_task.assert_called_once()

    engine = _get_sync_engine()
    with Session(engine) as session:
        fdb = session.get(FoundationDBPlatform, services["foundationdb"]["id"])
        doris = session.get(DorisDisaggregatedPlatform, services["doris_disaggregated"]["id"])
        pg_sup = session.get(PgSqlPlatform, services["pgsql_superset"]["id"])
        sup = session.get(SupersetPlatform, services["superset"]["id"])

        assert fdb is not None
        assert fdb.redundancy_mode == "double"
        assert doris is not None
        assert doris.platform_fdb_id == fdb.id
        assert doris.s3_storage_id == s3_id
        assert doris.s3_location == "s3://doris-warehouse/data"
        assert pg_sup is not None
        assert sup is not None
        assert sup.platform_pgsql_id == pg_sup.id
        assert doris.id in (sup.doris_disaggregated_ids or [])


def test_provision_blueprint_analytical_warehouse_decoupled_requires_s3_and_location(
    client: TestClient, test_project: dict, monkeypatch: pytest.MonkeyPatch
):
    """Decoupled analytical warehouse requires both s3_storage_id and valid s3_location."""
    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    _upgrade_cluster_to_stack_0_2_0(test_project["k8s_cluster_id"])

    resp_no_s3 = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "analytical-warehouse-decoupled",
            "project_id": test_project["id"],
            "name_prefix": "nos3",
            "deploy_immediately": False,
        },
    )
    assert resp_no_s3.status_code == 422

    s3_id = _create_s3_storage("test-decoupled-s3-neg")
    resp_no_loc = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "analytical-warehouse-decoupled",
            "project_id": test_project["id"],
            "name_prefix": "noloc",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
        },
    )
    assert resp_no_loc.status_code == 422

    resp_bad_loc = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "analytical-warehouse-decoupled",
            "project_id": test_project["id"],
            "name_prefix": "badloc",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
            "s3_location": "http://not-s3",
        },
    )
    assert resp_bad_loc.status_code == 422


def test_provision_blueprint_analytical_warehouse_decoupled_rejects_old_stack(
    client: TestClient, test_project: dict, monkeypatch: pytest.MonkeyPatch
):
    """Decoupled analytical warehouse rejects clusters running Citadel stack < 0.2.0."""
    monkeypatch.setattr(settings, "enable_doris_disaggregated", True)
    s3_id = _create_s3_storage("test-decoupled-s3-oldstack")
    resp = client.post(
        "/api/v1/fleet/_provision-blueprint",
        json={
            "blueprint_id": "analytical-warehouse-decoupled",
            "project_id": test_project["id"],
            "name_prefix": "oldstk",
            "deploy_immediately": False,
            "s3_storage_id": s3_id,
            "s3_location": "s3://doris-warehouse/data",
        },
    )
    assert resp.status_code == 422
    assert "0.2.0" in resp.text
