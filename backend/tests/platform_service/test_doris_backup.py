# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Unit tests for coupled Apache Doris native SQL backup/restore helpers, service, and migration."""

from datetime import datetime, timezone
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from alembic import command
from alembic.config import Config
from fastapi import Request
from pydantic import ValidationError
import pytest
import sqlalchemy as sa
import yaml

from citadel.config import settings
from citadel.crypto import encrypt_password
from citadel.fw.model import AsyncSession
from citadel.platform_service.doris import (
    DorisPlatform,
    DorisPlatformService,
    DorisPlatformState,
)
from citadel.platform_service.doris.backup_helpers import (
    build_backup_snapshot_sql,
    build_create_repository_sql,
    build_doris_backup_script,
    build_drop_repository_sql,
    build_restore_snapshot_sql,
    delete_s3_backup_and_manifest,
    exec_doris_sql_in_fe_pod,
    get_s3_manifest,
    list_s3_manifests,
    manifest_prefix,
    parse_s3_uri,
    parse_tsv_rows,
    repository_name_for,
    should_use_path_style,
    snapshot_s3_prefix,
    validate_backup_id,
    validate_backup_timestamp,
    validate_identifier,
    validate_snapshot_name,
)
from citadel.platform_service.doris.poller import DorisPoller

settings.fernet_key = "EFw4cCjDgHhGuZAGlwXmQhXg134ZdHjb9SeqcszWeSU="


@pytest.fixture
def mock_service_deps():
    """Return mock FastAPI Request and AsyncSession objects."""
    request = MagicMock(spec=Request)
    request.state = SimpleNamespace(user=SimpleNamespace(email="ops@example.com", is_superadmin=True))
    session = MagicMock(spec=AsyncSession)
    mock_exec = MagicMock()
    mock_exec.all.return_value = []
    mock_exec.first.return_value = None
    session.exec = AsyncMock(return_value=mock_exec)
    session.flush = AsyncMock()
    session.add = MagicMock()
    session.get = AsyncMock(return_value=None)
    return request, session


def _make_s3_storage():
    """Build a mock S3Storage model with encrypted secret key."""
    return SimpleNamespace(
        id=10,
        name="minio",
        endpoint_url="https://minio.local:9000",
        region="us-east-1",
        access_key="AKIA_TEST",
        secret_key=encrypt_password("SUPER_SECRET_KEY"),
        verify_ssl=True,
    )


def test_doris_backup_model_validation():
    """Verify positive and negative validations for coupled Doris native backup fields."""
    valid = DorisPlatform.model_validate(
        {
            "name": "doris-bkp",
            "title": "Doris Backup",
            "project_id": 1,
            "enable_backup": True,
            "s3_storage_id": 5,
            "backup_destination": "s3://my-bucket/doris/backups",
            "backup_schedule": "30 3 * * *",
            "backup_retention_count": 14,
            "backup_databases": " analytics_db , sales_db , ANALYTICS_DB ",
        }
    )
    assert valid.enable_backup is True
    assert valid.backup_databases == "analytics_db,sales_db"
    assert valid.backup_retention_count == 14

    # enable_backup requires s3_storage_id and backup_destination
    with pytest.raises(ValidationError, match="s3_storage_id is required"):
        DorisPlatform.model_validate(
            {
                "name": "d1",
                "title": "D1",
                "project_id": 1,
                "enable_backup": True,
                "backup_destination": "s3://bucket/path",
            }
        )
    with pytest.raises(ValidationError, match="backup_destination is required"):
        DorisPlatform.model_validate(
            {
                "name": "d1",
                "title": "D1",
                "project_id": 1,
                "enable_backup": True,
                "s3_storage_id": 1,
            }
        )

    # Invalid S3 URI, cron, retention
    with pytest.raises(ValidationError, match="s3://"):
        DorisPlatform.model_validate(
            {"name": "d1", "title": "D1", "project_id": 1, "backup_destination": "https://nope"}
        )
    with pytest.raises(ValidationError, match="5-field cron"):
        DorisPlatform.model_validate(
            {"name": "d1", "title": "D1", "project_id": 1, "backup_schedule": "not a cron"}
        )
    with pytest.raises(ValidationError, match="1 and 365"):
        DorisPlatform.model_validate(
            {"name": "d1", "title": "D1", "project_id": 1, "backup_retention_count": 0}
        )

    # SQL injection and system databases rejected
    for bad_dbs in ("sales; DROP TABLE x", "db1,,db2", "information_schema", "__internal_schema", "mysql"):
        with pytest.raises(ValidationError):
            DorisPlatform.model_validate(
                {"name": "d1", "title": "D1", "project_id": 1, "backup_databases": bad_dbs}
            )


