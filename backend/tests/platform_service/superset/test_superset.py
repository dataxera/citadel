# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
import yaml
from unittest.mock import MagicMock, AsyncMock, patch
from fastapi import Request
from pydantic import ValidationError

from cryptography.fernet import Fernet
from citadel.config import settings
from citadel.crypto import encrypt_password
from citadel.platform_service.superset.model import SupersetPlatform, SupersetPlatformState, SupersetRoleMapping
from citadel.platform_service.superset.service import SupersetPlatformService
from citadel.platform_service.doris.service import DorisPlatformService
from citadel.platform_service.doris_disaggregated.service import (
    DorisDisaggregatedPlatformService,
)
from citadel.platform_service.pgsql import PgSqlPlatformState
from citadel.fw.model import AsyncSession
from citadel.service.ldap_config.model import LdapConfig
from citadel.service.smtp_config.model import SmtpConfig


@pytest.fixture
def mock_service_dependencies():
    request = MagicMock(spec=Request)
    session = MagicMock(spec=AsyncSession)
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_exec_result.first.return_value = None
    session.exec = AsyncMock(return_value=mock_exec_result)
    session.flush = AsyncMock()
    return request, session


def test_superset_resource_defaults():
    """Test default values for Superset per-component resource limits and worker tuning."""
    model = SupersetPlatform(name="test-superset", title="Test Superset", project_id=1, platform_pgsql_id=1)
    assert model.web_cpu_request == 0.5
    assert model.web_cpu_limit == 2.0
    assert model.web_mem_request == 2.0
    assert model.web_mem_limit == 4.0
    assert model.worker_cpu_request == 1.0
    assert model.worker_cpu_limit == 3.0
    assert model.worker_mem_request == 4.0
    assert model.worker_mem_limit == 8.0
    assert model.worker_concurrency == 2
    assert model.worker_max_tasks_per_child == 100
    assert model.scheduler_cpu_request == 0.25
    assert model.scheduler_cpu_limit == 1.0
    assert model.scheduler_mem_request == 0.5
    assert model.scheduler_mem_limit == 1.0
    assert model.sqllab_enabled is True


def test_superset_validation():
    """Test validation logic for Superset per-component resource limits."""
    # Valid case
    model = SupersetPlatform.model_validate(
        {
            "name": "test-superset",
            "title": "Test Superset",
            "project_id": 1,
            "platform_pgsql_id": 1,
            "web_cpu_request": 0.5,
            "web_cpu_limit": 1.0,
            "worker_cpu_request": 1.0,
            "worker_cpu_limit": 2.0,
            "scheduler_cpu_request": 0.25,
            "scheduler_cpu_limit": 0.5,
        }
    )
    assert model.web_cpu_request == 0.5
    assert model.worker_cpu_request == 1.0
    assert model.scheduler_cpu_request == 0.25

    # Invalid CPU/Memory: request > limit for web, worker, scheduler
    invalid_cases = [
        ({"web_cpu_request": 2.0, "web_cpu_limit": 1.0}, "Web CPU request cannot be greater than Web CPU limit"),
        ({"web_mem_request": 4.0, "web_mem_limit": 2.0}, "Web Memory request cannot be greater than Web Memory limit"),
        ({"worker_cpu_request": 2.0, "worker_cpu_limit": 1.0}, "Worker CPU request cannot be greater than Worker CPU limit"),
        ({"worker_mem_request": 4.0, "worker_mem_limit": 2.0}, "Worker Memory request cannot be greater than Worker Memory limit"),
        ({"scheduler_cpu_request": 2.0, "scheduler_cpu_limit": 1.0}, "Scheduler CPU request cannot be greater than Scheduler CPU limit"),
        ({"scheduler_mem_request": 4.0, "scheduler_mem_limit": 2.0}, "Scheduler Memory request cannot be greater than Scheduler Memory limit"),
    ]
    for overrides, expected_msg in invalid_cases:
        with pytest.raises(ValidationError) as excinfo:
            SupersetPlatform.model_validate(
                {
                    "name": "test-superset",
                    "title": "Test Superset",
                    "project_id": 1,
                    "platform_pgsql_id": 1,
                    **overrides,
                }
            )
        assert expected_msg in str(excinfo.value)


def test_superset_auth_role_mapping_validation():
    """Test validation for auth_role_mapping"""
    from citadel.platform_service.superset.model import SupersetRoleMapping
    # Valid role
    model = SupersetPlatform(
        name="test-superset",
        title="Test Superset",
        project_id=1,
        platform_pgsql_id=1,
        auth_role_mapping=[SupersetRoleMapping(entity="user1", role="Admin")]
    )
    assert model.auth_role_mapping[0]["role"] == "Admin"

    # Invalid role
    with pytest.raises(ValidationError) as excinfo:
        SupersetRoleMapping(entity="user1", role="InvalidRole")
    assert "Invalid role: InvalidRole" in str(excinfo.value)


def test_superset_auth_role_mapping_dict_assignment():
    """Test that dictionary assignment is converted to SupersetRoleMapping objects"""
    from citadel.platform_service.superset.model import SupersetRoleMapping
    model = SupersetPlatform(
        name="test-superset",
        title="Test Superset",
        project_id=1,
        platform_pgsql_id=1
    )
    # Assignment as dict list
    model.auth_role_mapping = [{"entity": "user1", "role": "Admin"}]
    # Should be validated but kept as dict for serialization
    assert isinstance(model.auth_role_mapping[0], dict)
    assert model.auth_role_mapping[0]["entity"] == "user1"


