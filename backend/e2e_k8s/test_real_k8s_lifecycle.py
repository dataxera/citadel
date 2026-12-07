# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from contextlib import contextmanager

import httpx
from kubernetes import client as k8s_client
import pytest

from .conftest import (
    ClusterCapabilities,
    decommission_and_delete_service,
    deploy_and_verify_service,
    poll_until,
    unwrap_state,
)


def _require_argocd(k8s_preflight: ClusterCapabilities) -> None:
    """Skip test if the linked cluster does not have ArgoCD installed."""
    if not k8s_preflight.has_argocd:
        pytest.skip("Linked cluster does not have ArgoCD (applications.argoproj.io) installed")


@contextmanager
def _dedicated_pgsql(
    api_client: httpx.Client,
    project_id: int,
    pg_name: str,
    title: str,
):
    """Deploy a dedicated CNPG PostgreSQL instance for a single metadata service and clean up."""
    create_resp = api_client.post(
        "/platform/pgsql",
        json={
            "project_id": project_id,
            "name": pg_name,
            "title": title,
            "instances": 1,
            "storage_size": "1Gi",
        },
    )
    assert create_resp.status_code == 200, create_resp.text
    pg_id = create_resp.json()["data"]["id"]

    try:
        deploy_resp = api_client.post(f"/platform/pgsql/{pg_id}/_deploy")
        assert deploy_resp.status_code == 200, deploy_resp.text

        def _is_online():
            r = api_client.get(f"/platform/pgsql/{pg_id}/_state")
            if r.status_code != 200:
                return None
            state = unwrap_state(r)
            return state if state.get("status") == "online" else None

        poll_until(_is_online, timeout=300, interval=5, desc=f"{pg_name} online")
        yield pg_id
    finally:
        decommission_and_delete_service(api_client, "/platform/pgsql", pg_id, pg_name)


@pytest.fixture(scope="module")
def e2e_deployed_pgsql(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
):
    """Deploy a shared CNPG PostgreSQL instance for non-conflicting service tests."""
    _require_argocd(k8s_preflight)
    if not k8s_preflight.has_cnpg:
        pytest.skip("Linked cluster does not have CloudNativePG (clusters.postgresql.cnpg.io) installed")

    project_id = e2e_cluster_and_project["project_id"]
    run_id = e2e_cluster_and_project["run_id"]
    with _dedicated_pgsql(
        api_client, project_id, f"e2e-shared-pg-{run_id}", f"E2E Shared Postgres {run_id}"
    ) as pg_id:
        yield pg_id


def test_k8s_cluster_real_celery_poll(
    api_client: httpx.Client,
    e2e_cluster_and_project: dict,
):
    """Verify real Celery worker polls the linked Kubernetes cluster and updates status."""
    cluster_id = e2e_cluster_and_project["cluster_id"]

    refresh_resp = api_client.post(f"/k8s_clusters/{cluster_id}/_refresh")
    assert refresh_resp.status_code == 200, refresh_resp.text

    def _is_online():
        resp = api_client.get(f"/k8s_clusters/{cluster_id}/_state")
        assert resp.status_code == 200, resp.text
        status_info = unwrap_state(resp)
        if status_info.get("status") == "online" and status_info.get("node_count", 0) >= 1:
            return status_info
        return None

    status_info = poll_until(_is_online, timeout=90, interval=3, desc="k8s_cluster online status")
    assert status_info.get("k8s_version"), "Expected non-empty k8s_version from real cluster"


def test_custom_app_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
):
    """Deploy, verify overview, restart, and decommission custom_app on the linked cluster."""
    _require_argocd(k8s_preflight)
    run_id = e2e_cluster_and_project["run_id"]
    app_name = f"e2e-nginx-{run_id}"

    def _restart(app_id: int):
        restart_resp = api_client.post(
            f"/platform/custom-app/{app_id}/_actions",
            json={"action": "restart_service"},
        )
        assert restart_resp.status_code == 200, restart_resp.text

    deploy_and_verify_service(
        api_client,
        "/platform/custom-app",
        {
            "project_id": e2e_cluster_and_project["project_id"],
            "name": app_name,
            "title": f"E2E Custom App {run_id}",
            "container_url": "nginx:alpine",
            "http_port": 80,
            "replicas": 1,
        },
        namespace=e2e_cluster_and_project["project_name"],
        deploy_timeout=360,
        post_online_hook=_restart,
    )