def test_backup_helpers_validation_sql_and_security():
    """Verify strict allow-lists, SQL builders, path-style detection, and TSV parsing."""
    assert repository_name_for("doris-prod-1") == "citadel_bkp_doris_prod_1"
    assert parse_s3_uri("s3://bkt/a/b/") == ("bkt", "a/b")
    assert manifest_prefix("a/b", "doris-1") == "a/b/_citadel_doris_backups/doris-1/"
    assert snapshot_s3_prefix("a/b", "citadel_bkp_d", "snap_1") == (
        "a/b/__palo_repository_citadel_bkp_d/__ss_snap_1/"
    )
    assert should_use_path_style("https://minio.internal:9000") is True
    assert should_use_path_style("https://s3.us-east-1.amazonaws.com") is False

    for bad_id in ("db; DROP TABLE t", "a-b", "a/b", ""):
        with pytest.raises(ValueError):
            validate_identifier(bad_id)
    for bad_snap in ("1snap", "snap-1", "snap;evil"):
        with pytest.raises(ValueError):
            validate_snapshot_name(bad_snap)
    for bad_ts in ("2026-12-21", "2026-12-21-01-02-03; DROP", "invalid"):
        with pytest.raises(ValueError):
            validate_backup_timestamp(bad_ts)
    for bad_bid in ("../evil", "a/b", "a\\b", "bad id"):
        with pytest.raises(ValueError):
            validate_backup_id(bad_bid)

    create_sql = build_create_repository_sql(
        "citadel_bkp_d",
        "s3://bkt/doris/",
        "https://minio.local:9000",
        "us-east-1",
        "ak",
        'sk"quote',
        read_only=True,
        use_path_style=True,
    )
    assert create_sql.startswith("CREATE READ ONLY REPOSITORY `citadel_bkp_d`")
    assert '"s3.secret_key" = "sk\\"quote"' in create_sql
    assert '"use_path_style" = "true"' in create_sql
    assert build_drop_repository_sql("citadel_bkp_d") == "DROP REPOSITORY `citadel_bkp_d`;"

    bkp_sql = build_backup_snapshot_sql("sales", "citadel_20261221_1", "citadel_bkp_d", timeout=1800)
    assert bkp_sql == "BACKUP SNAPSHOT `sales`.`citadel_20261221_1` TO `citadel_bkp_d`;"
    assert "PROPERTIES" not in bkp_sql

    # Backup script must also omit PROPERTIES to avoid Doris 4.1.5 ImmutableMap.remove bug
    script = build_doris_backup_script()
    assert 'PROPERTIES ("type" = "full"' not in script
    assert "BACKUP SNAPSHOT `{db_name}`.`{snap_name}` TO `{repo_name}`;" in script

    rst_sql = build_restore_snapshot_sql(
        "sales",
        "citadel_20261221_1",
        "citadel_bkp_d",
        "2026-12-21-02-00-00",
        replication_num=2,
        tables=["orders"],
    )
    assert "ON (`orders`)" in rst_sql
    assert '"backup_timestamp" = "2026-12-21-02-00-00"' in rst_sql
    assert '"replication_num" = "2"' in rst_sql

    rows = parse_tsv_rows("RepoName\tLocation\ncitadel_bkp_d\ts3://bkt/doris\n")
    assert rows == [{"RepoName": "citadel_bkp_d", "Location": "s3://bkt/doris"}]

    # Backup script compiles cleanly as valid Python 3
    script = build_doris_backup_script()
    compile(script, "doris_backup.py", "exec")


