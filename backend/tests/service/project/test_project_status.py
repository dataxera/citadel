# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.service.project.actions import build_initial_project_sync_state
from citadel.service.project.k8s import (
    PROJECT_INTEGRATIONS,
    get_project_integrations_for_stack,
)
from citadel.service.stack.model import Stack


def test_project_integrations_filtered_by_stack():
    """Verify get_project_integrations_for_stack and build_initial_project_sync_state respect stack metadata."""
    # None stack returns all PROJECT_INTEGRATIONS
    assert get_project_integrations_for_stack(None) == list(PROJECT_INTEGRATIONS)

    # Stack declaring a subset filters integrations in canonical order
    subset_stack = Stack(
        name="subset",
        title="Subset",
        version="0.1.0-subset",
        configuration={
            "project_integrations": [
                "envoy_gateway",
                "namespace",
                "argocd_project",
                "unknown_key",
            ]
        },
    )
    filtered = get_project_integrations_for_stack(subset_stack)
    assert [k for k, _ in filtered] == ["namespace", "argocd_project", "envoy_gateway"]

    sync_state = build_initial_project_sync_state(filtered)
    assert sync_state["total"] == 3
    assert list(sync_state["tasks"].keys()) == [
        "namespace",
        "argocd_project",
        "envoy_gateway",
    ]