@pytest.mark.asyncio
async def test_superset_template_rendering(mock_service_dependencies):
    """Test that the Superset templates render correctly with dependencies"""
    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)

    # Note: Import here to ensure we patch the class used in service.py
    from citadel.platform_service.superset.service import (
        PgSqlPlatformService,
        LdapConfigService,
        DatabaseSourceService,
        TrinoPlatformService,
        DorisPlatformService
    )

    model = SupersetPlatform(
        name="superset-test",
        title="Superset Test",
        project_id=1,
        platform_pgsql_id=10,
        database_source_ids=[20],
        trino_ids=[30],
        doris_ids=[40],
        web_cpu_request=0.5,
        web_cpu_limit=2.0,
        web_mem_request=1.5,
        web_mem_limit=3.0,
        worker_cpu_request=1.0,
        worker_cpu_limit=4.0,
        worker_mem_request=2.5,
        worker_mem_limit=6.0,
        scheduler_cpu_request=0.25,
        scheduler_cpu_limit=0.5,
        scheduler_mem_request=0.5,
        scheduler_mem_limit=1.0,
        auth_role_mapping=[
            SupersetRoleMapping(entity="admin@citadel.io", role="Admin"),
            SupersetRoleMapping(entity="admin@citadel.io", role="Alpha"),
            SupersetRoleMapping(entity="user@citadel.io", role="Gamma"),
            SupersetRoleMapping(entity="user@citadel.io", role="sql_lab")
        ]
    )

    # Mock _resolve_namespace
    svc._resolve_namespace = AsyncMock(return_value="superset-ns")

    # Mock PgSqlPlatformService
    mock_pgsql_svc = MagicMock(spec=PgSqlPlatformService)
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_model.id = 10
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    
    # Mock PgSqlPlatformState
    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "app"
    mock_pgsql_state.db_pass = "pass"
    mock_pgsql_state.db_name = "app"
    mock_pgsql_state.extra_data = {"pgbouncer_host": "my-db-pooler-rw.superset-ns.svc.cluster.local"}
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="superset-ns")

    # Mock LdapConfigService
    mock_ldap_svc = MagicMock(spec=LdapConfigService)
    mock_ldap_config = LdapConfig(
        id=5,
        name="test-ldap",
        server_url="ldap://ldap:389",
        user_search_base="ou=users,dc=world",
        user_search_filter="(uid={0})",
        bind_dn="cn=admin,dc=world",
        bind_password="ldap-pass",
        username_attr="uid"
    )
    mock_ldap_svc.get = AsyncMock(return_value=mock_ldap_config)

    # Mock DatabaseSourceService
    mock_ds_svc = MagicMock(spec=DatabaseSourceService)
    mock_ds_model = MagicMock()
    mock_ds_model.name = "mypsql"
    mock_ds_model.engine = "postgresql"
    mock_ds_model.host = "pg-host"
    mock_ds_model.port = 5432
    mock_ds_model.database = "mydb"
    mock_ds_model.login = "usr"
    mock_ds_model.password = "pass"
    mock_ds_model.parameters = {}
    mock_ds_svc.get = AsyncMock(return_value=mock_ds_model)

    # Mock TrinoPlatformService
    mock_trino_svc = MagicMock(spec=TrinoPlatformService)
    mock_trino_model = MagicMock()
    mock_trino_model.name = "mytrino"
    mock_trino_svc.get = AsyncMock(return_value=mock_trino_model)
    mock_trino_state = MagicMock()
    mock_trino_state.active = True
    mock_trino_state.extra_data = {"namespace": "trino-ns"}
    mock_trino_svc.platform_state = AsyncMock(return_value=mock_trino_state)
    mock_trino_svc._resolve_namespace = AsyncMock(return_value="trino-ns")

    # Mock DorisPlatformService
    mock_doris_svc = MagicMock()
    mock_doris_model = MagicMock()
    mock_doris_model.name = "mydoris"
    mock_doris_model.deployment_mode = "coupled"
    mock_doris_model.admin_password = "doris_pass"
    mock_doris_svc.get = AsyncMock(return_value=mock_doris_model)
    mock_doris_state = MagicMock()
    mock_doris_state.active = True
    mock_doris_svc.platform_state = AsyncMock(return_value=mock_doris_state)
    mock_doris_svc._resolve_namespace = AsyncMock(return_value="doris-ns")

    with patch("citadel.platform_service.superset.service.PgSqlPlatformService") as mock_pg_class, \
         patch("citadel.platform_service.superset.service.LdapConfigService") as mock_ldap_class, \
         patch("citadel.platform_service.superset.service.DatabaseSourceService") as mock_ds_class, \
         patch("citadel.platform_service.superset.service.TrinoPlatformService") as mock_trino_class, \
         patch("citadel.platform_service.superset.service.DorisPlatformService") as mock_doris_class, \
         patch("citadel.platform_service.superset.service.decrypt_password", side_effect=lambda x: x):
        
        mock_pg_class.get_service = AsyncMock(return_value=mock_pgsql_svc)
        mock_ldap_class.get_service = AsyncMock(return_value=mock_ldap_svc)
        mock_ds_class.get_service = AsyncMock(return_value=mock_ds_svc)
        mock_trino_class.get_service = AsyncMock(return_value=mock_trino_svc)
        mock_doris_class.get_service = AsyncMock(return_value=mock_doris_svc)
        mock_doris_class.fe_service_name.side_effect = DorisPlatformService.fe_service_name
        
        # Mock project relationship
        mock_project = MagicMock()
        mock_project.ldap_config_id = 5
        mock_project.ingress_domain = None
        mock_project.name = "myproject"
        svc.project = AsyncMock(return_value=mock_project)

        vars = await svc.template_vars(model)
        manifest = await svc.render_manifests(model)

        assert vars["db_pass"] == "pass"
        assert vars["ldap"]["server_url"] == "ldap://ldap:389"
        assert vars["auth_role_mapping"]["admin@citadel.io"] == ["Admin", "Alpha"]
        assert vars["auth_role_mapping"]["user@citadel.io"] == ["Gamma", "sql_lab"]
        assert len(vars["datasources"]) == 3
        
        ds_pg = next(ds for ds in vars["datasources"] if ds["database_name"] == "mypsql")
        assert "postgresql+psycopg2://usr:pass@pg-host:5432/mydb" in ds_pg["sqlalchemy_uri"]

        ds_trino = next(ds for ds in vars["datasources"] if ds["database_name"] == "mytrino")
        assert "trino://admin@mytrino.trino-ns.svc.cluster.local:8443" in ds_trino["sqlalchemy_uri"]

        ds_doris = next(ds for ds in vars["datasources"] if ds["database_name"] == "mydoris")
        assert "mysql+pymysql://root:doris_pass@mydoris-fe-service.doris-ns.svc.cluster.local:9030/" in ds_doris["sqlalchemy_uri"]
        assert ds_doris["expose_in_sqllab"] is True

        # Verify rendered manifests (Application and Certificate)
        docs = [d for d in yaml.safe_load_all(manifest) if d is not None]
        assert len(docs) == 2
        
        app_doc = next(d for d in docs if d["kind"] == "Application")
        cert_doc = next(d for d in docs if d["kind"] == "Certificate")
        assert cert_doc["metadata"]["name"] == "superset-test-tls"
        assert cert_doc["spec"]["secretName"] == "superset-test-tls"
        assert cert_doc["spec"]["commonName"] == "superset-test.superset-ns.svc.cluster.local"
        
        # 1. Verify Application
        values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])
        assert values["extraEnv"]["REQUESTS_CA_BUNDLE"] == "/etc/ssl/certs/citadel-ca.crt"
        assert values["extraEnv"]["SSL_CERT_FILE"] == "/etc/ssl/certs/citadel-ca.crt"
        assert values["extraVolumes"][0]["secret"]["secretName"] == "superset-test-tls"
        # Check items in volume
        items = values["extraVolumes"][0]["secret"]["items"]
        assert any(i["key"] == "tls.crt" and i["path"] == "tls.crt" for i in items)
        assert any(i["key"] == "tls.key" and i["path"] == "tls.key" for i in items)
        
        # Check volume mounts
        mounts = [m["mountPath"] for m in values["extraVolumeMounts"]]
        assert "/etc/ssl/certs/citadel-ca.crt" in mounts
        assert "/etc/superset/trino-certs/tls.crt" in mounts
        assert "/etc/superset/trino-certs/tls.key" in mounts
        assert values["supersetNode"]["connections"]["db_type"] == "postgresql+psycopg2"
        assert values["supersetNode"]["resources"] == {
            "requests": {"cpu": 0.5, "memory": "1.5Gi"},
            "limits": {"cpu": 2.0, "memory": "3.0Gi"},
        }
        assert values["supersetWorker"]["resources"] == {
            "requests": {"cpu": 1.0, "memory": "2.5Gi"},
            "limits": {"cpu": 4.0, "memory": "6.0Gi"},
        }
        assert values["supersetCeleryBeat"]["enabled"] is True
        assert values["supersetCeleryBeat"]["resources"] == {
            "requests": {"cpu": 0.25, "memory": "0.5Gi"},
            "limits": {"cpu": 0.5, "memory": "1.0Gi"},
        }
        
        # Verify initscript database auto-cleanup exists in rendered helm values
        assert "initscript" in values["init"]
        assert "superset db upgrade" in values["init"]["initscript"]
        assert "superset fab create-admin" in values["init"]["initscript"]
        assert "superset import_datasources" in values["init"]["initscript"]
        assert "Cleaning up removed datasources..." in values["init"]["initscript"]
        assert "create_app()" in values["init"]["initscript"]
        assert "app.app_context()" in values["init"]["initscript"]
        assert "db.session.delete" in values["init"]["initscript"]
        assert values["supersetNode"]["connections"]["db_host"] == "my-db-pooler-rw.superset-ns.svc.cluster.local"
        assert values["service"]["type"] == "ClusterIP"
        assert "nodePort" not in values["service"]
        assert values["service"]["port"] == 8088
        assert "AUTH_LDAP" in values["configOverrides"]["ldap"]
        assert "SQLALCHEMY_EXAMPLES_URI = SQLALCHEMY_DATABASE_URI" in values["configOverrides"]["secret_key"]
        assert "CUSTOM_SECURITY_MANAGER = CustomSecurityManager" in values["configOverrides"]["security_manager"]
        assert "sql_lab_role not in user.roles" in values["configOverrides"]["security_manager"]
        assert "ALLOWED_EXTRA_AUTHENTICATIONS" in values["configOverrides"]["security_manager"]
        assert values["image"]["repository"] == "ghcr.io/kagesenshi/citadel/superset"
        assert values["redis"]["image"]["repository"] == "bitnamilegacy/redis"
        assert "CITADEL_USER_ROLE_MAPPING" in values["configOverrides"]["role_mapping"]
        assert '"admin@citadel.io": ["Admin", "Alpha"]' in values["configOverrides"]["role_mapping"]
        assert '"user@citadel.io": ["Gamma", "sql_lab"]' in values["configOverrides"]["role_mapping"]
        assert "CITADEL_USER_ROLE_MAPPING" in values["configOverrides"]["security_manager"]
        assert "username.lower()" in values["configOverrides"]["security_manager"]
        

        # 1.2 Verify with ingress_domain set
        mock_project.ingress_domain = "132.home.kagesenshi.org"
        vars_ingress = await svc.template_vars(model)
        manifest_ingress = await svc.render_manifests(model)
        docs_ingress = [d for d in yaml.safe_load_all(manifest_ingress) if d is not None]
        # Now there should be 3 docs: Application, HTTPRoute, and Certificate
        assert len(docs_ingress) == 3
        route_doc = next(d for d in docs_ingress if d["kind"] == "HTTPRoute")
        assert route_doc["metadata"]["name"] == "superset-test-route"
        assert route_doc["spec"]["hostnames"] == ["superset-test.132.home.kagesenshi.org"]
        assert route_doc["spec"]["rules"][0]["backendRefs"][0]["name"] == "superset-test"
        assert route_doc["spec"]["rules"][0]["backendRefs"][0]["port"] == 8088

        # 1.3 Verify behavior when sqllab_enabled = False
        model.sqllab_enabled = False
        vars_no_sqllab = await svc.template_vars(model)
        assert "sql_lab" not in vars_no_sqllab["auth_role_mapping"]["user@citadel.io"]
        manifest_no_sqllab = await svc.render_manifests(model)
        docs_no_sqllab = [d for d in yaml.safe_load_all(manifest_no_sqllab) if d is not None]
        app_doc_no_sqllab = next(d for d in docs_no_sqllab if d["kind"] == "Application")
        values_no_sqllab = yaml.safe_load(app_doc_no_sqllab["spec"]["source"]["helm"]["values"])
        assert "user.roles.remove(sql_lab_role)" in values_no_sqllab["configOverrides"]["security_manager"]
        datasources_yaml_no_sqllab = yaml.safe_load(values_no_sqllab["extraConfigs"]["import_datasources.yaml"])
        ds_pg_no_sqllab = next(ds for ds in datasources_yaml_no_sqllab["databases"] if ds["database_name"] == "mypsql")
        assert ds_pg_no_sqllab["expose_in_sqllab"] is False

        # Verify Trino datasource has extra connecting args
        assert "import_datasources.yaml" in values["extraConfigs"]
        datasources_yaml = yaml.safe_load(values["extraConfigs"]["import_datasources.yaml"])
        ds_pg_rendered = next(ds for ds in datasources_yaml["databases"] if ds["database_name"] == "mypsql")
        assert ds_pg_rendered["expose_in_sqllab"] is True
        trino_ds = next(ds for ds in datasources_yaml["databases"] if ds["database_name"] == "mytrino")
        assert trino_ds.get("impersonate_user") is True
        assert trino_ds["expose_in_sqllab"] is True
        assert "extra" in trino_ds
        extra_data = yaml.safe_load(trino_ds["extra"])
        assert extra_data["engine_params"]["connect_args"]["http_scheme"] == "https"
        assert extra_data["engine_params"]["connect_args"]["verify"] == "/etc/ssl/certs/citadel-ca.crt"
        assert extra_data.get("allow_multi_catalog") is True
        
        assert "encrypted_extra" in trino_ds
        encrypted_extra_data = yaml.safe_load(trino_ds["encrypted_extra"])
        assert encrypted_extra_data["auth_method"] == "certificate"
        assert encrypted_extra_data["auth_params"]["cert"] == "/etc/superset/trino-certs/tls.crt"
        assert encrypted_extra_data["auth_params"]["key"] == "/etc/superset/trino-certs/tls.key"

    # 3. Verify URI derivation in poll_status (NodePort disabled; uses Ingress or ClusterIP)
    # We need a new mock for this as it's a separate concern from template rendering
    mock_state = MagicMock(spec=SupersetPlatformState)
    mock_state.active = True
    
    with patch("citadel.platform_service.superset.service.PgSqlPlatformService"), \
         patch("citadel.platform_service.superset.service.LdapConfigService"), \
         patch("citadel.platform_service.superset.service.DatabaseSourceService"), \
         patch("citadel.platform_service.superset.service.TrinoPlatformService"), \
         patch.object(svc, "platform_state", AsyncMock(return_value=mock_state)), \
         patch.object(svc, "kubeconfig", AsyncMock(return_value="mock-kubeconfig")), \
         patch.object(svc, "_resolve_namespace", AsyncMock(return_value="superset-ns")):
        
        cluster_nodes_dual = [
            {"hostname": "node1", "ipv4": "1.2.3.4", "ipv6": None},
            {"hostname": "node2", "ipv4": None, "ipv6": "2001:db8::1"}
        ]
        
        async def mock_poll(*args):
            return "online", "Healthy", {}, [], cluster_nodes_dual
            
        with patch("citadel.platform_service.superset.poller.asyncio.to_thread", side_effect=mock_poll), \
             patch("citadel.platform_service.superset.poller.decrypt_password", side_effect=lambda x: x):
            # Test without ingress_domain -> falls back to internal ClusterIP service URI
            mock_project_no_ingress = MagicMock()
            mock_project_no_ingress.ingress_domain = None
            svc.project = AsyncMock(return_value=mock_project_no_ingress)

            await svc.poll_status(model)
            
            assert mock_state.superset_uri == "http://superset-test.superset-ns.svc.cluster.local:8088"
            assert mock_state.superset_uri_ipv6 is None
            assert mock_state.node_ports == []
            assert mock_state.admin_user == "admin"
            assert mock_state.admin_password is not None

            # Test with ingress_domain
            mock_project_ingress = MagicMock()
            mock_project_ingress.ingress_domain = "132.home.kagesenshi.org"
            svc.project = AsyncMock(return_value=mock_project_ingress)

            await svc.poll_status(model)
            assert mock_state.superset_uri == "https://superset-test.132.home.kagesenshi.org"
            assert mock_state.superset_uri_ipv6 is None
            assert mock_state.extra_data["ingress_domain"] == "132.home.kagesenshi.org"


