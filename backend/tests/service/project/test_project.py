# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch

from citadel.fw.model import get_engine
from citadel.service.k8s_cluster.model import K8sClusterStatus
from sqlmodel.ext.asyncio.session import AsyncSession


def test_create_project(client: TestClient, test_cluster: dict):
    response = client.post(
        "/api/v1/projects",
        json={
            "name": "test-project",
            "title": "Test Project",
            "description": "A test project",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "apps.example.com",
        },
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["name"] == "test-project"
    assert data["title"] == "Test Project"
    assert data["description"] == "A test project"
    assert "id" in data


def test_list_projects(client: TestClient, test_cluster: dict):
    # Create two projects
    client.post(
        "/api/v1/projects",
        json={"name": "p1", "title": "P1", "k8s_cluster_id": test_cluster["id"], "ingress_domain": "p1.example.com"},
    )
    client.post(
        "/api/v1/projects",
        json={"name": "p2", "title": "P2", "k8s_cluster_id": test_cluster["id"], "ingress_domain": "p2.example.com"},
    )

    response = client.get("/api/v1/projects")
    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) == 2
    names = [p["name"] for p in data]
    assert "p1" in names
    assert "p2" in names


def test_get_project(client: TestClient, test_cluster: dict):
    create_resp = client.post(
        "/api/v1/projects",
        json={"name": "p1", "title": "P1", "k8s_cluster_id": test_cluster["id"], "ingress_domain": "p1.example.com"},
    )
    project_id = create_resp.json()["data"]["id"]

    response = client.get(f"/api/v1/projects/{project_id}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["name"] == "p1"


def test_update_project(client: TestClient, test_cluster: dict):
    create_resp = client.post(
        "/api/v1/projects",
        json={"name": "p1", "title": "P1", "k8s_cluster_id": test_cluster["id"], "ingress_domain": "p1.example.com"},
    )
    project_id = create_resp.json()["data"]["id"]

    response = client.put(
        f"/api/v1/projects/{project_id}",
        json={
            "name": "p1",
            "title": "P1 Updated",
            "k8s_cluster_id": test_cluster["id"],
        },
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["name"] == "p1"
    assert data["title"] == "P1 Updated"


def test_delete_project(client: TestClient, test_cluster: dict):
    create_resp = client.post(
        "/api/v1/projects",
        json={"name": "p1", "title": "P1", "k8s_cluster_id": test_cluster["id"], "ingress_domain": "p1.example.com"},
    )
    project_id = create_resp.json()["data"]["id"]

    # Deleting before decommissioning must be rejected
    blocked_resp = client.delete(
        f"/api/v1/projects/{project_id}", headers={"X-RESOURCE-NAME": "p1"}
    )
    assert blocked_resp.status_code == 422
    assert "decommission" in str(blocked_resp.json()["detail"]).lower()

    # Decommission first, then delete succeeds
    decomm_resp = client.post(
        f"/api/v1/projects/{project_id}/_decommission",
        headers={"X-RESOURCE-NAME": "p1"},
        json={"force": True},
    )
    assert decomm_resp.status_code == 200

    response = client.delete(
        f"/api/v1/projects/{project_id}", headers={"X-RESOURCE-NAME": "p1"}
    )
    assert response.status_code == 200

    # Verify it's gone
    get_resp = client.get(f"/api/v1/projects/{project_id}")
    assert get_resp.status_code == 404


def test_project_scoping(client: TestClient, test_cluster: dict):
    # Create two projects
    p1 = client.post(
        "/api/v1/projects",
        json={"name": "p1", "title": "P1", "k8s_cluster_id": test_cluster["id"], "ingress_domain": "p1.example.com"},
    ).json()["data"]
    p2 = client.post(
        "/api/v1/projects",
        json={"name": "p2", "title": "P2", "k8s_cluster_id": test_cluster["id"], "ingress_domain": "p2.example.com"},
    ).json()["data"]

    # Create a project-scoped PgSQL platform in P1
    headers_p1 = {"X-Project-ID": str(p1["id"])}
    resp1 = client.post(
        "/api/v1/platform/pgsql",
        json={
            "project_id": p1["id"],
            "name": "pg1",
            "title": "PG1",
            "version": "14",
            "storage_class": "standard",
            "storage_size": "10Gi",
        },
        headers=headers_p1,
    )
    assert resp1.status_code == 200, resp1.json()

    # Create a project-scoped PgSQL platform in P2
    headers_p2 = {"X-Project-ID": str(p2["id"])}
    resp2 = client.post(
        "/api/v1/platform/pgsql",
        json={
            "project_id": p2["id"],
            "name": "pg2",
            "title": "PG2",
            "version": "14",
            "storage_class": "standard",
            "storage_size": "10Gi",
        },
        headers=headers_p2,
    )
    assert resp2.status_code == 200, resp2.json()

    # List PgSQL platforms in P1
    resp_p1 = client.get("/api/v1/platform/pgsql", headers=headers_p1)
    assert resp_p1.status_code == 200
    recs_p1 = resp_p1.json()["data"]
    assert len(recs_p1) == 1
    assert recs_p1[0]["name"] == "pg1"

    # List PgSQL platforms in P2
    resp_p2 = client.get("/api/v1/platform/pgsql", headers=headers_p2)
    assert resp_p2.status_code == 200
    recs_p2 = resp_p2.json()["data"]
    assert len(recs_p2) == 1
    assert recs_p2[0]["name"] == "pg2"

    resp_all = client.get("/api/v1/platform/pgsql")
    assert resp_all.status_code == 200
    recs_all = resp_all.json()["data"]

    assert len(recs_all) == 2


@patch(
    "citadel.platform_service.base.PlatformService._deploy_to_cluster",
    return_value=None,
)
@patch(
    "citadel.platform_service.base.PlatformService._decommission_from_cluster",
    return_value=None,
)
@patch(
    "citadel.platform_service.base.PlatformService._check_decommission_remaining",
    return_value=[],
)
@patch(
    "citadel.platform_service.pgsql.PgSqlPlatformService.poll_status",
    return_value=None,
)
def test_project_state(
    mock_poll_status,
    mock_check_remaining,
    mock_decommission,
    mock_deploy,
    client: TestClient,
):
    # Create cluster
    c1 = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "state-test-cluster",
            "title": "State Test Cluster",
            "type": "remote",
            "kubeconfig": "config",
        },
    ).json()["data"]

    # Create project
    p1 = client.post(
        "/api/v1/projects",
        json={
            "name": "state-test",
            "title": "State Test",
            "k8s_cluster_id": c1["id"],
            "ingress_domain": "state.example.com",
        },
    ).json()["data"]

    # Check initial state
    resp = client.get(f"/api/v1/projects/{p1['id']}/_state")
    assert resp.status_code == 200
    state_data = resp.json()
    assert state_data["pgsql"] == 0
    assert state_data["trino"] == 0
    assert state_data["hive_metastore"] == 0
    assert state_data["superset"] == 0
    assert state_data["kafka"] == 0
    assert state_data["nifi"] == 0

    # Create PgSql platform
    headers_p1 = {"X-Project-ID": str(p1["id"])}
    plat = client.post(
        "/api/v1/platform/pgsql",
        json={
            "name": "pg-test",
            "title": "PG Test",
            "instances": 1,
            "project_id": p1["id"],
        },
        headers=headers_p1,
    ).json()["data"]

    # Check state again, should still be 0 since active state hasn't been set
    resp = client.get(f"/api/v1/projects/{p1['id']}/_state")
    assert resp.json()["pgsql"] == 0

    # Update platform state to active
    client.post(
        f"/api/v1/platform/pgsql/{plat['id']}/_state",
        json={"active": True, "status": "online"},
        headers=headers_p1,
    )

    # Check project state, should now be 1
    resp = client.get(f"/api/v1/projects/{p1['id']}/_state")
    assert resp.json()["pgsql"] == 1

    # Decommission platform
    client.post(
        f"/api/v1/platform/pgsql/{plat['id']}/_decommission",
        headers={"X-RESOURCE-NAME": "pg-test", **headers_p1},
    )

    # Check project state, should be 0 again
    resp = client.get(f"/api/v1/projects/{p1['id']}/_state")
    assert resp.json()["pgsql"] == 0

