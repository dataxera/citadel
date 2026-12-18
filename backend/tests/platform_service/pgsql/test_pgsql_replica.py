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
    session.commit = AsyncMock()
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
    assert widgets["replication_mode"]["options"][0]["value"] == "streaming"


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


def test_parse_pg_lsn():
    """Parse PostgreSQL LSN strings into 64-bit byte offsets."""
    from citadel.platform_service.pgsql.service import _parse_pg_lsn

    assert _parse_pg_lsn("0/0") == 0
    assert _parse_pg_lsn("0/3000148") == 0x3000148
    assert _parse_pg_lsn("1/00000100") == (1 << 32) + 0x100
    assert _parse_pg_lsn(" 2/A ") == (2 << 32) + 0xA
    assert _parse_pg_lsn("") is None
    assert _parse_pg_lsn(None) is None
    assert _parse_pg_lsn("invalid") is None
    assert _parse_pg_lsn("0/ZZZZ") is None


def test_compute_sync_state_variants():
    """Compute DR sync_state across synchronized, catching_up, disconnected, initializing, and unknown."""
    from citadel.platform_service.pgsql.service import _compute_sync_state

    # 1. Synchronized (streaming, 0 lag)
    state, msg = _compute_sync_state(
        replication_mode="streaming",
        replica_phase="Cluster in healthy state",
        in_recovery=True,
        replica_timeline=1,
        source_reachable=True,
        source_timeline=1,
        lag_bytes=0,
        lag_seconds=0.0,
        receive_lsn="0/3000148",
        replay_lsn="0/3000148",
        wal_receiver_status="streaming",
    )
    assert state == "synchronized"
    assert "synchronized" in msg.lower()

    # 2. Catching up (lag_bytes > 0)
    state, msg = _compute_sync_state(
        replication_mode="object_store",
        replica_phase="Cluster in healthy state",
        in_recovery=True,
        replica_timeline=1,
        source_reachable=True,
        source_timeline=1,
        lag_bytes=16 * 1024 * 1024,
        lag_seconds=12.5,
        receive_lsn="0/4000000",
        replay_lsn="0/3000000",
        wal_receiver_status=None,
    )
    assert state == "catching_up"
    assert "behind" in msg.lower()

    # 3. Disconnected (streaming mode without active WAL receiver)
    state, _ = _compute_sync_state(
        replication_mode="streaming",
        replica_phase="Cluster in healthy state",
        in_recovery=True,
        replica_timeline=1,
        source_reachable=True,
        source_timeline=1,
        lag_bytes=0,
        lag_seconds=0.0,
        receive_lsn="0/3000148",
        replay_lsn="0/3000148",
        wal_receiver_status="stopping",
    )
    assert state == "disconnected"

    # 4. Disconnected (timeline divergence)
    state, msg = _compute_sync_state(
        replication_mode="object_store",
        replica_phase="Cluster in healthy state",
        in_recovery=True,
        replica_timeline=2,
        source_reachable=True,
        source_timeline=1,
        lag_bytes=0,
        lag_seconds=0.0,
        receive_lsn="0/3000148",
        replay_lsn="0/3000148",
        wal_receiver_status=None,
    )
    assert state == "disconnected"
    assert "timeline" in msg.lower()

    # 5. Initializing
    state, _ = _compute_sync_state(
        replication_mode="object_store",
        replica_phase="Setting up primary",
        in_recovery=None,
        replica_timeline=None,
        source_reachable=True,
        source_timeline=1,
        lag_bytes=None,
        lag_seconds=None,
        receive_lsn=None,
        replay_lsn=None,
        wal_receiver_status=None,
    )
    assert state == "initializing"

    # 6. Unknown (source unreachable)
    state, _ = _compute_sync_state(
        replication_mode="object_store",
        replica_phase="Cluster in healthy state",
        in_recovery=True,
        replica_timeline=1,
        source_reachable=False,
        source_timeline=None,
        lag_bytes=None,
        lag_seconds=3.0,
        receive_lsn="0/3000148",
        replay_lsn="0/3000148",
        wal_receiver_status=None,
    )
    assert state == "unknown"