def test_backup_helpers_s3_manifest_and_delete_boundary():
    """Verify S3 manifest listing, lookup, and prefix-safe deletion."""
    manifest_new = {
        "backup_id": "bkp-20261221-020000",
        "repo_name": "citadel_bkp_d1",
        "created_at": "2026-12-21T02:00:00+00:00",
        "status": "completed",
        "databases": [{"database": "sales", "snapshot_name": "citadel_1", "status": "finished"}],
    }
    manifest_old = {
        "backup_id": "bkp-20261220-020000",
        "repo_name": "citadel_bkp_d1",
        "created_at": "2026-12-20T02:00:00+00:00",
        "status": "completed",
        "databases": [],
    }
    objects = {
        "p/_citadel_doris_backups/d1/bkp-20261221-020000.json": json.dumps(manifest_new).encode(),
        "p/_citadel_doris_backups/d1/bkp-20261220-020000.json": json.dumps(manifest_old).encode(),
        "p/__palo_repository_citadel_bkp_d1/__ss_citadel_1/data.bin": b"abc",
    }
    mock_paginator = MagicMock()
    mock_paginator.paginate.side_effect = lambda Bucket, Prefix: [
        {"Contents": [{"Key": k} for k in objects if k.startswith(Prefix)]}
    ]
    mock_s3 = MagicMock()
    mock_s3.get_paginator.return_value = mock_paginator
    mock_s3.get_object.side_effect = lambda Bucket, Key: {"Body": io.BytesIO(objects[Key])}

    listed = list_s3_manifests(mock_s3, "bkt", "p", "d1")
    assert [m["backup_id"] for m in listed] == ["bkp-20261221-020000", "bkp-20261220-020000"]

    fetched = get_s3_manifest(mock_s3, "bkt", "p", "d1", "bkp-20261221-020000")
    assert fetched["backup_id"] == "bkp-20261221-020000"

    deleted = delete_s3_backup_and_manifest(mock_s3, "bkt", "p", "d1", manifest_new)
    assert deleted == 2
    mock_s3.delete_objects.assert_called_once()
    mock_s3.delete_object.assert_called_once_with(
        Bucket="bkt", Key="p/_citadel_doris_backups/d1/bkp-20261221-020000.json"
    )

    # Path traversal in backup_id rejected
    with pytest.raises(ValueError, match="path traversal"):
        delete_s3_backup_and_manifest(
            mock_s3, "bkt", "p", "d1", {"backup_id": "../other", "databases": []}
        )


def test_exec_doris_sql_in_fe_pod_uses_stdin_json_and_sanitizes_errors():
    """Verify FE pod SQL exec sends credentials over stdin JSON and masks secret errors."""
    mock_pod = SimpleNamespace(
        metadata=SimpleNamespace(name="doris-1-fe-0"),
        status=SimpleNamespace(phase="Running", container_statuses=[SimpleNamespace(ready=True)]),
    )
    mock_core = MagicMock()
    mock_core.list_namespaced_pod.return_value = SimpleNamespace(items=[mock_pod])

    mock_ws = MagicMock()
    open_states = iter([True, False])
    mock_ws.is_open.side_effect = lambda: next(open_states, False)
    mock_ws.peek_stdout.return_value = True
    mock_ws.read_stdout.return_value = json.dumps({"rc": 0, "stdout": "Database\nsales\n", "stderr": ""}) + "\n"
    mock_ws.peek_stderr.return_value = False

    with patch("citadel.platform_service.doris.backup_helpers.k8s_stream", return_value=mock_ws) as mock_stream:
        out = exec_doris_sql_in_fe_pod(mock_core, "ns1", "doris-1", "topsecret", "SHOW DATABASES;")
    assert "sales" in out
    sent_payload = json.loads(mock_ws.write_stdin.call_args[0][0])
    assert sent_payload["password"] == "topsecret"
    assert "topsecret" not in str(mock_stream.call_args.kwargs["command"])
    mock_ws.close.assert_called_once()