def test_project_with_ldap(client: TestClient, test_cluster: dict):
    # 1. Create global LDAP config
    ldap_resp = client.post(
        "/api/v1/ldap_configs",
        json={
            "name": "global-ldap",
            "title": "Global LDAP",
            "server_url": "ldap://ldap.example.com",
            "user_search_base": "dc=example,dc=com",
            "user_search_filter": "(uid={0})",
            "username_attr": "uid",
        }
    )
    assert ldap_resp.status_code == 200
    ldap_id = ldap_resp.json()["data"]["id"]

    # 2. Create project with LDAP config
    proj_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-with-ldap",
            "title": "Project with LDAP",
            "k8s_cluster_id": test_cluster["id"],
            "ldap_config_id": ldap_id,
            "ingress_domain": "ldap-proj.example.com",
        }
    )
    assert proj_resp.status_code == 200
    data = proj_resp.json()["data"]
    assert data["ldap_config_id"] == ldap_id

    # 3. Verify retrieval
    get_resp = client.get(f"/api/v1/projects/{data['id']}")
    assert get_resp.json()["data"]["ldap_config_id"] == ldap_id


def test_project_excludes_envoy_nodeport_and_service_type(client: TestClient, test_cluster: dict):
    """Verify envoy_nodeport and envoy_gateway_service_type are removed from Project API and widgets."""
    proj_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-lb-only",
            "title": "Project LB Only",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "lb-only.example.com",
        },
    )
    assert proj_resp.status_code == 200
    data = proj_resp.json()["data"]
    assert "envoy_nodeport" not in data
    assert "envoy_gateway_service_type" not in data

    widgets_resp = client.get("/api/v1/projects/_widgets")
    if widgets_resp.status_code == 200:
        widgets = widgets_resp.json()
        assert "envoy_nodeport" not in widgets
        assert "envoy_gateway_service_type" not in widgets


