# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import yaml
from fastapi import Request
from jinja2 import Environment, FileSystemLoader
from pydantic import ValidationError

from citadel.fw.model import AsyncSession
from citadel.platform_service.kafka import router as kafka_router
from citadel.platform_service.kafka.actions import KafkaPromoteAction
from citadel.platform_service.kafka.model import KafkaPlatform, KafkaPlatformState
from citadel.platform_service.kafka.poller import KafkaPoller
from citadel.platform_service.kafka.service import (
    KafkaPlatformService,
    _build_strimzi_jvm_options,
    _compute_sync_state,
    _is_internal_topic,
    _parse_kafka_offsets_output,
    build_promote_dr_state,
)


@pytest.fixture
def mock_service_deps():
    """Return mocked FastAPI Request and SQLModel AsyncSession."""
    request = MagicMock(spec=Request)
    request.state = SimpleNamespace(user=SimpleNamespace(email="ops@example.com"))
    session = MagicMock(spec=AsyncSession)
    exec_result = MagicMock()
    exec_result.all.return_value = []
    exec_result.first.return_value = None
    session.exec = AsyncMock(return_value=exec_result)
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    session.get = AsyncMock(return_value=None)
    return request, session


def _render_template(filename: str, context: dict) -> str:
    """Render a Kafka Jinja2 manifest template for testing."""
    env = Environment(loader=FileSystemLoader(KafkaPlatformService.template_directory))
    return env.get_template(filename).render(**context)


def test_kafka_dr_model_defaults():
    """Verify default DR field values on KafkaPlatform."""
    model = KafkaPlatform(name="kafka-a", title="Kafka A", project_id=1)
    assert model.is_replica is False
    assert model.replica_source_id is None
    assert model.replication_policy == "identity"
    assert model.sync_group_offsets is True
    assert model.mm2_replicas == 1
    assert model.promoted_from_id is None


def test_kafka_dr_model_validation():
    """Test positive and negative validation rules for Kafka DR fields."""
    valid = KafkaPlatform.model_validate(
        {
            "name": "kafka-dr",
            "title": "Kafka DR",
            "project_id": 1,
            "is_replica": True,
            "replica_source_id": 10,
            "replication_policy": "default",
            "mm2_replicas": 2,
        }
    )
    assert valid.is_replica is True
    assert valid.replication_policy == "default"
    assert valid.mm2_replicas == 2

    with pytest.raises(ValidationError, match="replica_source_id is required"):
        KafkaPlatform.model_validate(
            {
                "name": "kafka-dr",
                "title": "Kafka DR",
                "project_id": 1,
                "is_replica": True,
            }
        )

    with pytest.raises(ValidationError, match="cannot replicate from itself"):
        KafkaPlatform.model_validate(
            {
                "id": 5,
                "name": "kafka-dr",
                "title": "Kafka DR",
                "project_id": 1,
                "is_replica": True,
                "replica_source_id": 5,
            }
        )

    with pytest.raises(ValidationError, match="replication_policy must be one of"):
        KafkaPlatform.model_validate(
            {
                "name": "kafka-dr",
                "title": "Kafka DR",
                "project_id": 1,
                "replication_policy": "invalid",
            }
        )

    with pytest.raises(ValidationError, match="mm2_replicas must be between 1 and 5"):
        KafkaPlatform.model_validate(
            {
                "name": "kafka-dr",
                "title": "Kafka DR",
                "project_id": 1,
                "mm2_replicas": 6,
            }
        )


def test_kafka_dr_widgets_no_id_label():
    """Ensure relationship widget labels omit 'ID' per constitution."""
    widgets = KafkaPlatformService.widgets()
    assert widgets["replica_source_id"]["label"] == "Replica Source"
    assert "ID" not in widgets["replica_source_id"]["label"]