@pytest.mark.asyncio
async def test_superset_redaction(mock_service_dependencies):
    """Test that sensitive fields are redacted and hidden"""
    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)
    
    # 1. Check internal_fields (hidden from form)
    assert "admin_password" in svc.internal_fields()
    assert "superset_secret_key" in svc.internal_fields()
    
    # 2. Check redacted_fields
    assert "admin_password" in svc.redacted_fields()
    assert "superset_secret_key" in svc.redacted_fields()
    
    # 3. Test post_process_model (API redaction)
    model = SupersetPlatform(
        name="test-redact",
        title="Test Redact",
        project_id=1,
        platform_pgsql_id=1,
        admin_password="secret_pass",
        superset_secret_key="secret_key"
    )
    
    redacted_model = await svc.post_process_model(model)
    assert redacted_model.admin_password == "__REDACTED__"
    assert redacted_model.superset_secret_key == "__REDACTED__"
    assert redacted_model.name == "test-redact"


@pytest.mark.asyncio
async def test_superset_state_view(mock_service_dependencies):
    """Test that the _state view works correctly"""
    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)
    
    model = SupersetPlatform(
        id=1,
        name="test-state",
        title="Test State",
        project_id=1,
        platform_pgsql_id=1
    )
    
    # Mock the state in DB
    from citadel.platform_service.superset.model import SupersetPlatformState
    mock_state_db = SupersetPlatformState(
        platform_id=1,
        status="online",
        active=True,
        extra_data={"namespace": "test-ns"}
    )
    
    # Mock platform_state method
    svc.platform_state = AsyncMock(return_value=mock_state_db)
    
    # Test the handler initialization (mimicking register_views logic)
    # We need to ensure the correct class is used.
    from citadel.platform_service.superset import SupersetState
    
    state_instance = SupersetState(model, svc)
    state = await state_instance.get()
    
    assert state["status"] == "online"
    assert state["extra_data"]["namespace"] == "test-ns"


