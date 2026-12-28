# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from citadel.platform_service.kafka.model import KafkaPlatform, KafkaPlatformState
from citadel.platform_service.kafka.service import build_promote_dr_state
from citadel.tasks import kafka_dr_tasks


@pytest.mark.asyncio
async def test_step_check_source_and_drain_lag_unreachable():
    """Unreachable source cluster sets source_was_up=False and returns immediately."""
    svc = MagicMock()
    source_model = KafkaPlatform(id=1, name="kafka-src", title="Src", project_id=1)
    target_model = KafkaPlatform(
        id=2,
        name="kafka-dr",
        title="DR",
        project_id=2,
        is_replica=True,
        replica_source_id=1,
    )
    svc.get = AsyncMock(return_value=source_model)
    svc.platform_state = AsyncMock(
        return_value=KafkaPlatformState(platform_id=1, active=True)
    )
    dr_state = build_promote_dr_state(source_id=1, target_name="kafka-dr")

    with patch(
        "citadel.tasks.kafka_dr_tasks._check_kafka_reachable",
        new=AsyncMock(return_value=False),
    ):
        await kafka_dr_tasks._step_check_source_and_drain_lag(
            svc, target_model, dr_state
        )

    assert dr_state["context"]["source_was_up"] is False


@pytest.mark.asyncio
async def test_step_check_source_and_drain_lag_waits_for_zero():
    """When source is up, step polls replication status until lag hits 0."""
    svc = MagicMock()
    source_model = KafkaPlatform(id=1, name="kafka-src", title="Src", project_id=1)
    target_model = KafkaPlatform(
        id=2,
        name="kafka-dr",
        title="DR",
        project_id=2,
        is_replica=True,
        replica_source_id=1,
    )
    svc.get = AsyncMock(return_value=source_model)
    svc.platform_state = AsyncMock(
        return_value=KafkaPlatformState(platform_id=1, active=True)
    )
    svc.get_replication_status = AsyncMock(
        side_effect=[
            {"sync_state": "catching_up", "total_lag_messages": 10},
            {"sync_state": "synchronized", "total_lag_messages": 0},
        ]
    )
    dr_state = build_promote_dr_state(source_id=1, target_name="kafka-dr")

    with patch(
        "citadel.tasks.kafka_dr_tasks._check_kafka_reachable",
        new=AsyncMock(return_value=True),
    ), patch("citadel.tasks.kafka_dr_tasks.asyncio.sleep", new=AsyncMock()):
        await kafka_dr_tasks._step_check_source_and_drain_lag(
            svc, target_model, dr_state
        )

    assert dr_state["context"]["source_was_up"] is True
    assert svc.get_replication_status.await_count == 2


@pytest.mark.asyncio
async def test_step_stop_mm2_and_promote_flips_model_and_cleans_shadow_svcs():
    """Promoting flips is_replica=False, deletes shadow Services, and deploys."""
    svc = MagicMock()
    svc.session = MagicMock()
    svc.session.commit = AsyncMock()
    source_model = KafkaPlatform(
        id=1, name="kafka-src", title="Src", project_id=1, replica_count=3
    )
    target_model = KafkaPlatform(
        id=2,
        name="kafka-dr",
        title="DR",
        project_id=2,
        is_replica=True,
        replica_source_id=1,
    )
    svc.get = AsyncMock(return_value=source_model)
    svc._is_cross_cluster_pair = AsyncMock(return_value=True)
    svc._resolve_namespace = AsyncMock(return_value="proj-1")
    svc.kubeconfig = AsyncMock(return_value="kubeconfig")
    svc._delete_cilium_repl_services = AsyncMock()
    svc.deploy = AsyncMock()

    dr_state = build_promote_dr_state(source_id=1, target_name="kafka-dr")
    await kafka_dr_tasks._step_stop_mm2_and_promote(svc, target_model, dr_state)

    assert target_model.is_replica is False
    assert target_model.promoted_from_id == 1
    assert target_model.replica_source_id is None
    svc._delete_cilium_repl_services.assert_awaited_once_with(
        "kubeconfig", "proj-1", "kafka-src", 3
    )
    svc.deploy.assert_awaited_once_with(target_model)


@pytest.mark.asyncio
async def test_step_reconfigure_source_as_replica_fails_when_unreachable():
    """If old source is unreachable, reverse-replication step raises actionable RuntimeError."""
    svc = MagicMock()
    source_model = KafkaPlatform(id=1, name="kafka-src", title="Src", project_id=1)
    target_model = KafkaPlatform(
        id=2, name="kafka-dr", title="DR", project_id=2, is_replica=False, promoted_from_id=1
    )
    svc.get = AsyncMock(return_value=source_model)
    dr_state = build_promote_dr_state(source_id=1, target_name="kafka-dr")

    with patch(
        "citadel.tasks.kafka_dr_tasks._check_kafka_reachable",
        new=AsyncMock(return_value=False),
    ):
        with pytest.raises(RuntimeError, match="currently unreachable"):
            await kafka_dr_tasks._step_reconfigure_source_as_replica(
                svc, target_model, dr_state
            )


@pytest.mark.asyncio
async def test_step_reconfigure_source_as_replica_succeeds():
    """Reachable old source is flipped to replica of promoted cluster and deployed."""
    svc = MagicMock()
    svc.session = MagicMock()
    svc.session.commit = AsyncMock()
    source_model = KafkaPlatform(id=1, name="kafka-src", title="Src", project_id=1)
    target_model = KafkaPlatform(
        id=2, name="kafka-dr", title="DR", project_id=2, is_replica=False, promoted_from_id=1
    )
    svc.get = AsyncMock(return_value=source_model)
    svc.deploy = AsyncMock()
    svc.kubeconfig = AsyncMock(return_value=None)
    svc._resolve_namespace = AsyncMock(return_value="proj-1")
    svc._build_k8s_client = MagicMock()

    dr_state = build_promote_dr_state(
        source_id=1, target_name="kafka-dr", replication_policy="identity"
    )
    with patch(
        "citadel.tasks.kafka_dr_tasks._check_kafka_reachable",
        new=AsyncMock(return_value=True),
    ), patch(
        "citadel.tasks.kafka_dr_tasks._inspect_mm2_cr",
        return_value={"ready": True, "ready_message": "Ready"},
    ):
        await kafka_dr_tasks._step_reconfigure_source_as_replica(
            svc, target_model, dr_state
        )

    assert source_model.is_replica is True
    assert source_model.replica_source_id == 2
    assert source_model.replication_policy == "identity"
    svc.deploy.assert_awaited_once_with(source_model)