@pytest.mark.asyncio
async def test_get_replication_status_non_replica_rejected():
    """get_replication_status raises ValueError for non-replica clusters."""
    svc = _make_service()
    primary = PgSqlPlatform(id=1, name="pg-primary", project_id=10, is_replica=False)
    with pytest.raises(ValueError, match="not a DR replica"):
        await svc.get_replication_status(primary)


@pytest.mark.asyncio
async def test_get_replication_status_synchronized_and_lagging():
    """get_replication_status compares replica and source LSNs and handles unreachable source."""
    svc = _make_service()
    primary = PgSqlPlatform(id=1, name="pg-primary", title="Primary PG", project_id=10)
    replica = PgSqlPlatform(
        id=2,
        name="pg-dr",
        title="DR PG",
        project_id=20,
        is_replica=True,
        replica_source_id=1,
        replication_mode="streaming",
    )
    svc.get = AsyncMock(return_value=primary)
    svc._build_k8s_client = MagicMock(return_value=MagicMock())

    replica_cr = {
        "status": {
            "phase": "Cluster in healthy state",
            "readyInstances": 3,
            "instances": 3,
            "currentPrimary": "pg-dr-1",
            "timelineID": 1,
        }
    }
    source_cr = {
        "status": {
            "phase": "Cluster in healthy state",
            "readyInstances": 3,
            "instances": 3,
            "currentPrimary": "pg-primary-1",
            "timelineID": 1,
        }
    }

    custom_api = MagicMock()
    custom_api.get_namespaced_custom_object = MagicMock(
        side_effect=lambda **kw: replica_cr if kw["name"] == "pg-dr" else source_cr
    )

    def _fake_exec(_core_v1, _ns, pod_name, sql):
        if pod_name == "pg-dr-1" and "pg_is_in_recovery" in sql:
            return "t|0/3000148|0/3000148|2026-12-17 10:00:00+00|0.0"
        if pod_name == "pg-dr-1" and "pg_stat_wal_receiver" in sql:
            return "streaming|pg-primary-rw|5432|0/3000148|0/3000148|0/3000148|2026-12-17 10:00:00+00"
        if pod_name == "pg-primary-1" and "pg_current_wal_lsn" in sql:
            return "0/3000148|5|000000010000000000000003|2026-12-17 09:59:55+00|0"
        return ""

    with (
        patch("citadel.platform_service.pgsql.service.client.CustomObjectsApi", return_value=custom_api),
        patch("citadel.platform_service.pgsql.service.client.CoreV1Api", return_value=MagicMock()),
        patch("citadel.platform_service.pgsql.service._exec_pg_sql", side_effect=_fake_exec),
    ):
        res = await svc.get_replication_status(replica)

    assert res["sync_state"] == "synchronized"
    assert res["lag_bytes"] == 0
    assert res["replica"]["replay_lsn"] == "0/3000148"
    assert res["source"]["current_lsn"] == "0/3000148"
    assert res["wal_receiver"]["status"] == "streaming"

    # Now simulate source ahead by 1 MiB (0x100000 bytes)
    def _fake_exec_lagging(_core_v1, _ns, pod_name, sql):
        if pod_name == "pg-primary-1" and "pg_current_wal_lsn" in sql:
            return "0/3100148|5|000000010000000000000003|2026-12-17 09:59:55+00|0"
        return _fake_exec(_core_v1, _ns, pod_name, sql)

    with (
        patch("citadel.platform_service.pgsql.service.client.CustomObjectsApi", return_value=custom_api),
        patch("citadel.platform_service.pgsql.service.client.CoreV1Api", return_value=MagicMock()),
        patch("citadel.platform_service.pgsql.service._exec_pg_sql", side_effect=_fake_exec_lagging),
    ):
        res_lag = await svc.get_replication_status(replica)

    assert res_lag["sync_state"] == "catching_up"
    assert res_lag["lag_bytes"] == 0x100000

    # Source unreachable -> graceful unknown state
    svc.get = AsyncMock(side_effect=RuntimeError("source deleted"))
    with (
        patch("citadel.platform_service.pgsql.service.client.CustomObjectsApi", return_value=custom_api),
        patch("citadel.platform_service.pgsql.service.client.CoreV1Api", return_value=MagicMock()),
        patch("citadel.platform_service.pgsql.service._exec_pg_sql", side_effect=_fake_exec),
    ):
        res_unlinked = await svc.get_replication_status(replica)

    assert res_unlinked["sync_state"] == "unknown"
    assert res_unlinked["source"]["reachable"] is False

    # Streaming received_tli takes precedence over stale pg_control_checkpoint timeline_id
    def _fake_exec_tli(core_v1, ns, pod, sql):
        if "pg_is_in_recovery" in sql:
            return "t|0/390000D8|0/390000D8|2026-12-17T14:50:00Z|0"
        if "pg_control_checkpoint" in sql:
            return "6"
        if "pg_stat_wal_receiver" in sql:
            return "streaming|pgsql-primary-rw|5432|0/390000D8|0/390000D8|0/390000D8|2026-12-17T14:50:00Z|7"
        if "pg_current_wal_lsn" in sql:
            return "0/390000D8|1|000000070000000000000039|2026-12-17T14:50:00Z|0"
        return ""

    custom_api.get_namespaced_custom_object.side_effect = [
        {"status": {"phase": "Cluster in healthy state", "readyInstances": 1, "instances": 1, "currentPrimary": "pg-dr-1"}},
        {"status": {"phase": "Cluster in healthy state", "readyInstances": 1, "instances": 1, "currentPrimary": "pg-primary-1", "timelineID": 7}},
    ]
    svc.get = AsyncMock(return_value=primary)
    with (
        patch("citadel.platform_service.pgsql.service.client.CustomObjectsApi", return_value=custom_api),
        patch("citadel.platform_service.pgsql.service.client.CoreV1Api", return_value=MagicMock()),
        patch("citadel.platform_service.pgsql.service._exec_pg_sql", side_effect=_fake_exec_tli),
    ):
        res_tli = await svc.get_replication_status(replica)

    assert res_tli["sync_state"] == "synchronized"
    assert res_tli["replica"]["timeline_id"] == 7


