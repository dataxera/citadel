# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader
from kubernetes.client.exceptions import ApiException
from pydantic import ValidationError
from sqlmodel import Session

from citadel.platform_service.pgsql import PgSqlPlatform, PgSqlPlatformService


def _make_service():
    request = MagicMock(spec=Request)
    session = MagicMock(spec=Session)
    svc = PgSqlPlatformService(request, session)
    svc.kubeconfig = AsyncMock(return_value="fake-kubeconfig")
    svc._resolve_namespace = AsyncMock(return_value="proj-ns")
    return svc


def test_pgsql_restore_model_validation():
    """Validate restore_backup_destination and restore_target_time fields."""
    model = PgSqlPlatform(
        name="restored-db",
        project_id=1,
        restore_source_cluster="source-db",
        restore_backup_destination="s3://my-bucket/pgsql",
        restore_s3_storage_id=1,
        restore_backup_id="20261214T100000",
        restore_target_time="2026-12-14T10:30:00Z",
    )
    assert model.restore_source_cluster == "source-db"
    assert model.restore_target_time == "2026-12-14T10:30:00Z"

    with pytest.raises(ValidationError):
        PgSqlPlatform.model_validate(
            {
                "name": "bad-dest",
                "project_id": 1,
                "restore_backup_destination": "https://not-s3/bucket",
            }
        )

    with pytest.raises(ValidationError):
        PgSqlPlatform.model_validate(
            {
                "name": "bad-time",
                "project_id": 1,
                "restore_target_time": "not-a-timestamp",
            }
        )

    for valid_enc in ("", "AES256", "aws:kms"):
        enc_model = PgSqlPlatform.model_validate(
            {
                "name": "enc-ok",
                "title": "Enc OK",
                "project_id": 1,
                "backup_encryption": valid_enc,
            }
        )
        assert enc_model.backup_encryption == valid_enc

    with pytest.raises(ValidationError):
        PgSqlPlatform.model_validate(
            {
                "name": "bad-enc",
                "title": "Bad Enc",
                "project_id": 1,
                "backup_encryption": "INVALID_ENC",
            }
        )


def test_pgsql_restore_fields_hidden_from_forms(client: TestClient):
    """Restore internal fields must not appear in standard create/edit form schemas."""
    resp = client.get("/api/v1/platform/pgsql/_create-form")
    assert resp.status_code == 200
    internal = set(resp.json()["data"]["internal_fields"])
    for field in (
        "restore_source_cluster",
        "restore_backup_destination",
        "restore_s3_storage_id",
        "restore_backup_id",
        "restore_target_time",
    ):
        assert field in internal


@pytest.mark.asyncio
async def test_list_backups_filters_cluster_and_reads_schedule():
    """list_backups returns only backups for the cluster plus ScheduledBackup status."""
    svc = _make_service()
    model = PgSqlPlatform(id=1, name="pg-main", project_id=1, enable_backup=True)

    mock_custom_api = MagicMock()
    mock_custom_api.list_namespaced_custom_object.return_value = {
        "items": [
            {
                "metadata": {
                    "name": "backup-20261214-010000",
                    "creationTimestamp": "2026-12-14T01:00:00Z",
                },
                "spec": {"method": "barmanObjectStore", "cluster": {"name": "pg-main"}},
                "status": {
                    "phase": "completed",
                    "backupId": "20261214T010000",
                    "startedAt": "2026-12-14T01:00:01Z",
                    "stoppedAt": "2026-12-14T01:00:45Z",
                    "beginWal": "000000010000000000000002",
                    "endWal": "000000010000000000000003",
                    "destinationPath": "s3://bucket/pg-main",
                },
            },
            {
                "metadata": {
                    "name": "other-cluster-backup",
                    "creationTimestamp": "2026-12-14T02:00:00Z",
                },
                "spec": {"method": "barmanObjectStore", "cluster": {"name": "other-db"}},
                "status": {"phase": "completed"},
            },
        ]
    }
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "metadata": {"name": "pg-main-scheduled-backup"},
        "spec": {"schedule": "0 0 * * *", "suspend": False},
        "status": {
            "lastCheckTime": "2026-12-14T00:00:00Z",
            "lastScheduleTime": "2026-12-14T00:00:00Z",
            "nextScheduleTime": "2026-12-15T00:00:00Z",
        },
    }

    with patch.object(svc, "_build_k8s_client", return_value=MagicMock()), patch(
        "citadel.platform_service.pgsql.service.client.CustomObjectsApi",
        return_value=mock_custom_api,
    ):
        result = await svc.list_backups(model)

    assert len(result["backups"]) == 1
    b = result["backups"][0]
    assert b["name"] == "backup-20261214-010000"
    assert b["phase"] == "completed"
    assert b["backup_id"] == "20261214T010000"
    assert b["trigger_type"] == "manual"
    assert result["scheduled_backup"]["name"] == "pg-main-scheduled-backup"
    assert result["scheduled_backup"]["next_schedule_time"] == "2026-12-15T00:00:00Z"


