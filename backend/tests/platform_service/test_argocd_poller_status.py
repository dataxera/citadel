# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Tests for ArgoCD-based platform poller status evaluation, especially initial deploy states."""

from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from citadel.platform_service.airflow.model import AirflowPlatform, AirflowPlatformState
from citadel.platform_service.airflow.poller import AirflowPoller
from citadel.platform_service.airflow.service import AirflowPlatformService
from citadel.platform_service.custom_app.model import (
    CustomAppPlatform,
    CustomAppPlatformState,
)
from citadel.platform_service.custom_app.poller import CustomAppPoller
from citadel.platform_service.custom_app.service import CustomAppPlatformService
from citadel.platform_service.doris.model import DorisPlatform, DorisPlatformState
from citadel.platform_service.doris.poller import DorisPoller
from citadel.platform_service.doris.service import DorisPlatformService
from citadel.platform_service.foundationdb.model import (
    FoundationDBPlatform,
    FoundationDBPlatformState,
)
from citadel.platform_service.foundationdb.poller import FoundationDBPoller
from citadel.platform_service.foundationdb.service import FoundationDBPlatformService
from citadel.platform_service.hive_metastore.model import (
    HiveMetastorePlatform,
    HiveMetastorePlatformState,
)
from citadel.platform_service.hive_metastore.poller import HiveMetastorePoller
from citadel.platform_service.hive_metastore.service import HiveMetastorePlatformService
from citadel.platform_service.kafka.model import KafkaPlatform, KafkaPlatformState
from citadel.platform_service.kafka.poller import KafkaPoller
from citadel.platform_service.kafka.service import KafkaPlatformService
from citadel.platform_service.nifi.model import NifiPlatform, NifiPlatformState
from citadel.platform_service.nifi.poller import NifiPoller
from citadel.platform_service.nifi.service import NifiPlatformService
from citadel.platform_service.superset.model import (
    SupersetPlatform,
    SupersetPlatformState,
)
from citadel.platform_service.superset.poller import SupersetPoller
from citadel.platform_service.superset.service import SupersetPlatformService
from citadel.platform_service.trino.model import TrinoPlatform, TrinoPlatformState
from citadel.platform_service.trino.poller import TrinoPoller
from citadel.platform_service.trino.service import TrinoPlatformService


POLLER_CASES = [
    pytest.param(
        AirflowPlatformService,
        AirflowPoller,
        lambda: AirflowPlatform(
            id=1, name="af-test", title="AF", project_id=1, web_replicas=1, worker_replicas=1, admin_password=""
        ),
        lambda: AirflowPlatformState(platform_id=1, active=True),
        "citadel.platform_service.airflow.poller",
        id="airflow",
    ),
    pytest.param(
        CustomAppPlatformService,
        CustomAppPoller,
        lambda: CustomAppPlatform(
            id=2, name="ca-test", title="CA", project_id=1, image="nginx:latest", replicas=1
        ),
        lambda: CustomAppPlatformState(platform_id=2, active=True),
        "citadel.platform_service.custom_app.poller",
        id="custom_app",
    ),
    pytest.param(
        DorisPlatformService,
        DorisPoller,
        lambda: DorisPlatform(
            id=3, name="doris-test", title="Doris", project_id=1, fe_replicas=1, be_replicas=1
        ),
        lambda: DorisPlatformState(platform_id=3, active=True),
        "citadel.platform_service.doris.poller",
        id="doris",
    ),
    pytest.param(
        FoundationDBPlatformService,
        FoundationDBPoller,
        lambda: FoundationDBPlatform(
            id=4, name="fdb-test", title="FDB", project_id=1
        ),
        lambda: FoundationDBPlatformState(platform_id=4, active=True),
        "citadel.platform_service.foundationdb.poller",
        id="foundationdb",
    ),
    pytest.param(
        HiveMetastorePlatformService,
        HiveMetastorePoller,
        lambda: HiveMetastorePlatform(
            id=5, name="hms-test", title="HMS", project_id=1, database_id=1, replica_count=1
        ),
        lambda: HiveMetastorePlatformState(platform_id=5, active=True),
        "citadel.platform_service.hive_metastore.poller",
        id="hive_metastore",
    ),
    pytest.param(
        KafkaPlatformService,
        KafkaPoller,
        lambda: KafkaPlatform(
            id=6, name="kafka-test", title="Kafka", project_id=1, replica_count=1
        ),
        lambda: KafkaPlatformState(platform_id=6, active=True),
        "citadel.platform_service.kafka.poller",
        id="kafka",
    ),
    pytest.param(
        NifiPlatformService,
        NifiPoller,
        lambda: NifiPlatform(
            id=7, name="nifi-test", title="NiFi", project_id=1, replica_count=1
        ),
        lambda: NifiPlatformState(platform_id=7, active=True),
        "citadel.platform_service.nifi.poller",
        id="nifi",
    ),
    pytest.param(
        SupersetPlatformService,
        SupersetPoller,
        lambda: SupersetPlatform(
            id=8, name="superset-test", title="Superset", project_id=1, platform_pgsql_id=1, admin_password=""
        ),
        lambda: SupersetPlatformState(platform_id=8, active=True),
        "citadel.platform_service.superset.poller",
        id="superset",
    ),
    pytest.param(
        TrinoPlatformService,
        TrinoPoller,
        lambda: TrinoPlatform(
            id=9, name="trino-test", title="Trino", project_id=1, replica_count=1
        ),
        lambda: TrinoPlatformState(platform_id=9, active=True),
        "citadel.platform_service.trino.poller",
        id="trino",
    ),
]