def test_pgsql_replication_status_endpoint(client: TestClient):
    """Verify GET /_replication-status route returns 200 for replica and 422 for non-replica."""
    paths = {route.path for route in client.app.routes}
    assert "/api/v1/platform/pgsql/{id}/_replication-status" in paths

    mock_svc = _make_service()
    mock_model = PgSqlPlatform(id=42, name="pg-dr", project_id=1, is_replica=True)
    mock_svc.get = AsyncMock(return_value=mock_model)
    mock_svc.get_replication_status = AsyncMock(
        return_value={
            "is_replica": True,
            "replication_mode": "streaming",
            "sync_state": "synchronized",
            "sync_message": "Synchronized",
            "lag_bytes": 0,
        }
    )

    client.app.dependency_overrides[PgSqlPlatformService.get_service] = lambda: mock_svc
    try:
        resp = client.get("/api/v1/platform/pgsql/42/_replication-status")
        assert resp.status_code == 200
        assert resp.json()["data"]["sync_state"] == "synchronized"

        mock_svc.get_replication_status = AsyncMock(side_effect=ValueError("Cluster is not a DR replica"))
        resp_err = client.get("/api/v1/platform/pgsql/42/_replication-status")
        assert resp_err.status_code == 422
    finally:
        client.app.dependency_overrides.pop(PgSqlPlatformService.get_service, None)


