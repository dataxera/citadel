# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import time

import httpx
import pytest

from .conftest import (
    ClusterCapabilities,
    E2E_DECOMMISSION_TIMEOUT,
    E2E_DEPLOY_TIMEOUT_OVERRIDE,
    E2E_POD_READY_GRACE_SECONDS,
    check_pods_ready,
    poll_until,
    unwrap_state,
)

BLUEPRINT_SPECS = [
    pytest.param(
        {
            "blueprint_id": "managed-postgresql",
            "requires_cnpg": True,
            "requires_strimzi": False,
            "requires_doris": False,
            "requires_s3": False,
            "requires_git": False,
            "timeout": 360,
        },
        id="managed-postgresql",
    ),
    pytest.param(
        {
            "blueprint_id": "sql-lakehouse",
            "requires_cnpg": True,
            "requires_strimzi": False,
            "requires_doris": False,
            "requires_s3": True,
            "requires_git": False,
            "timeout": 600,
        },
        id="sql-lakehouse",
    ),
    pytest.param(
        {
            "blueprint_id": "analytical-warehouse",
            "requires_cnpg": True,
            "requires_strimzi": False,
            "requires_doris": True,
            "requires_s3": False,
            "requires_git": False,
            "timeout": 600,
        },
        id="analytical-warehouse",
    ),
    pytest.param(
        {
            "blueprint_id": "batch-orchestration",
            "requires_cnpg": True,
            "requires_strimzi": False,
            "requires_doris": False,
            "requires_s3": False,
            "requires_git": True,
            "timeout": 600,
            "step_overrides": {
                "airflow": {
                    "web_cpu_request": 0.1,
                    "web_mem_request": 0.5,
                    "worker_cpu_request": 0.1,
                    "worker_mem_request": 0.5,
                    "scheduler_cpu_request": 0.1,
                    "scheduler_mem_request": 0.5,
                }
            },
        },
        id="batch-orchestration",
    ),
    pytest.param(
        {
            "blueprint_id": "data-engineering",
            "requires_cnpg": True,
            "requires_strimzi": False,
            "requires_doris": True,
            "requires_s3": True,
            "requires_git": True,
            "timeout": 720,
            "step_overrides": {
                "airflow": {
                    "web_cpu_request": 0.1,
                    "web_mem_request": 0.5,
                    "worker_cpu_request": 0.1,
                    "worker_mem_request": 0.5,
                    "scheduler_cpu_request": 0.1,
                    "scheduler_mem_request": 0.5,
                }
            },
        },
        id="data-engineering",
    ),
    pytest.param(
        {
            "blueprint_id": "realtime-streaming",
            "requires_cnpg": False,
            "requires_strimzi": True,
            "requires_doris": False,
            "requires_s3": False,
            "requires_git": False,
            "timeout": 600,
        },
        id="realtime-streaming",
    ),
]


def _check_blueprint_prerequisites(
    k8s_preflight: ClusterCapabilities,
    spec: dict,
) -> None:
    """Skip blueprint test if required cluster operators/CRDs are missing."""
    if not k8s_preflight.has_argocd:
        pytest.skip("Linked cluster does not have ArgoCD (applications.argoproj.io) installed")
    if spec["requires_cnpg"] and not k8s_preflight.has_cnpg:
        pytest.skip("Linked cluster does not have CloudNativePG (clusters.postgresql.cnpg.io) installed")
    if spec["requires_strimzi"] and not k8s_preflight.has_strimzi:
        pytest.skip("Linked cluster does not have Strimzi (kafkas.kafka.strimzi.io) installed")
    if spec["requires_doris"] and not k8s_preflight.has_doris:
        pytest.skip("Linked cluster does not have Doris Operator (dorisclusters.doris.selectdb.com) installed")