async def _run_poller_with_argo_app(
    svc_cls,
    poller_cls,
    model_factory,
    state_factory,
    poller_module,
    argo_app_payload,
):
    """Helper to run a poller with a mocked ArgoCD Application response."""
    request = MagicMock()
    session = MagicMock()
    session.flush = AsyncMock()
    svc = svc_cls(request, session)
    model = model_factory()
    state = state_factory()
    svc.platform_state = AsyncMock(return_value=state)
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="ns")

    mock_custom_api = MagicMock()

    def _get_custom_object(**kwargs):
        if kwargs.get("plural") == "applications":
            return argo_app_payload
        return {"status": {}}

    mock_custom_api.get_namespaced_custom_object.side_effect = _get_custom_object
    mock_core_v1 = MagicMock()
    mock_core_v1.list_namespaced_pod.return_value = MagicMock(items=[])
    mock_core_v1.list_namespaced_service.return_value = MagicMock(items=[])
    mock_core_v1.list_node.return_value = MagicMock(items=[])

    with (
        patch(f"{poller_module}.config.load_incluster_config"),
        patch(f"{poller_module}.client.ApiClient"),
        patch(f"{poller_module}.client.CustomObjectsApi", return_value=mock_custom_api),
        patch(f"{poller_module}.client.CoreV1Api", return_value=mock_core_v1),
    ):
        poller = poller_cls(svc, model)
        await poller.poll()

    return state


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "svc_cls,poller_cls,model_factory,state_factory,poller_module",
    POLLER_CASES,
)
@pytest.mark.parametrize(
    "argo_app_payload",
    [
        pytest.param({"metadata": {"name": "app"}}, id="empty_status"),
        pytest.param(
            {"status": {"sync": {"status": "Unknown"}, "health": {"status": "Unknown"}}},
            id="unknown_health",
        ),
        pytest.param(
            {"status": {"sync": {"status": "OutOfSync"}, "health": {"status": "Missing"}}},
            id="missing_health",
        ),
        pytest.param(
            {
                "status": {
                    "sync": {"status": "Synced"},
                    "health": {"status": "Progressing"},
                }
            },
            id="progressing_health",
        ),
        pytest.param(
            {
                "status": {
                    "sync": {"status": "OutOfSync"},
                    "health": {"status": "Unknown"},
                    "operationState": {"phase": "Running"},
                }
            },
            id="operation_running",
        ),
    ],
)
async def test_argocd_pollers_initial_and_pending_states_are_pending(
    svc_cls,
    poller_cls,
    model_factory,
    state_factory,
    poller_module,
    argo_app_payload,
):
    """Newly deployed services with Unknown/Missing/Progressing ArgoCD status must be pending, not error."""
    state = await _run_poller_with_argo_app(
        svc_cls,
        poller_cls,
        model_factory,
        state_factory,
        poller_module,
        argo_app_payload,
    )
    assert state.status == "pending"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "svc_cls,poller_cls,model_factory,state_factory,poller_module",
    POLLER_CASES,
)
@pytest.mark.parametrize(
    "argo_app_payload,expected_substr",
    [
        pytest.param(
            {"status": {"sync": {"status": "Synced"}, "health": {"status": "Degraded"}}},
            "Degraded",
            id="degraded_health",
        ),
        pytest.param(
            {
                "status": {
                    "sync": {"status": "Unknown"},
                    "health": {"status": "Unknown"},
                    "conditions": [
                        {
                            "type": "ComparisonError",
                            "message": "failed to fetch chart",
                        }
                    ],
                }
            },
            "ComparisonError",
            id="comparison_error",
        ),
        pytest.param(
            {
                "status": {
                    "sync": {"status": "OutOfSync"},
                    "health": {"status": "Missing"},
                    "operationState": {
                        "phase": "Failed",
                        "message": "one or more objects failed to apply",
                    },
                }
            },
            "Failed",
            id="operation_failed",
        ),
    ],
)
async def test_argocd_pollers_real_errors_report_error(
    svc_cls,
    poller_cls,
    model_factory,
    state_factory,
    poller_module,
    argo_app_payload,
    expected_substr,
):
    """Real ArgoCD errors (Degraded, *Error conditions, Failed operation) must report error."""
    state = await _run_poller_with_argo_app(
        svc_cls,
        poller_cls,
        model_factory,
        state_factory,
        poller_module,
        argo_app_payload,
    )
    assert state.status == "error"
    assert expected_substr in state.message