@pytest.mark.asyncio
async def test_trigger_and_delete_backup():
    """trigger_backup creates a Backup CR and delete_backup validates ownership."""
    svc = _make_service()
    model = PgSqlPlatform(id=1, name="pg-main", project_id=1)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "metadata": {"name": "backup-custom"},
        "spec": {"cluster": {"name": "pg-main"}},
        "status": {"phase": "completed"},
    }

    with patch.object(svc, "_build_k8s_client", return_value=MagicMock()), patch(
        "citadel.platform_service.pgsql.service.client.CustomObjectsApi",
        return_value=mock_custom_api,
    ):
        res = await svc.trigger_backup(model, backup_name="backup-custom")
        assert res["status"] == "success"
        assert res["backup_name"] == "backup-custom"
        mock_custom_api.create_namespaced_custom_object.assert_called_once()

        del_res = await svc.delete_backup(model, "backup-custom")
        assert del_res["status"] == "success"
        mock_custom_api.delete_namespaced_custom_object.assert_called_once()


@pytest.mark.asyncio
async def test_delete_backup_rejects_other_cluster():
    """delete_backup refuses to delete a Backup CR belonging to another cluster."""
    svc = _make_service()
    model = PgSqlPlatform(id=1, name="pg-main", project_id=1)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "metadata": {"name": "other-backup"},
        "spec": {"cluster": {"name": "other-cluster"}},
    }

    with patch.object(svc, "_build_k8s_client", return_value=MagicMock()), patch(
        "citadel.platform_service.pgsql.service.client.CustomObjectsApi",
        return_value=mock_custom_api,
    ):
        with pytest.raises(ValueError, match="does not belong"):
            await svc.delete_backup(model, "other-backup")


@pytest.mark.asyncio
async def test_get_backup_not_found():
    """get_backup raises FileNotFoundError on 404."""
    svc = _make_service()
    model = PgSqlPlatform(id=1, name="pg-main", project_id=1)

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.side_effect = ApiException(status=404, reason="Not Found")

    with patch.object(svc, "_build_k8s_client", return_value=MagicMock()), patch(
        "citadel.platform_service.pgsql.service.client.CustomObjectsApi",
        return_value=mock_custom_api,
    ):
        with pytest.raises(FileNotFoundError):
            await svc.get_backup(model, "missing-backup")


@pytest.mark.asyncio
async def test_restore_from_backup_creates_recovery_cluster():
    """restore_from_backup creates a new PgSqlPlatform with recovery fields and deploys it."""
    svc = _make_service()
    source = PgSqlPlatform(
        id=1,
        name="pg-source",
        project_id=5,
        instances=3,
        storage_size="10Gi",
        backup_destination="s3://backups/pg-source",
        s3_storage_id=9,
    )

    created_cluster = PgSqlPlatform(
        id=2,
        name="pg-restored",
        project_id=5,
        restore_source_cluster="pg-source",
        restore_backup_destination="s3://backups/pg-source",
        restore_s3_storage_id=9,
        restore_backup_id="20261214T010000",
        restore_target_time="2026-12-14T02:00:00Z",
    )
    svc.create = AsyncMock(return_value=created_cluster)
    svc.deploy = AsyncMock()
    svc.get_backup = AsyncMock(
        return_value={"name": "backup-1", "backup_id": "20261214T010000", "phase": "completed"}
    )

    result = await svc.restore_from_backup(
        source,
        target_name="pg-restored",
        backup_name="backup-1",
        target_time="2026-12-14T02:00:00Z",
        deploy=True,
    )

    assert result.name == "pg-restored"
    svc.create.assert_awaited_once()
    create_arg = svc.create.call_args[0][0]
    assert create_arg.restore_source_cluster == "pg-source"
    assert create_arg.restore_backup_destination == "s3://backups/pg-source"
    assert create_arg.restore_s3_storage_id == 9
    assert create_arg.restore_backup_id == "20261214T010000"
    assert create_arg.restore_target_time == "2026-12-14T02:00:00Z"
    svc.deploy.assert_awaited_once_with(created_cluster)