@pytest.mark.asyncio
async def test_doris_backup_manifests_and_nullable_orm_columns(mock_service_deps):
    """Verify CronJob/ConfigMap/Secret rendering across enabled, manual-only, and legacy NULL columns."""
    request, session = mock_service_deps
    svc = DorisPlatformService(request, session)
    svc.project = AsyncMock(return_value=MagicMock(ingress_domain="apps.example.com"))
    svc._resolve_namespace = AsyncMock(return_value="proj1")
    mock_s3_svc = MagicMock(get=AsyncMock(return_value=_make_s3_storage()))

    model = DorisPlatform(
        name="doris-bkp",
        title="Doris Bkp",
        project_id=1,
        enable_backup=True,
        s3_storage_id=10,
        backup_destination="s3://my-bucket/doris",
        backup_schedule="0 4 * * *",
        backup_retention_count=10,
    )
    with patch(
        "citadel.platform_service.doris.service.S3StorageService.get_service",
        new=AsyncMock(return_value=mock_s3_svc),
    ):
        docs = [d for d in yaml.safe_load_all(await svc.render_manifests(model)) if d]

    assert any(d.get("kind") == "Secret" and d["metadata"]["name"] == "doris-bkp-backup-secret" for d in docs)
    assert any(d.get("kind") == "ConfigMap" and d["metadata"]["name"] == "doris-bkp-backup-scripts" for d in docs)
    cj = next(d for d in docs if d.get("kind") == "CronJob")
    assert cj["spec"]["schedule"] == "0 4 * * *"
    assert cj["spec"]["concurrencyPolicy"] == "Forbid"
    assert cj["spec"]["jobTemplate"]["spec"]["ttlSecondsAfterFinished"] >= 3600
    assert cj["spec"]["jobTemplate"]["spec"]["template"]["spec"]["restartPolicy"] == "Never"
    assert "serviceAccountName" not in cj["spec"]["jobTemplate"]["spec"]["template"]["spec"]

    # Manual-only (S3 configured, enable_backup=False) renders Secret + ConfigMap without CronJob
    model_manual = DorisPlatform(
        name="doris-man",
        title="Doris Manual",
        project_id=1,
        enable_backup=False,
        s3_storage_id=10,
        backup_destination="s3://my-bucket/doris",
    )
    with patch(
        "citadel.platform_service.doris.service.S3StorageService.get_service",
        new=AsyncMock(return_value=mock_s3_svc),
    ):
        docs_manual = [d for d in yaml.safe_load_all(await svc.render_manifests(model_manual)) if d]
    assert any(d.get("kind") == "ConfigMap" for d in docs_manual)
    assert not any(d.get("kind") == "CronJob" for d in docs_manual)

    # Simulated legacy NULL ORM columns do not raise TypeError
    legacy = DorisPlatform(name="doris-legacy", title="Legacy", project_id=1)
    legacy.enable_backup = None
    legacy.backup_schedule = None
    legacy.backup_retention_count = None
    legacy.backup_databases = None
    legacy_docs = [d for d in yaml.safe_load_all(await svc.render_manifests(legacy)) if d]
    assert not any(d.get("kind") == "CronJob" for d in legacy_docs)


@pytest.mark.asyncio
async def test_doris_list_backups_offline_k8s_and_poller_preserves_restore_state(mock_service_deps):
    """Verify list_backups still returns S3 manifests when K8s is unreachable and poller preserves restore_state."""
    request, session = mock_service_deps
    svc = DorisPlatformService(request, session)
    model = DorisPlatform(
        id=7,
        name="doris-prod",
        title="Doris Prod",
        project_id=1,
        enable_backup=True,
        s3_storage_id=10,
        backup_destination="s3://bkt/doris",
        admin_password=encrypt_password("pw"),
    )
    state = DorisPlatformState(
        platform_id=7,
        active=True,
        status="online",
        extra_data={"restore_state": {"status": "in_progress", "steps": []}},
    )
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(side_effect=RuntimeError("cluster offline"))
    mock_s3_svc = MagicMock(get=AsyncMock(return_value=_make_s3_storage()))
    fake_snaps = [{"backup_id": "bkp-1", "status": "completed", "databases": []}]

    with (
        patch(
            "citadel.platform_service.doris.service.S3StorageService.get_service",
            new=AsyncMock(return_value=mock_s3_svc),
        ),
        patch("citadel.platform_service.doris.service.build_s3_client", return_value=MagicMock()),
        patch("citadel.platform_service.doris.service.list_s3_manifests", return_value=fake_snaps),
    ):
        res = await svc.list_backups(model)
    assert res["configured"] is True
    assert res["snapshots"] == fake_snaps
    assert res["jobs"] == []
    assert res["restore_state"] == {"status": "in_progress", "steps": []}

    # Poller must preserve restore_state across polls
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="default")
    svc.project = AsyncMock(return_value=MagicMock(ingress_domain=None))
    svc.refresh_state_before_poll_write = AsyncMock(return_value=(state, True))
    with patch("asyncio.to_thread") as mock_thread:
        mock_thread.return_value = ("online", "Sync: Synced", {"sync": {"status": "Synced"}}, [], [])
        await DorisPoller(svc, model).poll()
    assert state.extra_data["restore_state"] == {"status": "in_progress", "steps": []}