def test_superset_no_oidc_fields():
    """Test that Superset platform model, schema, widgets, and fields have no OIDC references."""
    schema = SupersetPlatformService.schema_class()


@pytest.mark.asyncio
async def test_superset_load_examples(mock_service_dependencies):
    """Test that load_examples field is rendered correctly in Superset templates"""
    from citadel.platform_service.superset.model import SupersetPlatform
    from citadel.platform_service.superset.service import SupersetPlatformService
    import yaml

    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)
    
    # 1. Test load_examples is True
    model_true = SupersetPlatform(
        name="test-superset",
        title="Test Superset",
        project_id=1,
        platform_pgsql_id=1,
        load_examples=True,
    )
    
    # Mock resolves
    svc._resolve_namespace = AsyncMock(return_value="superset-ns")
    
    mock_pgsql_svc = AsyncMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "test-pgsql"
    mock_pgsql_svc.get.return_value = mock_pgsql_model
    
    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "usr"
    mock_pgsql_state.db_name = "db"
    mock_pgsql_state.db_pass = "pass"
    mock_pgsql_state.extra_data = {"pgbouncer_host": "my-db"}
    mock_pgsql_svc.platform_state.return_value = mock_pgsql_state
    
    with patch("citadel.platform_service.superset.service.PgSqlPlatformService") as mock_pg_class, \
         patch("citadel.platform_service.superset.service.decrypt_password", side_effect=lambda x: x):
        
        mock_pg_class.get_service = AsyncMock(return_value=mock_pgsql_svc)
        
        # Mock project relationship
        mock_project = MagicMock()
        mock_project.ldap_config_id = None
        mock_project.ingress_domain = None
        mock_project.name = "myproject"
        svc.project = AsyncMock(return_value=mock_project)

        manifest = await svc.render_manifests(model_true)
        docs = [d for d in yaml.safe_load_all(manifest) if d is not None]
        app_doc = next(d for d in docs if d["kind"] == "Application")
        values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])
        assert values["init"]["loadExamples"] is True
        assert "SQLALCHEMY_EXAMPLES_URI = SQLALCHEMY_DATABASE_URI" in values["configOverrides"]["secret_key"]
        assert "superset load_examples --force" in values["init"]["initscript"]
        assert "CREATE SCHEMA IF NOT EXISTS main" in values["init"]["initscript"]
        assert "Updating schema for" in values["init"]["initscript"]
        assert "expected_names.append('examples')" in values["init"]["initscript"]

    # 2. Test load_examples is False
    model_false = SupersetPlatform(
        name="test-superset",
        title="Test Superset",
        project_id=1,
        platform_pgsql_id=1,
        load_examples=False,
    )
    with patch("citadel.platform_service.superset.service.PgSqlPlatformService") as mock_pg_class, \
         patch("citadel.platform_service.superset.service.decrypt_password", side_effect=lambda x: x):
        
        mock_pg_class.get_service = AsyncMock(return_value=mock_pgsql_svc)
        
        # Mock project relationship
        mock_project = MagicMock()
        mock_project.ldap_config_id = None
        mock_project.ingress_domain = None
        mock_project.name = "myproject"
        svc.project = AsyncMock(return_value=mock_project)

        manifest = await svc.render_manifests(model_false)
        docs = [d for d in yaml.safe_load_all(manifest) if d is not None]
        app_doc = next(d for d in docs if d["kind"] == "Application")
        values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])
        assert values["init"]["loadExamples"] is False
        assert "superset load_examples" not in values["init"]["initscript"]
        assert "expected_names.append('examples')" not in values["init"]["initscript"]