def test_pgsql_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
):
    """Deploy and decommission a minimal pgsql instance when CloudNativePG CRD is installed."""
    _require_argocd(k8s_preflight)
    if not k8s_preflight.has_cnpg:
        pytest.skip("Linked cluster does not have CloudNativePG (clusters.postgresql.cnpg.io) installed")

    run_id = e2e_cluster_and_project["run_id"]
    pg_name = f"e2e-pg-{run_id}"

    def _verify_pod(_pg_id: int):
        v1 = k8s_client.CoreV1Api()
        pods = v1.list_namespaced_pod(namespace=e2e_cluster_and_project["project_name"])
        assert any(pg_name in p.metadata.name for p in pods.items)

    deploy_and_verify_service(
        api_client,
        "/platform/pgsql",
        {
            "project_id": e2e_cluster_and_project["project_id"],
            "name": pg_name,
            "title": f"E2E Postgres {run_id}",
            "instances": 1,
            "storage_size": "1Gi",
        },
        namespace=e2e_cluster_and_project["project_name"],
        deploy_timeout=300,
        post_online_hook=_verify_pod,
    )


def test_hive_metastore_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
    e2e_deployed_pgsql: int,
    e2e_s3_storage: int,
):
    """Deploy and decommission hive_metastore backed by CNPG PostgreSQL and S3Storage."""
    _require_argocd(k8s_preflight)
    run_id = e2e_cluster_and_project["run_id"]

    deploy_and_verify_service(
        api_client,
        "/platform/hive-metastore",
        {
            "project_id": e2e_cluster_and_project["project_id"],
            "name": f"e2e-hms-{run_id}",
            "title": f"E2E HMS {run_id}",
            "database_id": e2e_deployed_pgsql,
            "s3_storage_id": e2e_s3_storage,
            "replica_count": 1,
        },
        namespace=e2e_cluster_and_project["project_name"],
        deploy_timeout=360,
    )


def test_trino_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
    e2e_deployed_pgsql: int,
):
    """Deploy and decommission a Trino cluster with a PostgreSQL DatabaseSource catalog."""
    _require_argocd(k8s_preflight)
    run_id = e2e_cluster_and_project["run_id"]
    namespace = e2e_cluster_and_project["project_name"]

    ds_name = f"e2e-trino-pg-{run_id}"
    ds_resp = api_client.post(
        "/database-sources",
        json={
            "project_id": e2e_cluster_and_project["project_id"],
            "name": ds_name,
            "title": f"E2E Trino PG {run_id}",
            "engine": "postgresql",
            "host": f"e2e-shared-pg-{run_id}-pooler-rw.{namespace}.svc.cluster.local",
            "port": 5432,
            "database": "app",
            "username": "app",
            "password": "e2e-password",
        },
    )
    assert ds_resp.status_code == 200, ds_resp.text
    ds_id = ds_resp.json()["data"]["id"]

    try:
        deploy_and_verify_service(
            api_client,
            "/platform/trino",
            {
                "project_id": e2e_cluster_and_project["project_id"],
                "name": f"e2e-trino-{run_id}",
                "title": f"E2E Trino {run_id}",
                "replica_count": 1,
                "database_source_ids": [ds_id],
            },
            namespace=namespace,
            deploy_timeout=360,
        )
    finally:
        api_client.delete(
            f"/database-sources/{ds_id}",
            headers={"X-RESOURCE-NAME": ds_name},
        )


