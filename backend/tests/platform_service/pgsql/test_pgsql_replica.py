# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader
from pydantic import ValidationError
from sqlmodel import Session

from citadel.platform_service.pgsql import PgSqlPlatform, PgSqlPlatformService, PgSqlPlatformState
from citadel.platform_service.pgsql.actions import PgSqlBackupAction, PgSqlPromoteAction


def _make_service():
    request = MagicMock(spec=Request)
    session = MagicMock(spec=Session)
    session.flush = AsyncMock()
    svc = PgSqlPlatformService(request, session)
    svc.kubeconfig = AsyncMock(return_value="fake-kubeconfig")
    svc._resolve_namespace = AsyncMock(return_value="proj-ns")
    return svc


def test_pgsql_replica_model_validation():
    """Validate DR replica model fields and constraints."""
    valid_replica = PgSqlPlatform(
        name="pg-dr",
        project_id=2,
        is_replica=True,
        replica_source_id=10,
        replication_mode="object_store",
        replica_source_port=5432,
    )
    assert valid_replica.is_replica is True
    assert valid_replica.replica_source_id == 10
    assert valid_replica.replication_mode == "object_store"
    assert valid_replica.replica_source_port == 5432

    for mode in ("object_store", "streaming", "hybrid"):
        m = PgSqlPlatform.model_validate(
            {
                "name": f"pg-{mode.replace('_', '-')}",
                "title": f"PG {mode}",
                "project_id": 2,
                "is_replica": True,
                "replica_source_id": 10,
                "replication_mode": mode,
            }
        )
        assert m.replication_mode == mode

    # Invalid replication_mode
    with pytest.raises(ValidationError):
        PgSqlPlatform.model_validate(
            {
                "name": "pg-bad-mode",
                "title": "Bad Mode",
                "project_id": 2,
                "is_replica": True,
                "replica_source_id": 10,
                "replication_mode": "logical",
            }
        )

    # Replica without replica_source_id
    with pytest.raises(ValidationError):
        PgSqlPlatform.model_validate(
            {
                "name": "pg-no-source",
                "title": "No Source",
                "project_id": 2,
                "is_replica": True,
            }
        )

    # Replica with enable_backup=True
    with pytest.raises(ValidationError):
        PgSqlPlatform.model_validate(
            {
                "name": "pg-backup-on-replica",
                "title": "Backup On Replica",
                "project_id": 2,
                "is_replica": True,
                "replica_source_id": 10,
                "enable_backup": True,
            }
        )

    # Self-replication
    with pytest.raises(ValidationError):
        PgSqlPlatform.model_validate(
            {
                "id": 10,
                "name": "pg-self",
                "title": "Self",
                "project_id": 2,
                "is_replica": True,
                "replica_source_id": 10,
            }
        )

    # Invalid port
    with pytest.raises(ValidationError):
        PgSqlPlatform.model_validate(
            {
                "name": "pg-bad-port",
                "title": "Bad Port",
                "project_id": 2,
                "is_replica": True,
                "replica_source_id": 10,
                "replica_source_port": 70000,
            }
        )


def test_pgsql_replica_form_metadata(client: TestClient):
    """Verify replication fieldset, relationship widget, and internal fields."""
    resp = client.get("/api/v1/platform/pgsql/_create-form")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "promoted_from_id" in data["internal_fields"]

    widgets = data["widgets"]
    assert widgets["is_replica"]["fieldset"] == "replication"
    assert widgets["replica_source_id"]["type"] == "relationship"
    assert widgets["replica_source_id"]["endpoint"] == "/api/v1/platform/pgsql"
    assert widgets["replication_mode"]["type"] == "select"