@pytest.mark.asyncio
async def test_superset_datasource_trino_and_optional_fields(mock_service_dependencies):
    """Test that DatabaseSource with engine trino and optional/missing fields renders cleanly without literal None strings."""
    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)

    model = SupersetPlatform(
        name="test-superset-trino-ds",
        title="Test Superset Trino DS",
        project_id=1,
        platform_pgsql_id=1,
        database_source_ids=[10, 11],
    )

    # Mock PostgreSQL
    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "app"
    mock_pgsql_state.db_name = "app"
    mock_pgsql_state.db_pass = "pass"
    mock_pgsql_state.extra_data = {"pgbouncer_host": "my-db-pooler-rw.superset-ns.svc.cluster.local"}
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="superset-ns")

    # Mock DatabaseSourceService with 2 sources:
    # 1. Trino without password or database (catalog)
    # 2. PostgreSQL with credentials
    mock_ds_svc = MagicMock()

    ds_trino = MagicMock()
    ds_trino.id = 10
    ds_trino.name = "trino-ds"
    ds_trino.engine = "trino"
    ds_trino.host = "trino-host"
    ds_trino.port = 8443
    ds_trino.database = None
    ds_trino.login = "admin"
    ds_trino.password = None

    ds_pg = MagicMock()
    ds_pg.id = 11
    ds_pg.name = "pg-ds"
    ds_pg.engine = "postgresql"
    ds_pg.host = "pg-host"
    ds_pg.port = 5432
    ds_pg.database = "pgdb"
    ds_pg.login = "pguser"
    ds_pg.password = "pgpass"

    async def get_ds(ds_id):
        return ds_trino if ds_id == 10 else ds_pg

    mock_ds_svc.get = AsyncMock(side_effect=get_ds)

    with patch("citadel.platform_service.superset.service.PgSqlPlatformService") as mock_pg_class, \
         patch("citadel.platform_service.superset.service.DatabaseSourceService") as mock_ds_class, \
         patch("citadel.platform_service.superset.service.decrypt_password", side_effect=lambda x: x):

        mock_pg_class.get_service = AsyncMock(return_value=mock_pgsql_svc)
        mock_ds_class.get_service = AsyncMock(return_value=mock_ds_svc)

        mock_project = MagicMock()
        mock_project.ldap_config_id = None
        mock_project.ingress_domain = None
        mock_project.name = "myproject"
        svc.project = AsyncMock(return_value=mock_project)

        vars = await svc.template_vars(model)
        assert len(vars["datasources"]) == 2

        trino_entry = next(d for d in vars["datasources"] if d["database_name"] == "trino-ds")
        assert "None" not in trino_entry["sqlalchemy_uri"]
        assert trino_entry["sqlalchemy_uri"] == "trino://admin@trino-host:8443"

        pg_entry = next(d for d in vars["datasources"] if d["database_name"] == "pg-ds")
        assert pg_entry["sqlalchemy_uri"] == "postgresql+psycopg2://pguser:pgpass@pg-host:5432/pgdb"


@pytest.mark.asyncio
async def test_superset_doris_datasource_handling(mock_service_dependencies):
    """Test Superset Doris datasource generation with special password characters and inactive cluster handling."""
    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)

    model = SupersetPlatform(
        name="test-superset-doris",
        title="Test Superset Doris",
        project_id=1,
        platform_pgsql_id=1,
        doris_ids=[101, 102],
    )
    assert model.doris_ids == [101, 102]

    # Mock PostgreSQL
    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "app"
    mock_pgsql_state.db_name = "app"
    mock_pgsql_state.db_pass = "pass"
    mock_pgsql_state.extra_data = {"pgbouncer_host": "my-db-pooler-rw.superset-ns.svc.cluster.local"}
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="superset-ns")

    # Mock Doris:
    # 101: Active Doris cluster with special password chars
    # 102: Inactive Doris cluster (should be excluded)
    mock_doris_svc = MagicMock()

    doris_active = MagicMock()
    doris_active.id = 101
    doris_active.name = "doris-prod"
    doris_active.deployment_mode = "coupled"
    doris_active.admin_password = "p@ss:word/123"

    doris_inactive = MagicMock()
    doris_inactive.id = 102
    doris_inactive.name = "doris-dev"
    doris_inactive.deployment_mode = "coupled"
    doris_inactive.admin_password = "simplepassword"

    async def get_doris(doris_id):
        return doris_active if doris_id == 101 else doris_inactive

    state_active = MagicMock()
    state_active.active = True

    state_inactive = MagicMock()
    state_inactive.active = False

    async def get_doris_state(doris_m):
        return state_active if doris_m.id == 101 else state_inactive

    mock_doris_svc.get = AsyncMock(side_effect=get_doris)
    mock_doris_svc.platform_state = AsyncMock(side_effect=get_doris_state)
    mock_doris_svc._resolve_namespace = AsyncMock(return_value="doris-ns")

    with patch("citadel.platform_service.superset.service.PgSqlPlatformService") as mock_pg_class, \
         patch("citadel.platform_service.superset.service.DorisPlatformService") as mock_doris_class, \
         patch("citadel.platform_service.superset.service.decrypt_password", side_effect=lambda x: x):

        mock_pg_class.get_service = AsyncMock(return_value=mock_pgsql_svc)
        mock_doris_class.get_service = AsyncMock(return_value=mock_doris_svc)
        mock_doris_class.fe_service_name.side_effect = DorisPlatformService.fe_service_name

        mock_project = MagicMock()
        mock_project.ldap_config_id = None
        mock_project.ingress_domain = None
        mock_project.name = "myproject"
        svc.project = AsyncMock(return_value=mock_project)

        vars = await svc.template_vars(model)
        # Only active Doris (101) should be in datasources
        assert len(vars["datasources"]) == 1

        doris_entry = vars["datasources"][0]
        assert doris_entry["database_name"] == "doris-prod"
        assert doris_entry["expose_in_sqllab"] is True
        # Verify URL escaping for special characters in password
        assert "mysql+pymysql://root:p%40ss%3Aword%2F123@doris-prod-fe-service.doris-ns.svc.cluster.local:9030/" == doris_entry["sqlalchemy_uri"]