def test_superset_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
):
    """Deploy and decommission Apache Superset backed by a dedicated CNPG PostgreSQL."""
    _require_argocd(k8s_preflight)
    if not k8s_preflight.has_cnpg:
        pytest.skip("Linked cluster does not have CloudNativePG (clusters.postgresql.cnpg.io) installed")
    run_id = e2e_cluster_and_project["run_id"]
    project_id = e2e_cluster_and_project["project_id"]

    with _dedicated_pgsql(
        api_client, project_id, f"e2e-sup-pg-{run_id}", f"E2E Superset PG {run_id}"
    ) as pg_id:
        deploy_and_verify_service(
            api_client,
            "/platform/superset",
            {
                "project_id": project_id,
                "name": f"e2e-superset-{run_id}",
                "title": f"E2E Superset {run_id}",
                "platform_pgsql_id": pg_id,
            },
            namespace=e2e_cluster_and_project["project_name"],
            deploy_timeout=360,
        )


def test_airflow_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
):
    """Deploy and decommission Apache Airflow backed by a dedicated CNPG PostgreSQL."""
    _require_argocd(k8s_preflight)
    if not k8s_preflight.has_cnpg:
        pytest.skip("Linked cluster does not have CloudNativePG (clusters.postgresql.cnpg.io) installed")
    run_id = e2e_cluster_and_project["run_id"]
    project_id = e2e_cluster_and_project["project_id"]

    with _dedicated_pgsql(
        api_client, project_id, f"e2e-af-pg-{run_id}", f"E2E Airflow PG {run_id}"
    ) as pg_id:
        deploy_and_verify_service(
            api_client,
            "/platform/airflow",
            {
                "project_id": project_id,
                "name": f"e2e-airflow-{run_id}",
                "title": f"E2E Airflow {run_id}",
                "platform_pgsql_id": pg_id,
                "cpu_request": 0.1,
                "mem_request": 0.5,
            },
            namespace=e2e_cluster_and_project["project_name"],
            deploy_timeout=600,
        )


def test_kafka_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
):
    """Deploy and decommission Apache Kafka when Strimzi CRDs are installed."""
    _require_argocd(k8s_preflight)
    if not k8s_preflight.has_strimzi:
        pytest.skip("Linked cluster does not have Strimzi (kafkas.kafka.strimzi.io) installed")
    run_id = e2e_cluster_and_project["run_id"]

    deploy_and_verify_service(
        api_client,
        "/platform/kafka",
        {
            "project_id": e2e_cluster_and_project["project_id"],
            "name": f"e2e-kafka-{run_id}",
            "title": f"E2E Kafka {run_id}",
            "replica_count": 1,
            "storage_size": "2Gi",
        },
        namespace=e2e_cluster_and_project["project_name"],
        deploy_timeout=420,
    )


def test_nifi_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
):
    """Deploy and decommission Apache NiFi on the linked Kubernetes cluster."""
    _require_argocd(k8s_preflight)
    run_id = e2e_cluster_and_project["run_id"]

    deploy_and_verify_service(
        api_client,
        "/platform/nifi",
        {
            "project_id": e2e_cluster_and_project["project_id"],
            "name": f"e2e-nifi-{run_id}",
            "title": f"E2E NiFi {run_id}",
            "replica_count": 1,
            "storage_size": "2Gi",
        },
        namespace=e2e_cluster_and_project["project_name"],
        deploy_timeout=420,
    )


def test_doris_real_k8s_lifecycle(
    api_client: httpx.Client,
    k8s_preflight: ClusterCapabilities,
    e2e_cluster_and_project: dict,
):
    """Deploy and decommission Apache Doris when Doris Operator CRDs are installed."""
    _require_argocd(k8s_preflight)
    if not k8s_preflight.has_doris:
        pytest.skip("Linked cluster does not have Doris Operator (dorisclusters.doris.selectdb.com) installed")
    run_id = e2e_cluster_and_project["run_id"]

    deploy_and_verify_service(
        api_client,
        "/platform/doris",
        {
            "project_id": e2e_cluster_and_project["project_id"],
            "name": f"e2e-doris-{run_id}",
            "title": f"E2E Doris {run_id}",
            "fe_replicas": 1,
            "be_replicas": 1,
            "fe_storage_size": "2Gi",
            "be_storage_size": "5Gi",
        },
        namespace=e2e_cluster_and_project["project_name"],
        deploy_timeout=480,
    )