def test_kafka_templates_primary_and_cert_sans():
    """Primary Kafka certificate includes repl listener SANs and application enables repl listener."""
    ctx = {
        "name": "kafka-a",
        "namespace": "proj-a",
        "project_name": "proj-a",
        "project_title": "Project A",
        "service_title": "Kafka A",
        "enable_loadbalancer": False,
        "chart_repo": "oci://example",
        "chart_name": "kafka",
        "chart_version": "0.1.6-alpha",
        "replica_count": 3,
        "cpu_request": 2.0,
        "cpu_limit": 4.0,
        "mem_request": 8.0,
        "mem_limit": 8.0,
        "storage_size": "50Gi",
        "jvm_xms_gb": 4.0,
        "jvm_xmx_gb": 4.0,
        "jvm_max_direct_memory_gb": 2.0,
        "jvm_extra_opts": "-XX:+UseG1GC",
        "is_replica": False,
        "is_cross_cluster_cilium": False,
        "replica_source_ca_crt": None,
    }
    cert = _render_template("05-certificate.yml.j2", ctx)
    assert "kafka-a-kafka-repl-bootstrap.proj-a.svc.cluster.local" in cert
    assert "kafka-a-kafka-repl-0.proj-a.svc.cluster.local" in cert
    assert "kafka-a-kafka-repl-8.proj-a.svc.cluster.local" in cert

    app = _render_template("10-application.yml.j2", ctx)
    assert "replicationListener:" in app
    assert "enabled: true" in app
    assert "replica:" not in app

    assert "kind: Secret" not in _render_template("01-secret.yml.j2", ctx)
    assert "kind: Service" not in _render_template("20-services.yml.j2", ctx)


def test_kafka_templates_cross_cluster_cilium_replica():
    """Cross-cluster Cilium replica renders CA secret, MM2 Helm values, and shadow Services."""
    ctx = {
        "name": "kafka-dr",
        "namespace": "proj-b",
        "project_name": "proj-b",
        "project_title": "Project B",
        "service_title": "Kafka DR",
        "enable_loadbalancer": False,
        "chart_repo": "oci://example",
        "chart_name": "kafka",
        "chart_version": "0.1.6-alpha",
        "replica_count": 3,
        "cpu_request": 2.0,
        "cpu_limit": 4.0,
        "mem_request": 8.0,
        "mem_limit": 8.0,
        "storage_size": "50Gi",
        "jvm_xms_gb": 4.0,
        "jvm_xmx_gb": 4.0,
        "jvm_max_direct_memory_gb": 2.0,
        "jvm_extra_opts": "-XX:+UseG1GC",
        "is_replica": True,
        "is_cross_cluster_cilium": True,
        "replica_source_cluster": "kafka-a",
        "replica_source_namespace": "proj-a",
        "replica_source_broker_count": 3,
        "replica_source_bootstrap": "kafka-a-kafka-repl-bootstrap.proj-a.svc.cluster.local:9095",
        "replica_source_ca_crt": "-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n",
        "replication_policy": "identity",
        "topics_pattern": ".*",
        "topics_exclude_pattern": None,  # Simulate legacy NULL column
        "groups_pattern": None,
        "groups_exclude_pattern": None,
        "sync_group_offsets": True,
        "mm2_replicas": None,
    }
    secret = _render_template("01-secret.yml.j2", ctx)
    assert "kafka-dr-replica-source-ca" in secret
    assert "-----BEGIN CERTIFICATE-----" in secret

    app = _render_template("10-application.yml.j2", ctx)
    assert "sourceCluster: \"kafka-a\"" in app
    assert "sourceCaSecretName: \"kafka-dr-replica-source-ca\"" in app
    assert "replicationPolicy: \"identity\"" in app
    assert "mm2Replicas: 1" in app
    app_doc = yaml.safe_load(app)
    helm_values = yaml.safe_load(app_doc["spec"]["source"]["helm"]["values"])
    assert helm_values["replica"]["topicsExcludePattern"] == r".*[\-\.]internal,.*\.replica,__.*,mm2-.*"

    svcs = _render_template("20-services.yml.j2", ctx)
    assert "name: kafka-a-kafka-repl-bootstrap" in svcs
    assert "name: kafka-a-kafka-repl-0" in svcs
    assert "name: kafka-a-kafka-repl-1" in svcs
    assert "name: kafka-a-kafka-repl-2" in svcs
    assert "service.cilium.io/affinity: \"remote\"" in svcs