@pytest.mark.asyncio
async def test_backup_disabled_on_replica():
    """Backups cannot be triggered or available on a DR replica."""
    svc = _make_service()
    replica = PgSqlPlatform(
        id=2,
        name="pg-dr",
        project_id=2,
        is_replica=True,
        replica_source_id=1,
        replication_mode="object_store",
    )
    svc.platform_state = AsyncMock(
        return_value=PgSqlPlatformState(platform_id=2, active=True, status="online")
    )

    backup_action = PgSqlBackupAction(replica, svc)
    assert await backup_action.available() is False

    promote_action = PgSqlPromoteAction(replica, svc)
    assert await promote_action.available() is True

    with pytest.raises(ValueError, match="replica"):
        await svc.trigger_backup(replica)


def test_replica_templates_render_object_store_and_streaming():
    """Verify templates render replica mode, ro pooler, and secrets properly."""
    import os
    from citadel.platform_service.pgsql import service as pgsql_service_mod

    tmpl_dir = os.path.join(os.path.dirname(pgsql_service_mod.__file__), "templates")
    env = Environment(loader=FileSystemLoader(tmpl_dir))
    env.filters["k8s_resource"] = lambda v, u="": f"{v}{u}"

    # 1. Object store replica
    ctx_obj = {
        "name": "pg-dr",
        "namespace": "dr-ns",
        "project_name": "dr-proj",
        "project_title": "DR Project",
        "service_title": "PG DR",
        "chart_repo": "ghcr.io/dataxera/citadel/charts",
        "chart_name": "pgsql",
        "chart_version": "0.1.0",
        "instances": 3,
        "image_name": "ghcr.io/dataxera/citadel/pgsql:18-rev.1",
        "pgbouncer_image": "ghcr.io/cloudnative-pg/pgbouncer:1.25.1",
        "storage_size": "10Gi",
        "cpu_request": 0.5,
        "cpu_limit": 1.0,
        "mem_request": 2.0,
        "mem_limit": 2.0,
        "pg_shared_buffers": "512MB",
        "pg_effective_cache_size": "1536MB",
        "pg_work_mem": "8MB",
        "pg_maintenance_work_mem": "128MB",
        "pg_max_connections": 100,
        "pgbouncer_pool_mode": "transaction",
        "pgbouncer_pool_size": 50,
        "enable_loadbalancer": True,
        "is_replica": True,
        "replication_mode": "object_store",
        "replica_source_cluster": "pg-primary",
        "replica_backup_destination": "s3://backups/pg-primary",
        "replica_s3_endpoint_url": "https://s3.example.com",
        "replica_s3_access_key": "AKIA",
        "replica_s3_secret_key": "SECRET",
        "enable_backup": False,
    }
    cluster_yaml = env.get_template("10-cluster.yml.j2").render(**ctx_obj)
    assert "mode: replica" in cluster_yaml
    assert "replicationMode: object_store" in cluster_yaml
    assert "type: ro" in cluster_yaml
    assert "type: rw" not in cluster_yaml
    assert "scheduledBackups" not in cluster_yaml

    secret_yaml = env.get_template("01-secret.yml.j2").render(**ctx_obj)
    assert "pg-dr-replica-s3-secret" in secret_yaml

    svc_yaml = env.get_template("20-services.yml.j2").render(**ctx_obj)
    assert "cnpg.io/poolerName: pg-dr-pooler-ro" in svc_yaml

    cert_yaml = env.get_template("05-certificate.yml.j2").render(**ctx_obj)
    assert "pg-dr-pooler-ro" in cert_yaml

    # 2. Hybrid streaming + object_store replica
    ctx_hybrid = {
        **ctx_obj,
        "replication_mode": "hybrid",
        "replica_source_host": "pg-primary-rw.prod-ns.svc.cluster.local",
        "replica_source_port": 5432,
        "replica_tls_ca_crt": "CA_PEM",
        "replica_tls_crt": "CERT_PEM",
        "replica_tls_key": "KEY_PEM",
    }
    hybrid_cluster_yaml = env.get_template("10-cluster.yml.j2").render(**ctx_hybrid)
    assert "replicationMode: hybrid" in hybrid_cluster_yaml
    assert "pg-primary-rw.prod-ns.svc.cluster.local" in hybrid_cluster_yaml
    assert "pg-dr-replica-tls-secret" in hybrid_cluster_yaml

    hybrid_secret_yaml = env.get_template("01-secret.yml.j2").render(**ctx_hybrid)
    assert "pg-dr-replica-tls-secret" in hybrid_secret_yaml
    assert "pg-dr-replica-s3-secret" in hybrid_secret_yaml

    # 3. Single-instance replica uses rw pooler (since -ro service has 0 endpoints when instances == 1)
    ctx_single = {**ctx_obj, "instances": 1}
    single_cluster_yaml = env.get_template("10-cluster.yml.j2").render(**ctx_single)
    assert "type: rw" in single_cluster_yaml
    assert "type: ro" not in single_cluster_yaml
    single_svc_yaml = env.get_template("20-services.yml.j2").render(**ctx_single)
    assert "cnpg.io/poolerName: pg-dr-pooler-rw" in single_svc_yaml