@pytest.mark.asyncio
async def test_create_project_triggers_sync_integrations(client: TestClient, test_cluster: dict):
    """Creating a project automatically triggers sync_project_integrations_task when cluster sync is ok."""
    engine = get_engine()
    async with AsyncSession(engine) as session:
        session.add(
            K8sClusterStatus(
                k8s_cluster_id=test_cluster["id"],
                status="online",
                sync_state={"status": "completed"},
            )
        )
        await session.commit()

    with patch(
        "citadel.tasks.project_tasks.sync_project_integrations_task.delay"
    ) as mock_delay:
        resp = client.post(
            "/api/v1/projects",
            json={
                "name": "auto-sync-proj",
                "title": "Auto Sync Project",
                "k8s_cluster_id": test_cluster["id"],
                "ingress_domain": "autosync.example.com",
            },
        )
        assert resp.status_code == 200
        project_id = resp.json()["data"]["id"]
        mock_delay.assert_called_once_with(project_id)


def test_create_project_does_not_trigger_sync_when_cluster_not_synced(
    client: TestClient, test_cluster: dict
):
    """Creating a project must not trigger sync_project_integrations_task if cluster is not synced."""
    with patch(
        "citadel.tasks.project_tasks.sync_project_integrations_task.delay"
    ) as mock_delay:
        resp = client.post(
            "/api/v1/projects",
            json={
                "name": "unsynced-proj",
                "title": "Unsynced Cluster Project",
                "k8s_cluster_id": test_cluster["id"],
                "ingress_domain": "unsynced.example.com",
            },
        )
        assert resp.status_code == 200
        mock_delay.assert_not_called()


def test_create_project_validation_failure_does_not_trigger_sync(client: TestClient):
    """Failed project creation must not trigger sync_project_integrations_task."""
    with patch(
        "citadel.tasks.project_tasks.sync_project_integrations_task.delay"
    ) as mock_delay:
        resp = client.post(
            "/api/v1/projects",
            json={
                "name": "invalid-proj",
                "title": "Invalid Project",
            },
        )
        assert resp.status_code in (400, 422)
        mock_delay.assert_not_called()