@pytest.mark.asyncio
async def test_stop_and_start_cluster_actions_and_poller():
    """Verify stop_cluster / start_cluster actions, template rendering, and poller status."""
    from pathlib import Path
    from jinja2 import Environment, FileSystemLoader
    from citadel.platform_service.pgsql.actions import (
        PgSqlStartClusterAction,
        PgSqlStopClusterAction,
    )
    from citadel.platform_service.pgsql.poller import PgSQLPoller

    svc = _make_service()
    model = PgSqlPlatform(
        id=10,
        name="pg-main",
        title="PG Main",
        project_id=1,
        instances=3,
        is_stopped=False,
    )
    state = PgSqlPlatformState(id=1, platform_id=10, active=True, status="online")
    svc.platform_state = AsyncMock(return_value=state)
    svc.deploy = AsyncMock()
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns-prod")
    svc._build_k8s_client = MagicMock(return_value=MagicMock())
    svc.refresh_state_before_poll_write = AsyncMock(return_value=(state, True))

    stop_action = PgSqlStopClusterAction(model, svc)
    start_action = PgSqlStartClusterAction(model, svc)
    assert await stop_action.available() is True
    assert await start_action.available() is False

    custom_api = MagicMock()
    with patch("citadel.platform_service.pgsql.service.client.CustomObjectsApi", return_value=custom_api):
        res_stop = await stop_action()
    assert res_stop["status"] == "stopped"
    assert model.is_stopped is True
    svc.deploy.assert_awaited_once_with(model)
    assert await stop_action.available() is False
    assert await start_action.available() is True

    # Template renders hibernated: true when is_stopped is True
    template_dir = Path(__file__).resolve().parents[3] / "src/citadel/platform_service/pgsql/templates"
    env = Environment(loader=FileSystemLoader(str(template_dir)))
    env.filters["k8s_resource"] = lambda v, u="": f"{v}{u}"
    rendered = env.get_template("10-cluster.yml.j2").render(
        name="pg-main",
        project_name="proj",
        namespace="ns-prod",
        chart_repo="ghcr.io/dataxera/citadel/charts",
        chart_version="0.1.0",
        chart_name="pgsql",
        image_name="postgres:18",
        pgbouncer_image="pgbouncer:1.25",
        instances=3,
        storage_size="5Gi",
        cpu_request=0.5,
        cpu_limit=1.0,
        mem_request=2.0,
        mem_limit=2.0,
        pg_shared_buffers="512MB",
        pg_effective_cache_size="1536MB",
        pg_work_mem="8MB",
        pg_maintenance_work_mem="128MB",
        pg_max_connections=100,
        pgbouncer_pool_mode="transaction",
        pgbouncer_pool_size=50,
        is_replica=False,
        is_stopped=True,
    )
    assert "hibernated: true" in rendered

    # Poller reports stopped when is_stopped is True
    poller = PgSQLPoller(svc, model)
    with patch("citadel.platform_service.pgsql.poller.config.load_incluster_config"), patch(
        "citadel.platform_service.pgsql.poller.client.ApiClient", return_value=MagicMock()
    ), patch("citadel.platform_service.pgsql.poller.client.CustomObjectsApi", return_value=custom_api), patch(
        "citadel.platform_service.pgsql.poller.client.CoreV1Api", return_value=MagicMock()
    ):
        custom_api.get_namespaced_custom_object.return_value = {
            "metadata": {"annotations": {"cnpg.io/hibernation": "on"}},
            "status": {"phase": "Cluster in hibernation", "instances": 3, "readyInstances": 0},
        }
        await poller.poll()
    assert state.status == "stopped"

    # Start cluster
    svc.deploy.reset_mock()
    with patch("citadel.platform_service.pgsql.service.client.CustomObjectsApi", return_value=custom_api):
        res_start = await start_action()
    assert res_start["status"] == "started"
    assert model.is_stopped is False
    svc.deploy.assert_awaited_once_with(model)


def test_background_task_runs_endpoint(client: TestClient):
    """Verify GET /api/v1/background-task-runs route returns filtered historical runs."""
    paths = {route.path for route in client.app.routes}
    assert "/api/v1/background-task-runs" in paths

    with patch(
        "citadel.tasks.tracker.list_task_runs",
        new=AsyncMock(
            return_value=[
                {
                    "id": 1,
                    "task_type": "pgsql_failover",
                    "resource_type": "pgsql",
                    "resource_id": 42,
                    "related_resource_type": "pgsql",
                    "related_resource_id": 10,
                    "operation": "promote",
                    "status": "completed",
                    "steps": [],
                }
            ]
        ),
    ) as mock_list:
        resp = client.get(
            "/api/v1/background-task-runs?task_type=pgsql_failover&resource_type=pgsql&resource_id=42"
        )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert len(data) == 1
    assert data[0]["id"] == 1
    assert data[0]["task_type"] == "pgsql_failover"
    mock_list.assert_awaited_once()