@pytest.mark.asyncio
async def test_doris_start_restore_modes_and_rbac(mock_service_deps):
    """Verify start_restore supports same_cluster and existing_cluster, rejects new_cluster, and enforces RBAC."""
    request, session = mock_service_deps
    svc = DorisPlatformService(request, session)
    source = DorisPlatform(
        id=1,
        name="doris-src",
        title="Source",
        project_id=1,
        fe_replicas=1,
        be_replicas=2,
        s3_storage_id=10,
        backup_destination="s3://bkt/doris",
    )
    src_state = DorisPlatformState(platform_id=1, active=True, status="online", extra_data={})
    target_existing = DorisPlatform(
        id=2,
        name="doris-dst",
        title="Target",
        project_id=2,
        fe_replicas=1,
        be_replicas=4,
    )
    dst_state = DorisPlatformState(platform_id=2, active=True, status="online", extra_data={})
    manifest = {
        "backup_id": "bkp-1",
        "repo_name": "citadel_bkp_doris_src",
        "databases": [
            {
                "database": "sales",
                "snapshot_name": "citadel_1",
                "backup_timestamp": "2026-12-21-02-00-00",
                "status": "finished",
            }
        ],
    }

    mock_s3_svc = MagicMock(get=AsyncMock(return_value=_make_s3_storage()))
    svc.platform_state = AsyncMock(side_effect=lambda m: src_state if m.id == 1 else dst_state)
    svc.get = AsyncMock(return_value=target_existing)
    svc.post_process_model = AsyncMock(side_effect=lambda m: m)
    svc.create = AsyncMock(
        side_effect=lambda m: SimpleNamespace(
            **{**m.model_dump(), "id": 3, "name": m.name, "title": m.title}
        )
    )

    with (
        patch(
            "citadel.platform_service.doris.service.S3StorageService.get_service",
            new=AsyncMock(return_value=mock_s3_svc),
        ),
        patch("citadel.platform_service.doris.service.build_s3_client", return_value=MagicMock()),
        patch("citadel.platform_service.doris.service.get_s3_manifest", return_value=manifest),
        patch(
            "citadel.platform_service.doris.service.create_task_run",
            new=AsyncMock(return_value=SimpleNamespace(id=99)),
        ),
        patch("citadel.platform_service.doris.service.celery_app.send_task") as mock_send,
    ):
        # 1. same_cluster
        res_same = await svc.start_restore(source, target_mode="same_cluster", backup_id="bkp-1")
        assert res_same["restore_state"]["target_mode"] == "same_cluster"
        assert res_same["restore_state"]["context"]["cleanup_repo"] is False
        assert res_same["restore_state"]["context"]["replication_num"] == 2
        mock_send.assert_called_once()

        # 2. existing_cluster
        mock_send.reset_mock()
        res_exist = await svc.start_restore(
            source, target_mode="existing_cluster", backup_id="bkp-1", target_doris_id=2
        )
        assert res_exist["restore_state"]["context"]["cleanup_repo"] is True
        assert res_exist["restore_state"]["context"]["replication_num"] == 3
        mock_send.assert_called_once()

        # 3. new_cluster is rejected
        with pytest.raises(ValueError, match="same_cluster, existing_cluster"):
            await svc.start_restore(
                source,
                target_mode="new_cluster",
                backup_id="bkp-1",
            )

        # 4. RBAC denied for non-superadmin targeting another project
        with (
            patch.object(settings, "enable_auth", True),
            patch(
                "citadel.platform_service.doris.service.get_current_user",
                new=AsyncMock(return_value=SimpleNamespace(is_superadmin=False, email="u@x.com")),
            ),
            patch(
                "citadel.platform_service.doris.service.has_permission",
                new=AsyncMock(return_value=False),
            ),
        ):
            with pytest.raises(PermissionError):
                await svc.start_restore(
                    source, target_mode="existing_cluster", backup_id="bkp-1", target_doris_id=2
                )