def test_project_without_smtp_defaults_to_none(client: TestClient, test_cluster: dict):
    """Creating a project without smtp_config_id succeeds and defaults smtp_config_id to None."""
    proj_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-no-smtp",
            "title": "Project Without SMTP",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "nosmtp.example.com",
        },
    )
    assert proj_resp.status_code == 200, proj_resp.text
    data = proj_resp.json()["data"]
    assert data["smtp_config_id"] is None


def test_project_with_smtp_crud(client: TestClient, test_cluster: dict):
    """Creating, retrieving, updating, and clearing smtp_config_id on a project works."""
    smtp_resp_1 = client.post(
        "/api/v1/smtp_configs",
        json={
            "name": "global-smtp-1",
            "title": "Global SMTP 1",
            "host": "smtp1.example.com",
            "port": 587,
            "from_email": "noreply@example.com",
            "encryption": "starttls",
        },
    )
    assert smtp_resp_1.status_code == 200, smtp_resp_1.text
    smtp_id_1 = smtp_resp_1.json()["data"]["id"]

    smtp_resp_2 = client.post(
        "/api/v1/smtp_configs",
        json={
            "name": "global-smtp-2",
            "title": "Global SMTP 2",
            "host": "smtp2.example.com",
            "port": 465,
            "from_email": "alerts@example.com",
            "encryption": "tls",
        },
    )
    assert smtp_resp_2.status_code == 200, smtp_resp_2.text
    smtp_id_2 = smtp_resp_2.json()["data"]["id"]

    # Create project with smtp_config_id
    proj_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-with-smtp",
            "title": "Project with SMTP",
            "k8s_cluster_id": test_cluster["id"],
            "smtp_config_id": smtp_id_1,
            "ingress_domain": "smtp.example.com",
        },
    )
    assert proj_resp.status_code == 200, proj_resp.text
    data = proj_resp.json()["data"]
    assert data["smtp_config_id"] == smtp_id_1

    # Retrieve project
    get_resp = client.get(f"/api/v1/projects/{data['id']}")
    assert get_resp.status_code == 200
    assert get_resp.json()["data"]["smtp_config_id"] == smtp_id_1

    # Update to another SMTP config
    upd_resp = client.put(
        f"/api/v1/projects/{data['id']}",
        json={"smtp_config_id": smtp_id_2},
    )
    assert upd_resp.status_code == 200, upd_resp.text
    assert upd_resp.json()["data"]["smtp_config_id"] == smtp_id_2

    # Clear smtp_config_id (optional field)
    clear_resp = client.put(
        f"/api/v1/projects/{data['id']}",
        json={"smtp_config_id": None},
    )
    assert clear_resp.status_code == 200, clear_resp.text
    assert clear_resp.json()["data"]["smtp_config_id"] is None


def test_project_with_nonexistent_smtp_fails(client: TestClient, test_cluster: dict):
    """Creating a project with a nonexistent smtp_config_id fails validation."""
    proj_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-bad-smtp",
            "title": "Project Bad SMTP",
            "k8s_cluster_id": test_cluster["id"],
            "smtp_config_id": 999999,
            "ingress_domain": "badsmtp.example.com",
        },
    )
    assert proj_resp.status_code in (400, 404, 422), proj_resp.text


def test_project_widgets_include_smtp_config(client: TestClient):
    """Project form metadata includes optional smtp_config_id relationship widget."""
    resp = client.get("/api/v1/projects/_create-form")
    assert resp.status_code == 200, resp.text
    form_data = resp.json()["data"]
    widgets = form_data["widgets"]
    assert "smtp_config_id" in widgets
    smtp_widget = widgets["smtp_config_id"]
    assert smtp_widget["type"] == "relationship"
    assert smtp_widget["endpoint"] == "/api/v1/smtp_configs"
    assert "ID" not in smtp_widget["label"]
    required_fields = form_data["jsonschema"].get("required", [])
    assert "smtp_config_id" not in required_fields
    assert "ingress_domain" in required_fields
    assert widgets["ingress_domain"].get("required") is True