@pytest.mark.asyncio
async def test_streaming_is_default_replication_mode():
    """Verify streaming is the default DR replication mode across model, payload, service, and template."""
    import os
    from citadel.platform_service.pgsql import service as pgsql_service_mod
    from citadel.platform_service.pgsql.service import build_promote_dr_state
    from citadel.platform_service.pgsql.views import CreateReplicaPayload

    # 1. Model default
    default_model = PgSqlPlatform(
        name="pg-dr-default",
        project_id=2,
        is_replica=True,
        replica_source_id=10,
    )
    assert default_model.replication_mode == "streaming"

    # 2. View payload default
    payload = CreateReplicaPayload(target_name="pg-dr-default")
    assert payload.replication_mode == "streaming"

    # 3. Promote DR state builder default
    dr_state = build_promote_dr_state(source_id=10)
    assert dr_state["context"]["replication_mode"] == "streaming"

    # 4. Service create_replica default
    svc = _make_service()
    primary = PgSqlPlatform(id=1, name="pg-primary", title="Primary PG", project_id=10)
    svc.create = AsyncMock(side_effect=lambda m: m)
    svc.deploy = AsyncMock()
    created = await svc.create_replica(primary, target_name="pg-dr-default", deploy=False)
    assert created.replication_mode == "streaming"

    # 5. Template default when replication_mode is omitted
    tmpl_dir = os.path.join(os.path.dirname(pgsql_service_mod.__file__), "templates")
    env = Environment(loader=FileSystemLoader(tmpl_dir))
    env.filters["k8s_resource"] = lambda v, u="": f"{v}{u}"
    cluster_yaml = env.get_template("10-cluster.yml.j2").render(
        name="pg-dr-default",
        namespace="dr-ns",
        project_name="dr-proj",
        chart_repo="ghcr.io/dataxera/citadel/charts",
        chart_name="pgsql",
        chart_version="0.1.0",
        instances=3,
        image_name="ghcr.io/dataxera/citadel/pgsql:18-rev.1",
        pgbouncer_image="ghcr.io/cloudnative-pg/pgbouncer:1.25.1",
        storage_size="10Gi",
        cpu_request=0.5,
        cpu_limit=1.0,
        mem_request=2.0,
        mem_limit=2.0,
        pg_shared_buffers="512MB",
        pg_effective_cache_size="1536MB",
        pg_work_mem="8MB",
        pg_maintenance_work_mem="128MB",
        pg_max_connections=100,
        pgbouncer_pool_mode="transaction",
        pgbouncer_pool_size=50,
        enable_loadbalancer=True,
        is_replica=True,
        replica_source_cluster="pg-primary",
        enable_backup=False,
    )
    assert "replicationMode: streaming" in cluster_yaml


@pytest.mark.asyncio
async def test_reject_object_store_replication_without_backup():
    """Reject object_store and hybrid replication when source cluster has no backup configured."""
    from citadel.fw.exc import FieldValidationError

    svc = _make_service()
    source_no_backup = PgSqlPlatform(
        id=10,
        name="pg-primary-no-bak",
        title="Primary No Backup",
        project_id=2,
        backup_destination=None,
    )
    svc.session.get = AsyncMock(return_value=source_no_backup)

    # 1. create_replica rejects object_store and hybrid without backup_destination
    for mode in ("object_store", "hybrid"):
        with pytest.raises(ValueError, match="backup destination"):
            await svc.create_replica(
                source_no_backup,
                target_name="pg-dr-fail",
                replication_mode=mode,
                deploy=False,
            )

    # 2. validate_data (used by standard create) rejects object_store and hybrid without backup_destination
    with patch("citadel.platform_service.base.PlatformService.validate_data", new=AsyncMock(side_effect=lambda d, mode=None: d)):
        for mode in ("object_store", "hybrid"):
            replica_data = PgSqlPlatform(
                name="pg-dr-fail",
                project_id=2,
                is_replica=True,
                replica_source_id=10,
                replication_mode=mode,
            )
            with pytest.raises(FieldValidationError) as exc_info:
                await svc.validate_data(replica_data, mode="create")
            assert exc_info.value.status_code == 422

        # streaming succeeds without backup_destination
        streaming_data = PgSqlPlatform(
            name="pg-dr-stream",
            project_id=2,
            is_replica=True,
            replica_source_id=10,
            replication_mode="streaming",
        )
        validated = await svc.validate_data(streaming_data, mode="create")
        assert validated.replication_mode == "streaming"

    # 3. update rejects switching an existing replica to object_store or hybrid without backup_destination
    existing_replica = PgSqlPlatform(
        id=20,
        name="pg-dr-stream",
        project_id=2,
        is_replica=True,
        replica_source_id=10,
        replication_mode="streaming",
    )
    svc.get = AsyncMock(return_value=existing_replica)
    update_payload = PgSqlPlatform.model_construct(replication_mode="object_store")
    update_payload.__pydantic_fields_set__ = {"replication_mode"}
    with pytest.raises(FieldValidationError) as exc_info:
        await svc.update(20, update_payload)
    assert exc_info.value.status_code == 422