@pytest.mark.parametrize("spec", BLUEPRINT_SPECS)
def test_blueprint_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
    e2e_s3_storage: int,
    e2e_git_repo: int,
    spec: dict,
):
    """Provision, deploy, poll online, decommission, and clean up each starter blueprint."""
    _check_blueprint_prerequisites(k8s_preflight, spec)

    blueprint_id = spec["blueprint_id"]
    run_id = e2e_cluster_and_project["run_id"]
    short_bp = blueprint_id.split("-")[0][:3]
    name_prefix = f"bp-{short_bp}-{run_id[:4]}"

    payload: dict = {
        "blueprint_id": blueprint_id,
        "project_id": e2e_cluster_and_project["project_id"],
        "name_prefix": name_prefix,
        "size_preset": "dev",
        "deploy_immediately": True,
    }
    if spec["requires_s3"]:
        payload["s3_storage_id"] = e2e_s3_storage
    if spec["requires_git"]:
        payload["git_repo_id"] = e2e_git_repo
        if "dags_git_branch" in spec:
            payload["dags_git_branch"] = spec["dags_git_branch"]
        if "dags_git_subpath" in spec:
            payload["dags_git_subpath"] = spec["dags_git_subpath"]
    if spec.get("step_overrides"):
        payload["step_overrides"] = spec["step_overrides"]

    resp = api_client.post("/fleet/_provision-blueprint", json=payload)
    assert resp.status_code == 200, resp.text
    resp_body = resp.json()
    provisioned = resp_body.get("data", resp_body)
    dp_id = provisioned["data_platform_id"]
    services = provisioned["services"]
    assert len(services) >= 1

    last_status: dict = {}
    last_pod_summaries: list[str] = []
    deploy_timeout = E2E_DEPLOY_TIMEOUT_OVERRIDE or spec["timeout"]
    namespace = e2e_cluster_and_project["project_name"]
    service_names = [svc["name"] for svc in services]
    pods_ready_since: float | None = None

    try:
        def _all_services_online():
            nonlocal pods_ready_since
            status_resp = api_client.get(f"/data-platforms/{dp_id}/_status")
            if status_resp.status_code == 200:
                data = status_resp.json().get("data", {})
                last_status.clear()
                last_status.update(data)
                deploy_state = data.get("deploy_state") or {}
                if deploy_state.get("status") in ("failed", "error"):
                    _, cur_pods = check_pods_ready(namespace, service_names)
                    raise AssertionError(
                        f"Blueprint {blueprint_id} deployment failed: {deploy_state!r}; pods={cur_pods!r}"
                    )
                summary = data.get("summary", {})
                if summary.get("online") == len(services):
                    return data

            pods_ready, pod_summaries = check_pods_ready(namespace, service_names)
            last_pod_summaries[:] = pod_summaries
            if pods_ready:
                if pods_ready_since is None:
                    pods_ready_since = time.monotonic()
                elif time.monotonic() - pods_ready_since >= E2E_POD_READY_GRACE_SECONDS:
                    raise AssertionError(
                        f"All pods for blueprint {blueprint_id} are Running & Ready in "
                        f"{namespace} ({pod_summaries}), but DataPlatform /_status has not "
                        f"reported all {len(services)} services online after "
                        f"{E2E_POD_READY_GRACE_SECONDS}s: last_status={last_status!r}"
                    )
            else:
                pods_ready_since = None
            return None

        try:
            poll_until(
                _all_services_online,
                timeout=deploy_timeout,
                interval=10,
                desc=f"blueprint {blueprint_id} all services online",
            )
        except TimeoutError as exc:
            raise TimeoutError(
                f"{exc}; pods={last_pod_summaries!r}; last_status={last_status!r}"
            ) from exc
    finally:
        decomm_resp = api_client.post(f"/data-platforms/{dp_id}/_decommission")
        assert decomm_resp.status_code == 200, decomm_resp.text

        for svc in reversed(services):
            route = svc["route"]
            last_decomm_state: dict = {}

            def _is_offline(svc_route=route, state_box=last_decomm_state):
                r = api_client.get(f"{svc_route}/_state")
                if r.status_code == 404:
                    return True
                state = unwrap_state(r)
                state_box.clear()
                state_box.update(state)
                return (
                    not state
                    or state.get("active") is False
                    or state.get("status") in ("offline", None)
                )

            try:
                poll_until(
                    _is_offline,
                    timeout=E2E_DECOMMISSION_TIMEOUT,
                    interval=5,
                    desc=f"blueprint {blueprint_id} service {route} decommission",
                )
            except TimeoutError as exc:
                raise TimeoutError(
                    f"{exc}; last_state={last_decomm_state!r}"
                ) from exc
            api_client.delete(route, headers={"X-RESOURCE-NAME": svc["name"]})

        api_client.delete(f"/data-platforms/{dp_id}")