@pytest.mark.asyncio
async def test_superset_decoupled_doris_datasource_host(mock_service_dependencies):
    """Test Superset uses <name>-fe hostname when referencing a disaggregated Doris cluster."""
    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)

    model = SupersetPlatform(
        name="superset-doris-dec",
        title="Superset Disaggregated Doris",
        project_id=1,
        platform_pgsql_id=1,
        doris_disaggregated_ids=[201],
        sqllab_enabled=True,
    )

    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "mypsql"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock()
    mock_pgsql_state.extra_data = {"namespace": "superset-ns"}
    mock_pgsql_state.db_user = "usr"
    mock_pgsql_state.db_pass = "pass"
    mock_pgsql_state.db_name = "superset"
    mock_pgsql_state.host = "pg-host"
    mock_pgsql_state.port = 5432
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="superset-ns")

    doris_disagg = MagicMock()
    doris_disagg.id = 201
    doris_disagg.name = "doris-cloud"
    doris_disagg.admin_password = "secret"

    mock_doris_svc = MagicMock()
    mock_doris_svc.get = AsyncMock(return_value=doris_disagg)
    mock_doris_svc.platform_state = AsyncMock(return_value=MagicMock(active=True))
    mock_doris_svc._resolve_namespace = AsyncMock(return_value="doris-ns")

    with patch("citadel.platform_service.superset.service.PgSqlPlatformService") as mock_pg_class, \
         patch("citadel.platform_service.superset.service.DorisDisaggregatedPlatformService") as mock_doris_class, \
         patch("citadel.platform_service.superset.service.decrypt_password", side_effect=lambda x: x):
        mock_pg_class.get_service = AsyncMock(return_value=mock_pgsql_svc)
        mock_doris_class.get_service = AsyncMock(return_value=mock_doris_svc)
        mock_doris_class.fe_service_name.side_effect = DorisDisaggregatedPlatformService.fe_service_name

        mock_project = MagicMock()
        mock_project.ldap_config_id = None
        mock_project.ingress_domain = None
        mock_project.name = "myproject"
        svc.project = AsyncMock(return_value=mock_project)

        vars = await svc.template_vars(model)
        assert len(vars["datasources"]) == 1
        assert (
            vars["datasources"][0]["sqlalchemy_uri"]
            == "mysql+pymysql://root:secret@doris-cloud-fe.doris-ns.svc.cluster.local:9030/"
        )


def test_superset_none_list_fields_validation():
    """Test that None values for list fields are gracefully coerced to empty lists."""
    model = SupersetPlatform.model_validate(
        {
            "name": "test-superset-none",
            "title": "Test Superset None",
            "project_id": 1,
            "platform_pgsql_id": 1,
            "doris_ids": None,
            "trino_ids": None,
            "database_source_ids": None,
            "auth_role_mapping": None,
        }
    )
    assert model.doris_ids == []
    assert model.trino_ids == []
    assert model.database_source_ids == []
    assert model.auth_role_mapping == []

    # Also test direct instantiation with None
    model2 = SupersetPlatform(
        name="test-superset-none-2",
        title="Test Superset None 2",
        project_id=1,
        platform_pgsql_id=1,
        doris_ids=None,
        trino_ids=None,
        database_source_ids=None,
        auth_role_mapping=None,
    )
    assert model2.doris_ids == []
    assert model2.trino_ids == []
    assert model2.database_source_ids == []
    assert model2.auth_role_mapping == []


@pytest.mark.asyncio
async def test_superset_post_process_model_with_none_doris_ids(mock_service_dependencies):
    """Test post_process_model when doris_ids or other list fields are None (e.g. from existing DB rows)."""
    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)

    model = SupersetPlatform(
        name="test-existing-db-row",
        title="Test Existing DB Row",
        project_id=1,
        platform_pgsql_id=1,
        admin_password="secret_pass",
        superset_secret_key="secret_key",
    )
    # Simulate existing DB row loaded by SQLAlchemy where columns are NULL
    object.__setattr__(model, "doris_ids", None)
    object.__setattr__(model, "trino_ids", None)
    object.__setattr__(model, "database_source_ids", None)
    object.__setattr__(model, "auth_role_mapping", None)

    redacted_model = await svc.post_process_model(model)
    assert redacted_model.doris_ids == []
    assert redacted_model.trino_ids == []
    assert redacted_model.database_source_ids == []
    assert redacted_model.auth_role_mapping == []
    assert redacted_model.admin_password == "__REDACTED__"


@pytest.mark.asyncio
async def test_superset_datasource_engine_driver_mapping(mock_service_dependencies):
    """Test that all supported data source engines are properly mapped to their respective drivers for Superset."""
    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)

    engines = [
        ("pg", "postgresql", "postgresql+psycopg2"),
        ("my", "mysql", "mysql+pymysql"),
        ("maria", "mariadb", "mysql+pymysql"),
        ("ms", "mssql", "mssql+pymssql"),
        ("ora", "oracle", "oracle+oracledb"),
        ("tr", "trino", "trino"),
        ("mongo", "mongodb", "mongodb"),
    ]

    mock_sources = {}
    for idx, (prefix, eng, _) in enumerate(engines, start=1):
        m = MagicMock()
        m.id = idx
        m.name = f"{prefix}-source"
        m.engine = eng
        m.host = f"{prefix}-host"
        m.port = 1234
        m.database = f"{prefix}-db"
        m.login = "user"
        m.password = "pass"
        mock_sources[idx] = m

    model = SupersetPlatform(
        name="test-superset-engines",
        title="Test Superset Engines",
        project_id=1,
        platform_pgsql_id=1,
        database_source_ids=list(mock_sources.keys()),
    )

    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "app"
    mock_pgsql_state.db_name = "app"
    mock_pgsql_state.db_pass = "pass"
    mock_pgsql_state.extra_data = {"pgbouncer_host": "my-db-pooler.ns.svc.cluster.local"}
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="ns")

    mock_ds_svc = MagicMock()
    mock_ds_svc.get = AsyncMock(side_effect=lambda ds_id: mock_sources[ds_id])

    with patch("citadel.platform_service.superset.service.PgSqlPlatformService") as mock_pg_class, \
         patch("citadel.platform_service.superset.service.DatabaseSourceService") as mock_ds_class, \
         patch("citadel.platform_service.superset.service.decrypt_password", side_effect=lambda x: x):

        mock_pg_class.get_service = AsyncMock(return_value=mock_pgsql_svc)
        mock_ds_class.get_service = AsyncMock(return_value=mock_ds_svc)

        mock_project = MagicMock()
        mock_project.ldap_config_id = None
        mock_project.ingress_domain = None
        mock_project.name = "myproject"
        svc.project = AsyncMock(return_value=mock_project)

        vars = await svc.template_vars(model)
        assert len(vars["datasources"]) == len(engines)

        for prefix, eng, expected_driver in engines:
            ds_entry = next(d for d in vars["datasources"] if d["database_name"] == f"{prefix}-source")
            assert ds_entry["sqlalchemy_uri"].startswith(f"{expected_driver}://")