def test_cilium_global_service_templates_for_primary_and_cross_cluster_replica():
    """Verify 20-services.yml.j2 and 05-certificate.yml.j2 render Cilium global/shadow services and SANs."""
    import os
    from citadel.platform_service.pgsql import service as pgsql_service_mod

    tmpl_dir = os.path.join(os.path.dirname(pgsql_service_mod.__file__), "templates")
    env = Environment(loader=FileSystemLoader(tmpl_dir))

    # 1. Primary cluster renders <name>-repl with global=true, shared=true
    primary_ctx = {
        "name": "pg-prod",
        "namespace": "prod-ns",
        "project_name": "prod",
        "project_title": "Prod",
        "service_title": "PG Prod",
        "instances": 3,
        "enable_loadbalancer": False,
        "is_replica": False,
        "is_cross_cluster_cilium": False,
    }
    primary_svc_yaml = env.get_template("20-services.yml.j2").render(**primary_ctx)
    assert "name: pg-prod-repl" in primary_svc_yaml
    assert "namespace: prod-ns" in primary_svc_yaml
    assert 'service.cilium.io/global: "true"' in primary_svc_yaml
    assert 'service.cilium.io/shared: "true"' in primary_svc_yaml
    assert "cnpg.io/instanceRole: primary" in primary_svc_yaml
    assert "cilium-shadow" not in primary_svc_yaml

    # Certificate SANs include <name>-repl
    cert_yaml = env.get_template("05-certificate.yml.j2").render(**primary_ctx)
    assert "pg-prod-repl.prod-ns.svc.cluster.local" in cert_yaml
    assert "pg-prod-repl.prod-ns.svc" in cert_yaml

    # 2. Cross-cluster streaming/hybrid replica renders shadow <source>-repl in <source_ns>
    replica_ctx = {
        "name": "pg-dr",
        "namespace": "dr-ns",
        "project_name": "dr",
        "project_title": "DR",
        "service_title": "PG DR",
        "instances": 3,
        "enable_loadbalancer": False,
        "is_replica": True,
        "is_cross_cluster_cilium": True,
        "replica_source_cluster": "pg-prod",
        "replica_source_namespace": "prod-ns",
    }
    replica_svc_yaml = env.get_template("20-services.yml.j2").render(**replica_ctx)
    assert "name: pg-prod-repl" in replica_svc_yaml
    assert "namespace: prod-ns" in replica_svc_yaml
    assert 'service.cilium.io/global: "true"' in replica_svc_yaml
    assert 'service.cilium.io/shared: "false"' in replica_svc_yaml
    assert 'service.cilium.io/affinity: "remote"' in replica_svc_yaml
    assert 'citadel.dataxera.com/cilium-shadow: "true"' in replica_svc_yaml
    assert "name: pg-dr-repl" not in replica_svc_yaml

    # 3. Same-cluster replica renders neither primary -repl nor shadow -repl
    same_cluster_ctx = {
        **replica_ctx,
        "is_cross_cluster_cilium": False,
    }
    same_svc_yaml = env.get_template("20-services.yml.j2").render(**same_cluster_ctx)
    assert "pg-prod-repl" not in same_svc_yaml
    assert "pg-dr-repl" not in same_svc_yaml

    # 4. Same name & same namespace across two clusters: shadow uses non-matching selector
    collision_ctx = {
        **replica_ctx,
        "name": "pg-prod",
        "namespace": "prod-ns",
        "replica_source_cluster": "pg-prod",
        "replica_source_namespace": "prod-ns",
    }
    collision_svc_yaml = env.get_template("20-services.yml.j2").render(**collision_ctx)
    assert 'citadel.dataxera.com/cilium-shadow: "true"' in collision_svc_yaml
    assert "cnpg.io/instanceRole: primary" not in collision_svc_yaml