@pytest.mark.asyncio
async def test_restore_from_backup_requires_backup_destination():
    """restore_from_backup fails if source cluster has no backup_destination."""
    svc = _make_service()
    source = PgSqlPlatform(id=1, name="pg-source", project_id=5, backup_destination=None)

    with pytest.raises(ValueError, match="backup destination"):
        await svc.restore_from_backup(source, target_name="pg-restored")


@pytest.mark.asyncio
async def test_restore_from_backup_validates_name_length_and_project_id():
    """restore_from_backup rejects >32 char names and forwards target_project_id."""
    svc = _make_service()
    source = PgSqlPlatform(
        id=1,
        name="pg-source",
        project_id=5,
        backup_destination="s3://backups/pg-source",
        s3_storage_id=9,
    )

    with pytest.raises(ValueError, match="32 characters"):
        await svc.restore_from_backup(source, target_name="a" * 33)

    created_cluster = PgSqlPlatform(
        id=3,
        name="pg-cross-proj",
        project_id=99,
        restore_source_cluster="pg-source",
        restore_backup_destination="s3://backups/pg-source",
        restore_s3_storage_id=9,
    )
    svc.create = AsyncMock(return_value=created_cluster)
    svc.deploy = AsyncMock()

    res = await svc.restore_from_backup(
        source,
        target_name="pg-cross-proj",
        target_project_id=99,
        deploy=False,
    )
    assert res.project_id == 99
    create_arg = svc.create.call_args[0][0]
    assert create_arg.project_id == 99
    svc.deploy.assert_not_awaited()


def test_recovery_templates_render_correctly():
    """01-secret.yml.j2 and 10-cluster.yml.j2 render CNPG recovery config."""
    import os
    from citadel.platform_service.pgsql.service import PgSqlPlatformService

    env = Environment(loader=FileSystemLoader(PgSqlPlatformService.template_directory))
    env.filters["k8s_resource"] = lambda v, unit="": f"{v}{unit}"

    ctx = {
        "name": "pg-restored",
        "project_name": "proj",
        "project_title": "Proj",
        "service_title": "Restored PG",
        "chart_repo": "https://cloudnative-pg.github.io/charts",
        "chart_version": "0.5.0",
        "chart_name": "cluster",
        "instances": 3,
        "image_name": "ghcr.io/cloudnative-pg/postgresql:18.4",
        "pgbouncer_image": "ghcr.io/cloudnative-pg/pgbouncer:1.25.1",
        "storage_size": "10Gi",
        "pg_shared_buffers": "512MB",
        "pg_effective_cache_size": "1536MB",
        "pg_work_mem": "8MB",
        "pg_maintenance_work_mem": "128MB",
        "pg_max_connections": 100,
        "cpu_request": 0.5,
        "mem_request": 2.0,
        "cpu_limit": 1.0,
        "mem_limit": 2.0,
        "pgbouncer_pool_mode": "transaction",
        "pgbouncer_pool_size": 50,
        "namespace": "proj-ns",
        "restore_source_cluster": "pg-source",
        "restore_backup_destination": "s3://backups/pg-source",
        "restore_s3_endpoint_url": "https://s3.example.com",
        "restore_s3_access_key": "AKIA_RESTORE",
        "restore_s3_secret_key": "SECRET_RESTORE",
        "restore_backup_id": "20261214T010000",
        "restore_target_time": "2026-12-14T02:00:00Z",
    }

    secret_rendered = env.get_template("01-secret.yml.j2").render(**ctx)
    assert "pg-restored-restore-s3-secret" in secret_rendered
    assert "AKIA_RESTORE" in secret_rendered
    assert "ACCESS_SECRET_KEY: SECRET_RESTORE" in secret_rendered

    cluster_rendered = env.get_template("10-cluster.yml.j2").render(**ctx)
    assert "mode: recovery" in cluster_rendered
    assert "clusterName: pg-source" in cluster_rendered
    assert "destinationPath: s3://backups/pg-source" in cluster_rendered
    assert "pg-restored-restore-s3-secret" in cluster_rendered
    assert 'backupID: "20261214T010000"' in cluster_rendered
    assert 'time: "2026-12-14T02:00:00Z"' in cluster_rendered