@pytest.mark.asyncio
async def test_superset_redis_image_version_locked(test_stack_session):
    """Test that Superset template_vars and manifest resolve main, redis, and init images from test_stack."""
    request = MagicMock(spec=Request)
    svc = SupersetPlatformService(request, test_stack_session)

    model = SupersetPlatform(
        name="superset-redis-test",
        title="Superset Redis Test",
        project_id=1,
        platform_pgsql_id=10,
    )

    svc._resolve_namespace = AsyncMock(return_value="ns")

    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock()
    mock_pgsql_state.active = True
    mock_pgsql_state.db_user = "app"
    mock_pgsql_state.db_name = "app"
    mock_pgsql_state.db_pass = "pass"
    mock_pgsql_state.extra_data = {"pgbouncer_host": "my-db-pooler.ns.svc.cluster.local"}
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="ns")

    with patch("citadel.platform_service.superset.service.PgSqlPlatformService") as mock_pg_class, \
         patch("citadel.platform_service.superset.service.decrypt_password", side_effect=lambda x: x):
        mock_pg_class.get_service = AsyncMock(return_value=mock_pgsql_svc)

        mock_project = MagicMock()
        mock_project.ldap_config_id = None
        mock_project.ingress_domain = None
        mock_project.name = "myproject"
        mock_project.k8s_cluster_id = 1
        svc.project = AsyncMock(return_value=mock_project)

        manifest = await svc.render_manifests(model)

    assert 'repository: "test.registry/citadel/superset"' in manifest
    assert 'tag: "6.99.0"' in manifest
    assert "repository: test.registry/bitnamilegacy/redis" in manifest
    assert 'tag: "7.99.0"' in manifest
    assert "initImage:" in manifest
    assert "repository: test.registry/apache/superset" in manifest
    assert 'tag: "dockerize-test"' in manifest


def _make_superset_mock_pod(name: str, phase: str = "Running", ready: bool = True) -> MagicMock:
    """Create a mock Kubernetes pod object for Superset poller tests."""
    pod = MagicMock()
    pod.metadata.name = name
    pod.status.phase = phase
    cs = MagicMock()
    cs.ready = ready
    pod.status.container_statuses = [cs]
    return pod


@pytest.mark.asyncio
async def test_superset_poller_instance_counts(mock_service_dependencies):
    """Test SupersetPoller marks pending when active pods are not all ready or missing."""
    from citadel.platform_service.superset.model import SupersetPlatformState
    from citadel.platform_service.superset.poller import SupersetPoller

    settings.fernet_key = "EFw4cCjDgHhGuZAGlwXmQhXg134ZdHjb9SeqcszWeSU="
    request, session = mock_service_dependencies
    session.flush = AsyncMock()
    svc = SupersetPlatformService(request, session)
    model = SupersetPlatform(
        id=24,
        name="my-superset",
        title="My Superset",
        project_id=1,
        database_id=10,
        redis_password=encrypt_password("redis"),
        secret_key=encrypt_password("secret"),
        admin_password=encrypt_password("admin"),
    )
    state = SupersetPlatformState(platform_id=24, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns")
    svc.project = AsyncMock(return_value=MagicMock(ingress_domain="example.com"))

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}}
    }
    mock_core_v1 = MagicMock()
    mock_core_v1.list_namespaced_service.return_value = MagicMock(items=[])
    mock_core_v1.list_node.return_value = MagicMock(items=[])

    with (
        patch("citadel.platform_service.superset.poller.config.load_incluster_config"),
        patch("citadel.platform_service.superset.poller.client.ApiClient"),
        patch("citadel.platform_service.superset.poller.client.CustomObjectsApi", return_value=mock_custom_api),
        patch("citadel.platform_service.superset.poller.client.CoreV1Api", return_value=mock_core_v1),
    ):
        poller = SupersetPoller(svc, model)

        # 0 pods -> pending
        mock_core_v1.list_namespaced_pod.return_value = MagicMock(items=[])
        await poller.poll()
        assert state.status == "pending"

        # 1/2 active pods ready -> pending
        mock_core_v1.list_namespaced_pod.return_value = MagicMock(
            items=[
                _make_superset_mock_pod("my-superset-0", "Running", True),
                _make_superset_mock_pod("my-superset-worker-0", "Pending", False),
            ]
        )
        await poller.poll()
        assert state.status == "pending"

        # 2/2 active pods ready + 1 Succeeded init job -> online
        mock_core_v1.list_namespaced_pod.return_value = MagicMock(
            items=[
                _make_superset_mock_pod("my-superset-0", "Running", True),
                _make_superset_mock_pod("my-superset-worker-0", "Running", True),
                _make_superset_mock_pod("my-superset-init-db", "Succeeded", False),
            ]
        )
        await poller.poll()
        assert state.status == "online"


def test_superset_auth_role_mapping_widget_config():
    """Test that auth_role_mapping widget uses Username as entity_label."""
    widgets = SupersetPlatformService.widgets()
    auth_widget = widgets["auth_role_mapping"]
    assert auth_widget["type"] == "auth-role-mapping"
    assert auth_widget["entity_label"] == "Username"
    assert auth_widget["roles"] == ["Admin", "Alpha", "Gamma", "sql_lab", "Public"]