def test_create_project_without_ingress_domain_fails(client: TestClient, test_cluster: dict):
    """Creating a project without ingress_domain or with whitespace-only ingress_domain fails validation."""
    resp_missing = client.post(
        "/api/v1/projects",
        json={
            "name": "missing-ingress",
            "title": "Missing Ingress",
            "k8s_cluster_id": test_cluster["id"],
        },
    )
    assert resp_missing.status_code == 422, resp_missing.text

    resp_blank = client.post(
        "/api/v1/projects",
        json={
            "name": "blank-ingress",
            "title": "Blank Ingress",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "   ",
        },
    )
    assert resp_blank.status_code == 422, resp_blank.text


def test_update_project_clear_ingress_domain_fails(client: TestClient, test_cluster: dict):
    """Clearing ingress_domain on an existing project fails validation."""
    create_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "upd-ingress",
            "title": "Update Ingress",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "valid.example.com",
        },
    )
    assert create_resp.status_code == 200, create_resp.text
    project_id = create_resp.json()["data"]["id"]

    resp_clear = client.put(
        f"/api/v1/projects/{project_id}",
        json={"ingress_domain": "   "},
    )
    assert resp_clear.status_code == 422, resp_clear.text


def test_project_does_not_expose_stack_id(
    client: TestClient, test_cluster: dict
):
    """Projects no longer own stack_id because stacks are tied to K8sCluster."""
    create_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "no-stack-proj",
            "title": "No Stack Proj",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "nostack.example.com",
        },
    )
    assert create_resp.status_code == 200, create_resp.text
    project = create_resp.json()["data"]
    assert "stack_id" not in project

    from citadel.service.project.service import ProjectService

    assert "stack_id" not in ProjectService.widgets()
    all_fieldset_fields = [
        f for fs in ProjectService.fieldsets() for f in fs.get("fields", [])
    ]
    assert "stack_id" not in all_fieldset_fields


def test_project_namespace_and_service_fqdn_length_limits(
    client: TestClient, test_cluster: dict
):
    """Project namespace (>16 chars) and platform service FQDN (>64 chars) are rejected."""
    too_long_ns_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "a" * 17,
            "title": "Too Long Namespace",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "longns.example.com",
        },
    )
    assert too_long_ns_resp.status_code == 422, too_long_ns_resp.text

    proj_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "p" * 16,
            "title": "Max Namespace Project",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "maxns.example.com",
        },
    )
    assert proj_resp.status_code == 200, proj_resp.text
    proj_id = proj_resp.json()["data"]["id"]

    # 30 + 1 + 16 + 18 = 65 > 64 -> rejected
    too_long_svc = client.post(
        "/api/v1/platform/pgsql",
        json={
            "project_id": proj_id,
            "name": "s" * 30,
            "title": "Too Long Service",
            "instances": 1,
            "storage_size": "1Gi",
        },
    )
    assert too_long_svc.status_code == 422, too_long_svc.text


def test_doris_name_length_respects_fe_service_cert_cn_limit(
    client: TestClient, test_cluster: dict
):
    """Doris name validation accounts for '-fe-service' suffix in cert-manager commonName."""
    proj_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "d" * 16,
            "title": "Doris CN Limit Project",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "doriscn.example.com",
        },
    )
    assert proj_resp.status_code == 200, proj_resp.text
    proj_id = proj_resp.json()["data"]["id"]

    # namespace len = 16; suffix '-fe-service' (11) + '.' (1) + ns (16) + '.svc.cluster.local' (18) = 46
    # max Doris name len = 64 - 46 = 18
    too_long_doris = client.post(
        "/api/v1/platform/doris",
        json={
            "project_id": proj_id,
            "name": "x" * 19,
            "title": "Too Long Doris",
        },
    )
    assert too_long_doris.status_code == 422, too_long_doris.text
    assert "64" in too_long_doris.text
    assert "18" in too_long_doris.text

    exact_doris = client.post(
        "/api/v1/platform/doris",
        json={
            "project_id": proj_id,
            "name": "x" * 18,
            "title": "Exact Limit Doris",
        },
    )
    assert exact_doris.status_code == 200, exact_doris.text