def test_backup_template_renders_top_level_backups_block():
    """10-cluster.yml.j2 renders top-level backups.enabled=true for CNPG cluster chart."""
    from citadel.platform_service.pgsql.service import PgSqlPlatformService

    env = Environment(loader=FileSystemLoader(PgSqlPlatformService.template_directory))
    env.filters["k8s_resource"] = lambda v, unit="": f"{v}{unit}"

    ctx = {
        "name": "pg-main",
        "project_name": "proj",
        "project_title": "Proj",
        "service_title": "Main PG",
        "chart_repo": "https://cloudnative-pg.github.io/charts",
        "chart_version": "0.5.0",
        "chart_name": "cluster",
        "instances": 3,
        "image_name": "ghcr.io/cloudnative-pg/postgresql:18.4",
        "pgbouncer_image": "ghcr.io/cloudnative-pg/pgbouncer:1.25.1",
        "storage_size": "10Gi",
        "pg_shared_buffers": "512MB",
        "pg_effective_cache_size": "1536MB",
        "pg_work_mem": "8MB",
        "pg_maintenance_work_mem": "128MB",
        "pg_max_connections": 100,
        "cpu_request": 0.5,
        "mem_request": 2.0,
        "cpu_limit": 1.0,
        "mem_limit": 2.0,
        "pgbouncer_pool_mode": "transaction",
        "pgbouncer_pool_size": 50,
        "namespace": "proj-ns",
        "enable_backup": True,
        "backup_schedule": "0 0 0 * * *",
        "backup_destination": "s3://my-bucket/pgsql/backups",
        "backup_bucket": "my-bucket",
        "backup_path": "/pgsql/backups",
        "backup_retention_policy": "30d",
        "backup_encryption": "AES256",
        "s3_endpoint_url": "https://minio.local:9000",
        "s3_region": "us-east-1",
        "s3_access_key": "AKIA_TEST",
        "s3_secret_key": "SECRET_TEST",
    }

    rendered = env.get_template("10-cluster.yml.j2").render(**ctx)
    assert "\n        backups:\n          enabled: true\n" in rendered
    assert "destinationPath: s3://my-bucket/pgsql/backups" in rendered
    assert 'bucket: "my-bucket"' in rendered
    assert 'path: "/pgsql/backups"' in rendered
    assert 'encryption: "AES256"' in rendered
    assert "name: pg-main-s3-secret" in rendered
    assert "pg-main-scheduled-backup" in rendered
    assert 'schedule: "0 0 0 * * *"' in rendered


def test_pgsql_backup_endpoints_registered_and_callable(client: TestClient):
    """Verify /_backups and /_restore routes are registered on the FastAPI app."""
    paths = {route.path for route in client.app.routes}
    assert "/api/v1/platform/pgsql/{id}/_backups" in paths
    assert "/api/v1/platform/pgsql/{id}/_backups/{backup_name}" in paths
    assert "/api/v1/platform/pgsql/{id}/_restore" in paths

    mock_svc = _make_service()
    mock_model = PgSqlPlatform(
        id=42,
        name="pg-api",
        project_id=1,
        backup_destination="s3://backups/pg-api",
        s3_storage_id=1,
    )
    mock_svc.get = AsyncMock(return_value=mock_model)
    mock_svc.list_backups = AsyncMock(
        return_value={"backups": [{"name": "b1", "phase": "completed"}], "scheduled_backup": None}
    )
    mock_svc.trigger_backup = AsyncMock(
        return_value={"status": "success", "backup_name": "b2"}
    )
    mock_svc.get_backup = AsyncMock(
        return_value={"name": "b1", "phase": "completed"}
    )
    mock_svc.delete_backup = AsyncMock(
        return_value={"status": "success", "backup_name": "b1"}
    )

    client.app.dependency_overrides[PgSqlPlatformService.get_service] = lambda: mock_svc
    try:
        r_list = client.get("/api/v1/platform/pgsql/42/_backups")
        assert r_list.status_code == 200
        assert r_list.json()["data"]["backups"][0]["name"] == "b1"

        r_trig = client.post("/api/v1/platform/pgsql/42/_backups", json={"name": "b2"})
        assert r_trig.status_code == 200
        assert r_trig.json()["data"]["backup_name"] == "b2"

        r_get = client.get("/api/v1/platform/pgsql/42/_backups/b1")
        assert r_get.status_code == 200
        assert r_get.json()["data"]["name"] == "b1"

        r_del = client.delete("/api/v1/platform/pgsql/42/_backups/b1")
        assert r_del.status_code == 200
        assert r_del.json()["data"]["status"] == "success"
    finally:
        client.app.dependency_overrides.pop(PgSqlPlatformService.get_service, None)