def test_parse_kafka_offsets_output_and_sync_state():
    """Verify offset output parsing and sync_state calculation."""
    raw = "orders:0:100\norders:1:150\nevents:0:42\nbadline\n"
    parsed = _parse_kafka_offsets_output(raw)
    assert parsed == {"orders": 250, "events": 42}

    state, _ = _compute_sync_state(
        mm2_info={"ready": True, "connectors": [{"name": "src", "state": "RUNNING"}]},
        source_reachable=True,
        target_ready_brokers=3,
        total_lag_messages=0,
    )
    assert state == "synchronized"

    state, msg = _compute_sync_state(
        mm2_info={"ready": True, "connectors": [{"name": "src", "state": "RUNNING"}]},
        source_reachable=True,
        target_ready_brokers=3,
        total_lag_messages=125,
    )
    assert state == "catching_up"
    assert "125" in msg

    state, _ = _compute_sync_state(
        mm2_info={"ready": False, "connectors": [{"name": "src", "state": "FAILED"}]},
        source_reachable=True,
        target_ready_brokers=3,
        total_lag_messages=None,
    )
    assert state == "disconnected"

    state, msg = _compute_sync_state(
        mm2_info={"ready": True, "connectors": [{"name": "src", "state": "RUNNING"}]},
        source_reachable=True,
        target_ready_brokers=3,
        total_lag_messages=0,
        source_user_topics_count=0,
    )
    assert state == "synchronized"
    assert "no user topics" in msg

    state, msg = _compute_sync_state(
        mm2_info={"ready": True, "connectors": [{"name": "src", "state": "RUNNING"}]},
        source_reachable=True,
        target_ready_brokers=3,
        total_lag_messages=None,
        source_offsets_error="exec timeout",
    )
    assert state == "unknown"
    assert "exec timeout" in msg

    assert _is_internal_topic("kafka-dr-mm2-configs") is True
    assert _is_internal_topic("kafka-dr-mm2-offsets") is True
    assert _is_internal_topic("kafka-dr-mm2-status") is True
    assert _is_internal_topic("heartbeats") is True
    assert _is_internal_topic("__consumer_offsets") is True
    assert _is_internal_topic("orders") is False


def test_build_promote_dr_state_toggle():
    """reconfigure_source_as_replica controls whether the 4th step is included."""
    with_rev = build_promote_dr_state(
        source_id=1, target_name="kafka-dr", reconfigure_source_as_replica=True
    )
    assert [s["key"] for s in with_rev["steps"]] == [
        "check_source_and_drain_lag",
        "stop_mm2_and_promote",
        "wait_mm2_stopped_and_healthy",
        "reconfigure_source_as_replica",
    ]

    without_rev = build_promote_dr_state(
        source_id=1, target_name="kafka-dr", reconfigure_source_as_replica=False
    )
    assert len(without_rev["steps"]) == 3
    assert "reconfigure_source_as_replica" not in [s["key"] for s in without_rev["steps"]]


@pytest.mark.asyncio
async def test_kafka_create_replica_rejects_replica_source(mock_service_deps):
    """Cannot create a DR replica from another DR replica."""
    request, session = mock_service_deps
    svc = KafkaPlatformService(request, session)
    src = KafkaPlatform(
        id=2,
        name="kafka-dr",
        title="Kafka DR",
        project_id=1,
        is_replica=True,
        replica_source_id=1,
    )
    with pytest.raises(ValueError, match="Cannot create a DR replica from another DR replica"):
        await svc.create_replica(src, target_name="kafka-dr-2")