@pytest.mark.asyncio
async def test_template_vars_cross_cluster_vs_same_cluster_cilium():
    """Verify template_vars resolves Cilium global host across clusters and -rw host within the same cluster."""
    svc = _make_service()
    primary = PgSqlPlatform(id=1, name="pg-prod", title="Primary", project_id=10)
    replica = PgSqlPlatform(
        id=2,
        name="pg-dr",
        title="DR",
        project_id=20,
        is_replica=True,
        replica_source_id=1,
        replication_mode="streaming",
    )

    proj_c1 = MagicMock(id=10, name="prod", title="Prod", k8s_cluster_id=100, k8s_namespace="prod-ns")
    proj_c2 = MagicMock(id=20, name="dr", title="DR", k8s_cluster_id=200, k8s_namespace="dr-ns")

    svc.get = AsyncMock(return_value=primary)
    svc.platform_state = AsyncMock(return_value=None)
    svc.resolve_chart = AsyncMock(return_value=("repo", "pgsql", "0.1.5"))
    svc.resolve_image = AsyncMock(return_value=("img", "18"))
    svc.populate_scheduling_vars = MagicMock()
    svc._fetch_primary_replication_tls = AsyncMock(
        return_value={"ca.crt": "CA", "tls.crt": "CRT", "tls.key": "KEY"}
    )

    async def _resolve_ns(m):
        return "prod-ns" if m.project_id == 10 else "dr-ns"

    async def _project(m):
        return proj_c1 if m.project_id == 10 else proj_c2

    svc._resolve_namespace = AsyncMock(side_effect=_resolve_ns)
    svc.project = AsyncMock(side_effect=_project)

    # 1. Cross-cluster streaming -> pg-prod-repl.prod-ns.svc.cluster.local + shadow enabled
    v_cross = await svc.template_vars(replica)
    assert v_cross["is_cross_cluster"] is True
    assert v_cross["is_cross_cluster_cilium"] is True
    assert v_cross["replica_source_namespace"] == "prod-ns"
    assert v_cross["replica_source_host"] == "pg-prod-repl.prod-ns.svc.cluster.local"

    # 2. Manual replica_source_host override -> uses override and disables shadow
    replica.replica_source_host = "10.99.0.5"
    v_override = await svc.template_vars(replica)
    assert v_override["is_cross_cluster"] is True
    assert v_override["is_cross_cluster_cilium"] is False
    assert v_override["replica_source_host"] == "10.99.0.5"
    replica.replica_source_host = None

    # 3. Same-cluster streaming -> uses -rw and disables shadow
    proj_c2.k8s_cluster_id = 100
    v_same = await svc.template_vars(replica)
    assert v_same["is_cross_cluster"] is False
    assert v_same["is_cross_cluster_cilium"] is False
    assert v_same["replica_source_host"] == "pg-prod-rw.prod-ns.svc.cluster.local"

    # 4. Missing TLS secret during deploy raises RuntimeError (negative test)
    proj_c2.k8s_cluster_id = 200
    svc._fetch_primary_replication_tls = AsyncMock(return_value={})
    with pytest.raises(RuntimeError, match="replication TLS"):
        await svc.template_vars(replica)

    # 5. Missing TLS secret during decommission does NOT raise
    svc._decommissioning = True
    try:
        v_decomm = await svc.template_vars(replica)
        assert v_decomm["replica_source_host"] == "pg-prod-repl.prod-ns.svc.cluster.local"
    finally:
        svc._decommissioning = False