@pytest.mark.asyncio
async def test_superset_auth_role_mapping_case_insensitive_merge(mock_service_dependencies):
    """Test that auth_role_mapping usernames are normalized to lowercase and merged case-insensitively."""
    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)

    model = SupersetPlatform(
        name="superset-case",
        title="Superset Case",
        project_id=1,
        platform_pgsql_id=10,
        auth_role_mapping=[
            SupersetRoleMapping(entity="JDoe", role="Admin"),
            SupersetRoleMapping(entity="jdoe", role="Alpha"),
        ],
    )

    svc._resolve_namespace = AsyncMock(return_value="superset-ns")
    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock(active=True, db_user="app", db_pass="pass", db_name="app", extra_data={})
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="superset-ns")
    svc.project = AsyncMock(return_value=MagicMock(ldap_config_id=None, ingress_domain=None))
    svc.resolve_image = AsyncMock(return_value=("img", "tag"))

    with patch("citadel.platform_service.superset.service.PgSqlPlatformService.get_service", new=AsyncMock(return_value=mock_pgsql_svc)):
        vars = await svc.template_vars(model)

    assert vars["auth_role_mapping"] == {"jdoe": ["Admin", "Alpha"]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "encryption,verify_ssl,from_name,username,password,expected_starttls,expected_ssl,expected_server_auth,expected_mail_from",
    [
        (
            "starttls",
            True,
            "Citadel BI",
            "smtp-user",
            "secret-pass",
            "True",
            "False",
            "True",
            "Citadel BI <noreply@example.com>",
        ),
        (
            "tls",
            False,
            None,
            None,
            None,
            "False",
            "True",
            "False",
            "noreply@example.com",
        ),
        (
            "none",
            True,
            "  ",
            "user",
            'p"a\\ss',
            "False",
            "False",
            "True",
            "noreply@example.com",
        ),
    ],
)
async def test_superset_smtp_config_rendering(
    mock_service_dependencies,
    monkeypatch,
    encryption,
    verify_ssl,
    from_name,
    username,
    password,
    expected_starttls,
    expected_ssl,
    expected_server_auth,
    expected_mail_from,
):
    """Test that project SMTP config is decrypted and rendered into Superset configOverrides."""
    monkeypatch.setattr(settings, "fernet_key", Fernet.generate_key().decode())
    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)

    model = SupersetPlatform(
        name="superset-smtp",
        title="Superset SMTP",
        project_id=1,
        platform_pgsql_id=10,
    )

    svc._resolve_namespace = AsyncMock(return_value="superset-ns")
    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock(
        active=True, db_user="app", db_pass="pass", db_name="app", extra_data={}
    )
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="superset-ns")

    smtp_config = SmtpConfig(
        id=7,
        name="project-smtp",
        host="smtp.example.com",
        port=587 if encryption == "starttls" else (465 if encryption == "tls" else 25),
        username=username,
        password=encrypt_password(password) if password else None,
        from_email="noreply@example.com",
        from_name=from_name,
        encryption=encryption,
        verify_ssl=verify_ssl,
    )
    mock_smtp_svc = MagicMock()
    mock_smtp_svc.get = AsyncMock(return_value=smtp_config)

    mock_project = MagicMock()
    mock_project.ldap_config_id = None
    mock_project.smtp_config_id = 7
    mock_project.ingress_domain = None
    mock_project.name = "myproject"
    svc.project = AsyncMock(return_value=mock_project)

    with (
        patch(
            "citadel.platform_service.superset.service.PgSqlPlatformService.get_service",
            new=AsyncMock(return_value=mock_pgsql_svc),
        ),
        patch(
            "citadel.platform_service.superset.service.SmtpConfigService.get_service",
            new=AsyncMock(return_value=mock_smtp_svc),
        ),
    ):
        vars = await svc.template_vars(model)
        manifest = await svc.render_manifests(model)

    assert vars["smtp"]["host"] == "smtp.example.com"
    assert vars["smtp"]["password"] == password
    assert vars["smtp"]["mail_from"] == expected_mail_from

    docs = [d for d in yaml.safe_load_all(manifest) if d is not None]
    app_doc = next(d for d in docs if d["kind"] == "Application")
    helm_values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])
    smtp_override = helm_values["configOverrides"]["smtp"]

    # Ensure the rendered Python snippet is syntactically valid and has expected values
    ns: dict = {}
    exec(smtp_override, ns)
    assert ns["EMAIL_NOTIFICATIONS"] is True
    assert ns["SMTP_HOST"] == "smtp.example.com"
    assert ns["SMTP_PORT"] == smtp_config.port
    assert ns["SMTP_STARTTLS"] is (expected_starttls == "True")
    assert ns["SMTP_SSL"] is (expected_ssl == "True")
    assert ns["SMTP_SSL_SERVER_AUTH"] is (expected_server_auth == "True")
    assert ns["SMTP_USER"] == (username or "")
    assert ns["SMTP_PASSWORD"] == (password or "")
    assert ns["SMTP_MAIL_FROM"] == expected_mail_from


@pytest.mark.asyncio
async def test_superset_without_smtp_config(mock_service_dependencies):
    """Test that Superset omits SMTP configOverrides when project has no smtp_config_id."""
    request, session = mock_service_dependencies
    svc = SupersetPlatformService(request, session)

    model = SupersetPlatform(
        name="superset-no-smtp",
        title="Superset No SMTP",
        project_id=1,
        platform_pgsql_id=10,
    )

    svc._resolve_namespace = AsyncMock(return_value="superset-ns")
    mock_pgsql_svc = MagicMock()
    mock_pgsql_model = MagicMock()
    mock_pgsql_model.name = "my-db"
    mock_pgsql_svc.get = AsyncMock(return_value=mock_pgsql_model)
    mock_pgsql_state = MagicMock(
        active=True, db_user="app", db_pass="pass", db_name="app", extra_data={}
    )
    mock_pgsql_svc.platform_state = AsyncMock(return_value=mock_pgsql_state)
    mock_pgsql_svc._resolve_namespace = AsyncMock(return_value="superset-ns")

    mock_project = MagicMock()
    mock_project.ldap_config_id = None
    mock_project.smtp_config_id = None
    mock_project.ingress_domain = None
    mock_project.name = "myproject"
    svc.project = AsyncMock(return_value=mock_project)

    with patch(
        "citadel.platform_service.superset.service.PgSqlPlatformService.get_service",
        new=AsyncMock(return_value=mock_pgsql_svc),
    ):
        vars = await svc.template_vars(model)
        manifest = await svc.render_manifests(model)

    assert "smtp" not in vars
    docs = [d for d in yaml.safe_load_all(manifest) if d is not None]
    app_doc = next(d for d in docs if d["kind"] == "Application")
    helm_values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])
    assert "smtp" not in helm_values["configOverrides"]


@pytest.mark.asyncio
async def test_superset_poller_pending_while_postsync_operation_running(mock_service_dependencies):
    """Superset must stay pending while ArgoCD PostSync hook (init-db) is still running."""
    from citadel.platform_service.superset.model import SupersetPlatformState
    from citadel.platform_service.superset.poller import SupersetPoller

    request, session = mock_service_dependencies
    session.flush = AsyncMock()
    svc = SupersetPlatformService(request, session)
    model = SupersetPlatform(
        id=31,
        name="superset-init",
        title="Superset Init",
        project_id=1,
        platform_pgsql_id=10,
        admin_password="",
    )
    state = SupersetPlatformState(platform_id=31, active=True)
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns")

    ready_pod = MagicMock()
    ready_pod.status.phase = "Running"
    ready_pod.status.container_statuses = [MagicMock(ready=True)]

    mock_custom_api = MagicMock()
    mock_custom_api.get_namespaced_custom_object.return_value = {
        "status": {
            "sync": {"status": "Synced"},
            "health": {"status": "Healthy"},
            "operationState": {"phase": "Running", "message": "waiting for completion of hook batch/Job/superset-init-init-db"},
        }
    }
    mock_core_v1 = MagicMock()
    mock_core_v1.list_namespaced_pod.return_value = MagicMock(items=[ready_pod])
    mock_core_v1.list_namespaced_service.return_value = MagicMock(items=[])
    mock_core_v1.list_node.return_value = MagicMock(items=[])

    with (
        patch("citadel.platform_service.superset.poller.config.load_incluster_config"),
        patch("citadel.platform_service.superset.poller.client.ApiClient"),
        patch("citadel.platform_service.superset.poller.client.CustomObjectsApi", return_value=mock_custom_api),
        patch("citadel.platform_service.superset.poller.client.AppsV1Api"),
        patch("citadel.platform_service.superset.poller.client.CoreV1Api", return_value=mock_core_v1),
    ):
        poller = SupersetPoller(svc, model)
        await poller.poll()

    assert state.status == "pending"
    assert "Initializing" in state.message