@pytest.mark.asyncio
async def test_kafka_promote_action_availability(mock_service_deps):
    """Promote action is available only on active DR replica clusters."""
    request, session = mock_service_deps
    svc = KafkaPlatformService(request, session)

    primary = KafkaPlatform(id=1, name="k1", title="K1", project_id=1, is_replica=False)
    replica = KafkaPlatform(
        id=2, name="k2", title="K2", project_id=1, is_replica=True, replica_source_id=1
    )

    with patch.object(
        svc,
        "platform_state",
        new=AsyncMock(return_value=KafkaPlatformState(platform_id=1, active=True)),
    ):
        assert await KafkaPromoteAction(primary, svc).available() is False

    with patch.object(
        svc,
        "platform_state",
        new=AsyncMock(return_value=KafkaPlatformState(platform_id=2, active=True)),
    ):
        assert await KafkaPromoteAction(replica, svc).available() is True

    with patch.object(
        svc,
        "platform_state",
        new=AsyncMock(return_value=KafkaPlatformState(platform_id=2, active=False)),
    ):
        assert await KafkaPromoteAction(replica, svc).available() is False


@pytest.mark.asyncio
async def test_kafka_poller_preserves_dr_state(mock_service_deps):
    """KafkaPoller must preserve existing dr_state in state.extra_data."""
    request, session = mock_service_deps
    svc = KafkaPlatformService(request, session)
    model = KafkaPlatform(
        id=2, name="kafka-dr", title="Kafka DR", project_id=1, is_replica=True, replica_source_id=1
    )
    existing_state = KafkaPlatformState(
        platform_id=2,
        active=True,
        extra_data={
            "dr_state": {"status": "in_progress", "run_id": 99},
            "replication_status": {"sync_state": "synchronized", "total_lag_messages": 0},
        },
    )
    poller = KafkaPoller(svc, model)

    with patch.object(svc, "kubeconfig", new=AsyncMock(return_value=None)), \
         patch.object(svc, "_resolve_namespace", new=AsyncMock(return_value="proj-1")), \
         patch.object(svc, "platform_state", new=AsyncMock(return_value=existing_state)), \
         patch.object(svc, "project", new=AsyncMock(return_value=SimpleNamespace(ingress_domain="example.com"))), \
         patch.object(svc, "refresh_state_before_poll_write", new=AsyncMock(return_value=(existing_state, True))), \
         patch("citadel.platform_service.kafka.poller.asyncio.to_thread", new=AsyncMock(return_value=("online", "Synced", {}, [], [], "kafka-dr-kafka-bootstrap"))):
        await poller.poll()

    assert existing_state.extra_data["dr_state"] == {"status": "in_progress", "run_id": 99}
    assert existing_state.extra_data["replication_status"] == {"sync_state": "synchronized", "total_lag_messages": 0}
    assert existing_state.extra_data["is_replica"] is True
    assert existing_state.extra_data["replica_source_id"] == 1


def test_build_strimzi_jvm_options():
    """Verify KafkaPlatform JVM tuning maps cleanly to Strimzi jvmOptions."""
    model = KafkaPlatform(
        name="kafka-a",
        title="Kafka A",
        project_id=1,
        mem_limit=8.0,
        jvm_xms_gb=4.0,
        jvm_xmx_gb=4.0,
        jvm_max_direct_memory_gb=2.0,
        jvm_extra_opts="-XX:+UseG1GC -XX:MaxGCPauseMillis=20 -XX:-DisableExplicitGC",
    )
    opts = _build_strimzi_jvm_options(model)
    assert opts["-Xms"] == "4096m"
    assert opts["-Xmx"] == "4096m"
    assert opts["-XX"]["MaxDirectMemorySize"] == "2048m"
    assert opts["-XX"]["UseG1GC"] == "true"
    assert opts["-XX"]["MaxGCPauseMillis"] == "20"
    assert opts["-XX"]["DisableExplicitGC"] == "false"


def test_kafka_dr_routes_registered():
    """Ensure Kafka DR custom view routes are registered on the cached FastAPI router."""
    paths = {route.path for route in kafka_router.routes}
    assert "/platform/kafka/{id}/_create-replica" in paths
    assert "/platform/kafka/{id}/_promote" in paths
    assert "/platform/kafka/{id}/_dr-resume" in paths
    assert "/platform/kafka/{id}/_replication-status" in paths