@pytest.mark.asyncio
async def test_deploy_cross_cluster_replica_prepares_primary_global_svc_and_namespace():
    """Deploying a cross-cluster streaming replica ensures primary -repl Service on Cluster A and source_ns on Cluster B."""
    svc = _make_service()
    primary = PgSqlPlatform(id=1, name="pg-prod", title="Primary", project_id=10)
    replica = PgSqlPlatform(
        id=2,
        name="pg-dr",
        title="DR",
        project_id=20,
        is_replica=True,
        replica_source_id=1,
        replication_mode="streaming",
    )

    proj_c1 = MagicMock(id=10, name="prod", title="Prod", k8s_cluster_id=100)
    proj_c2 = MagicMock(id=20, name="dr", title="DR", k8s_cluster_id=200)

    svc.get = AsyncMock(return_value=primary)
    svc.project = AsyncMock(side_effect=lambda m: proj_c1 if m.project_id == 10 else proj_c2)
    svc.kubeconfig = AsyncMock(side_effect=lambda m: "kc-c1" if m.project_id == 10 else "kc-c2")
    svc._resolve_namespace = AsyncMock(side_effect=lambda m: "prod-ns" if m.project_id == 10 else "dr-ns")
    svc._ensure_primary_cilium_global_service = AsyncMock()
    svc._ensure_namespace = AsyncMock()

    with patch("citadel.platform_service.base.PlatformService.deploy", new=AsyncMock()) as super_deploy:
        await svc.deploy(replica)

    svc._ensure_primary_cilium_global_service.assert_awaited_once_with(primary)
    svc._ensure_namespace.assert_awaited_once_with("kc-c2", "prod-ns")
    super_deploy.assert_awaited_once_with(replica)


@pytest.mark.asyncio
async def test_start_promote_records_source_and_target_names():
    """Verify start_promote records source/target cluster, project, and k8s metadata."""
    from citadel.service.k8s_cluster.model import K8sCluster
    from citadel.service.project.model import Project

    svc = _make_service()
    primary = PgSqlPlatform(id=1, name="pg-prod", title="Primary DB", project_id=10)
    replica = PgSqlPlatform(
        id=2,
        name="pg-dr",
        title="DR Standby",
        project_id=20,
        is_replica=True,
        replica_source_id=1,
        replication_mode="streaming",
    )
    proj_a = Project(id=10, name="prod", title="Production", k8s_cluster_id=100)
    proj_b = Project(id=20, name="dr", title="Disaster Recovery", k8s_cluster_id=200)
    k8s_a = K8sCluster(id=100, name="k8s-a", title="Cluster A")
    k8s_b = K8sCluster(id=200, name="k8s-b", title="Cluster B")
    state = MagicMock(active=True, extra_data={})

    async def fake_get(model_cls, obj_id):
        return {
            (PgSqlPlatform, 1): primary,
            (Project, 10): proj_a,
            (Project, 20): proj_b,
            (K8sCluster, 100): k8s_a,
            (K8sCluster, 200): k8s_b,
        }.get((model_cls, obj_id))

    svc.platform_state = AsyncMock(return_value=state)
    svc.session.get = AsyncMock(side_effect=fake_get)
    svc.session.commit = AsyncMock()
    svc.session.refresh = AsyncMock()
    svc.request = MagicMock()
    svc.request.state = MagicMock(user=MagicMock(email="ops@example.com"))

    fake_run = MagicMock(id=99)
    with (
        patch(
            "citadel.platform_service.pgsql.service.create_task_run",
            new=AsyncMock(return_value=fake_run),
        ) as mock_create_run,
        patch(
            "citadel.platform_service.pgsql.service.celery_app.send_task"
        ) as mock_send_task,
    ):
        dr_state = await svc.start_promote(replica)

    assert dr_state["context"]["source_id"] == 1
    assert dr_state["context"]["source_name"] == "pg-prod"
    assert dr_state["context"]["target_name"] == "pg-dr"
    assert dr_state["context"]["source_cluster"]["title"] == "Primary DB"
    assert dr_state["context"]["source_cluster"]["project_title"] == "Production"
    assert dr_state["context"]["source_cluster"]["k8s_cluster_title"] == "Cluster A"
    assert dr_state["context"]["target_cluster"]["title"] == "DR Standby"
    assert dr_state["context"]["target_cluster"]["project_title"] == "Disaster Recovery"
    assert dr_state["context"]["target_cluster"]["k8s_cluster_title"] == "Cluster B"
    mock_create_run.assert_awaited_once()
    assert mock_create_run.call_args.kwargs["context"]["source_cluster"]["name"] == "pg-prod"
    assert mock_create_run.call_args.kwargs["context"]["target_cluster"]["name"] == "pg-dr"
    mock_send_task.assert_called_once_with(
        "citadel.tasks.pgsql_dr_tasks.execute_pgsql_dr_task", args=[2]
    )