def test_add_doris_native_backup_migration_roundtrip(tmp_path: Path):
    """Verify squashed release migration z9g5a6b7c8d9 adds and removes backup service tables and restored_from_id."""
    db_path = tmp_path / "doris_bkp_mig.db"
    db_url = f"sqlite:///{db_path}"
    repo_root = Path(__file__).resolve().parents[3]
    cfg = Config(str(repo_root / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "backend" / "migration"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    engine = sa.create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE dxc_project (id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, name TEXT UNIQUE, title TEXT)"))
        conn.execute(sa.text("CREATE TABLE dxc_s3_storage (id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, name TEXT UNIQUE, title TEXT)"))
        conn.execute(sa.text("CREATE TABLE dxc_k8s_cluster_status (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE dxc_foundationdb_platform (id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, name TEXT UNIQUE, title TEXT, project_id INTEGER REFERENCES dxc_project(id))"))
        conn.execute(
            sa.text(
                "CREATE TABLE dxc_pgsql_platform ("
                "id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, "
                "name TEXT UNIQUE, title TEXT, project_id INTEGER REFERENCES dxc_project(id), "
                "enable_backup BOOLEAN NOT NULL DEFAULT false, backup_schedule TEXT NOT NULL DEFAULT '0 0 * * *', "
                "backup_destination TEXT, backup_retention_policy TEXT NOT NULL DEFAULT '30d', "
                "backup_encryption TEXT NOT NULL DEFAULT '', s3_storage_id INTEGER)"
            )
        )
        conn.execute(
            sa.text(
                "CREATE TABLE dxc_superset_platform ("
                "id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, "
                "name TEXT UNIQUE, title TEXT, doris_ids TEXT)"
            )
        )
        conn.execute(
            sa.text(
                "CREATE TABLE dxc_doris_platform ("
                "id INTEGER PRIMARY KEY, uuid TEXT, created DATETIME, modified DATETIME, "
                "name TEXT UNIQUE, title TEXT, project_id INTEGER REFERENCES dxc_project(id), "
                "deployment_mode TEXT NOT NULL DEFAULT 'coupled', "
                "platform_fdb_id INTEGER, s3_storage_id INTEGER, s3_location TEXT, "
                "storage_vault_name TEXT NOT NULL DEFAULT 'default_s3_vault', "
                "compute_group_name TEXT NOT NULL DEFAULT 'cg1', "
                "ms_replicas INTEGER NOT NULL DEFAULT 1, "
                "ms_cpu_request FLOAT NOT NULL DEFAULT 0.5, ms_cpu_limit FLOAT NOT NULL DEFAULT 1.0, "
                "ms_mem_request FLOAT NOT NULL DEFAULT 1.0, ms_mem_limit FLOAT NOT NULL DEFAULT 2.0, "
                "ms_cluster_role TEXT, ms_deployment_method TEXT NOT NULL DEFAULT 'default')"
            )
        )
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            sa.text("INSERT INTO dxc_project (uuid, created, modified, name, title) VALUES (:u, :now, :now, 'p1', 'P1')"),
            {"u": uuid.uuid4().hex, "now": now},
        )
        conn.execute(
            sa.text("INSERT INTO dxc_doris_platform (uuid, created, modified, name, title, project_id) VALUES (:u, :now, :now, 'd1', 'D1', 1)"),
            {"u": uuid.uuid4().hex, "now": now},
        )
    command.stamp(cfg, "p8f2a3b4c5d6")
    command.upgrade(cfg, "z9g5a6b7c8d9")

    inspector = sa.inspect(engine)
    cols = {c["name"] for c in inspector.get_columns("dxc_doris_platform")}
    assert "restored_from_id" in cols
    assert "enable_backup" not in cols
    tables = set(inspector.get_table_names())
    for expected_table in (
        "dxc_doris_backup_repo",
        "dxc_doris_backup_schedule",
        "dxc_doris_backup_record",
        "dxc_doris_ddl_backup_schedule",
        "dxc_doris_ddl_backup_record",
        "dxc_doris_export_schedule",
        "dxc_doris_export_record",
    ):
        assert expected_table in tables

    command.downgrade(cfg, "p8f2a3b4c5d6")
    inspector_after = sa.inspect(engine)
    cols_after = {c["name"] for c in inspector_after.get_columns("dxc_doris_platform")}
    assert "restored_from_id" not in cols_after
    assert "dxc_doris_backup_repo" not in set(inspector_after.get_table_names())
    engine.dispose()


def test_backup_script_captures_and_sanitizes_full_logs_on_early_failure():
    """Verify doris_backup.py records sanitized logs and uploads failed manifest on early error."""
    script = build_doris_backup_script()
    ns: dict = {"__name__": "doris_backup_test"}
    exec(compile(script, "doris_backup.py", "exec"), ns)

    uploaded: list[tuple[str, dict]] = []

    class FakeS3:
        def __init__(self, **kwargs):
            pass

        def put_json(self, key: str, data: dict) -> None:
            uploaded.append((key, data))

    ns["SigV4S3Client"] = FakeS3

    def failing_run_sql(fe_host, fe_port, password, sql, timeout=120):
        if "CREATE REPOSITORY" in sql:
            raise RuntimeError(
                'mysql failed (rc=1): ERROR 1105 (HY000) at line 1: '
                'errCode = 2, detailMessage = java.lang.UnsupportedOperationException '
                '"s3.secret_key" = "MY_REAL_SECRET" "s3.access_key" = "MY_REAL_AK"'
            )
        return "RepoName\tLocation\n"

    ns["_run_sql"] = failing_run_sql
    env = {
        "CLUSTER_NAME": "doris-test",
        "FE_HOST": "doris-test-fe.ns.svc.cluster.local",
        "FE_PORT": "9030",
        "ADMIN_PASSWORD": "SUPER_ADMIN_PASSWORD",
        "REPO_NAME": "citadel_bkp_doris_test",
        "S3_BUCKET": "bkt",
        "S3_PREFIX": "doris",
        "S3_ENDPOINT": "https://minio.local:9000",
        "S3_REGION": "us-east-1",
        "S3_ACCESS_KEY": "MY_REAL_AK",
        "S3_SECRET_KEY": "MY_REAL_SECRET",
        "BACKUP_ID": "manual-fail-test",
    }
    with patch.dict("os.environ", env, clear=True):
        rc = ns["main"]()

    assert rc == 1
    assert len(uploaded) == 1
    m_key, manifest = uploaded[0]
    assert m_key == "doris/_citadel_doris_backups/doris-test/manual-fail-test.json"
    assert manifest["status"] == "failed"
    assert "UnsupportedOperationException" in (manifest.get("error") or "")
    logs = manifest.get("logs") or ""
    assert "UnsupportedOperationException" in logs
    assert "Traceback" in logs
    assert "MY_REAL_SECRET" not in logs
    assert "MY_REAL_AK" not in logs
    assert "SUPER_ADMIN_PASSWORD" not in logs


@pytest.mark.asyncio
async def test_doris_trigger_backup_retains_failed_pod(mock_service_deps):
    """Verify manual backup Job uses restartPolicy=Never and retains finished/failed pods >= 60m."""
    request, session = mock_service_deps
    svc = DorisPlatformService(request, session)
    model = DorisPlatform(
        id=1,
        name="doris-prod",
        title="Doris Prod",
        project_id=1,
        enable_backup=False,
        s3_storage_id=10,
        backup_destination="s3://bkt/doris",
        admin_password=encrypt_password("pw"),
    )
    svc.kubeconfig = AsyncMock(return_value="fake-kc")
    svc._resolve_namespace = AsyncMock(return_value="proj1")
    svc.resolve_image = AsyncMock(return_value=("apache/doris", "fe-4.1.5"))
    mock_s3_svc = MagicMock(get=AsyncMock(return_value=_make_s3_storage()))

    captured_job_body = {}
    mock_batch = MagicMock()

    def fake_create_job(namespace, body):
        captured_job_body.update(body)
        return SimpleNamespace(
            metadata=SimpleNamespace(
                name=body["metadata"]["name"],
                labels=body["metadata"]["labels"],
                annotations=body["metadata"]["annotations"],
            ),
            status=SimpleNamespace(
                succeeded=0,
                failed=0,
                active=1,
                start_time=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
                completion_time=None,
            ),
        )

    mock_batch.create_namespaced_job.side_effect = fake_create_job
    mock_core = MagicMock()

    with (
        patch(
            "citadel.platform_service.doris.service.S3StorageService.get_service",
            new=AsyncMock(return_value=mock_s3_svc),
        ),
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("citadel.platform_service.doris.service.client.CoreV1Api", return_value=mock_core),
        patch("citadel.platform_service.doris.service.client.BatchV1Api", return_value=mock_batch),
    ):
        await svc.trigger_backup(model, backup_id="manual-test-1")

    assert captured_job_body["spec"]["ttlSecondsAfterFinished"] >= 3600
    assert captured_job_body["spec"]["template"]["spec"]["restartPolicy"] == "Never"


@pytest.mark.asyncio
async def test_doris_get_backup_job_logs_k8s_fallback_and_validation(mock_service_deps):
    """Verify get_backup_job_logs reads K8s pods, sanitizes secrets, validates job_name, and falls back to S3."""
    request, session = mock_service_deps
    svc = DorisPlatformService(request, session)
    model = DorisPlatform(
        id=1,
        name="doris-prod",
        title="Doris Prod",
        project_id=1,
        s3_storage_id=10,
        backup_destination="s3://bkt/doris",
        admin_password=encrypt_password("TOPSECRET_ADMIN_PW"),
    )
    svc.kubeconfig = AsyncMock(return_value="fake-kc")
    svc._resolve_namespace = AsyncMock(return_value="proj1")
    mock_s3_svc = MagicMock(get=AsyncMock(return_value=_make_s3_storage()))

    # Invalid job_name rejected
    with pytest.raises(ValueError, match="Invalid"):
        await svc.get_backup_job_logs(model, "../bad-job")

    # Happy path: read pod log from K8s and sanitize secrets
    fake_job = SimpleNamespace(
        metadata=SimpleNamespace(
            name="doris-prod-bkp-1",
            labels={"citadel.dataxera.com/doris-backup-cluster": "doris-prod"},
            annotations={"citadel.dataxera.com/doris-backup-id": "manual-1"},
        )
    )
    fake_pod = SimpleNamespace(
        metadata=SimpleNamespace(
            name="doris-prod-bkp-1-abcde",
            creation_timestamp=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
        ),
        status=SimpleNamespace(
            phase="Failed",
            container_statuses=[SimpleNamespace(name="doris-backup", restart_count=0)],
        ),
    )
    mock_batch = MagicMock()
    mock_batch.read_namespaced_job.return_value = fake_job
    mock_core = MagicMock()
    mock_core.list_namespaced_pod.return_value = SimpleNamespace(items=[fake_pod])
    mock_core.read_namespaced_pod_log.return_value = (
        "line 1\nERROR UnsupportedOperationException\n"
        'pw=TOPSECRET_ADMIN_PW "s3.secret_key" = "RAW_SECRET"\n'
    )

    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("citadel.platform_service.doris.service.client.CoreV1Api", return_value=mock_core),
        patch("citadel.platform_service.doris.service.client.BatchV1Api", return_value=mock_batch),
    ):
        res = await svc.get_backup_job_logs(model, "doris-prod-bkp-1")

    assert res["source"] == "kubernetes"
    assert res["pod_name"] == "doris-prod-bkp-1-abcde"
    assert res["backup_id"] == "manual-1"
    assert "UnsupportedOperationException" in res["logs"]
    assert "TOPSECRET_ADMIN_PW" not in res["logs"]
    assert "RAW_SECRET" not in res["logs"]

    # Cross-cluster job label mismatch rejected
    other_job = SimpleNamespace(
        metadata=SimpleNamespace(
            name="other-bkp-1",
            labels={"citadel.dataxera.com/doris-backup-cluster": "other-cluster"},
            annotations={},
        )
    )
    mock_batch.read_namespaced_job.return_value = other_job
    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("citadel.platform_service.doris.service.client.CoreV1Api", return_value=mock_core),
        patch("citadel.platform_service.doris.service.client.BatchV1Api", return_value=mock_batch),
    ):
        with pytest.raises(FileNotFoundError):
            await svc.get_backup_job_logs(model, "other-bkp-1")

    # Fallback to S3 manifest when K8s pod is gone
    mock_batch.read_namespaced_job.return_value = fake_job
    mock_core.list_namespaced_pod.return_value = SimpleNamespace(items=[])
    with (
        patch.object(svc, "_build_k8s_client", return_value=MagicMock()),
        patch("citadel.platform_service.doris.service.client.CoreV1Api", return_value=mock_core),
        patch("citadel.platform_service.doris.service.client.BatchV1Api", return_value=mock_batch),
        patch(
            "citadel.platform_service.doris.service.S3StorageService.get_service",
            new=AsyncMock(return_value=mock_s3_svc),
        ),
        patch("citadel.platform_service.doris.service.build_s3_client", return_value=MagicMock()),
        patch(
            "citadel.platform_service.doris.service.get_s3_manifest",
            return_value={
                "backup_id": "manual-1",
                "status": "failed",
                "logs": "S3 saved full log with UnsupportedOperationException",
            },
        ),
    ):
        fallback_res = await svc.get_backup_job_logs(model, "doris-prod-bkp-1")

    assert fallback_res["source"] == "s3_manifest"
    assert "S3 saved full log" in fallback_res["logs"]