@pytest.mark.asyncio
async def test_create_replica_and_promote():
    """Verify create_replica and promote workflows."""
    svc = _make_service()
    primary = PgSqlPlatform(
        id=1,
        name="pg-primary",
        title="Primary PG",
        project_id=10,
        backup_destination="s3://backups/pg-primary",
        s3_storage_id=5,
        enable_backup=True,
    )
    svc.create = AsyncMock(side_effect=lambda m: m)
    svc.deploy = AsyncMock()
    svc.update = AsyncMock(side_effect=lambda id_, m: m)
    svc.decommission = AsyncMock()
    svc.get = AsyncMock(return_value=primary)

    # 1. Create DR replica
    replica = await svc.create_replica(
        primary,
        target_name="pg-dr",
        target_project_id=20,
        replication_mode="object_store",
        deploy=True,
    )
    assert replica.is_replica is True
    assert replica.replica_source_id == 1
    assert replica.replication_mode == "object_store"
    assert replica.project_id == 20
    assert replica.enable_backup is False
    svc.deploy.assert_awaited_once_with(replica)

    # 2. Promote DR replica
    svc.deploy.reset_mock()
    replica.id = 2
    promoted = await svc.promote(replica)
    assert promoted.is_replica is False
    assert promoted.replica_source_id is None
    assert promoted.promoted_from_id == 1
    svc.deploy.assert_awaited_once()

    # Promoting a non-replica fails
    with pytest.raises(ValueError, match="not a DR replica"):
        await svc.promote(promoted)


@pytest.mark.asyncio
async def test_poller_inherits_credentials_for_replica():
    """DR replica poller inherits db_user, db_pass, and db_name from source primary state."""
    from citadel.platform_service.pgsql.poller import PgSQLPoller

    svc = _make_service()
    primary = PgSqlPlatform(id=1, name="pg-primary", title="Primary", project_id=10)
    replica = PgSqlPlatform(
        id=2,
        name="pg-dr",
        title="DR",
        project_id=20,
        is_replica=True,
        replica_source_id=1,
        replication_mode="object_store",
    )
    primary_state = PgSqlPlatformState(
        platform_id=1,
        active=True,
        status="online",
        db_user="app",
        db_pass="enc-secret",
        db_name="app",
    )
    replica_state = PgSqlPlatformState(
        platform_id=2,
        active=True,
        status="pending",
    )

    async def _get_state(m):
        return primary_state if m.id == 1 else replica_state

    svc.get = AsyncMock(return_value=primary)
    svc.platform_state = AsyncMock(side_effect=_get_state)
    svc.refresh_state_before_poll_write = AsyncMock(return_value=(replica_state, True))

    poller = PgSQLPoller(svc, replica)
    with patch(
        "citadel.platform_service.pgsql.poller.asyncio.to_thread",
        new=AsyncMock(return_value=("online", "Phase: Cluster in healthy state", {}, [], [], {})),
    ):
        await poller.poll()

    assert replica_state.db_user == "app"
    assert replica_state.db_pass == "enc-secret"
    assert replica_state.db_name == "app"
    assert replica_state.extra_data["pgbouncer_host"] == "pg-dr-pooler-ro.proj-ns.svc.cluster.local"
