# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import json
import time
from unittest.mock import AsyncMock, patch

import jwt
from fastapi.testclient import TestClient

from citadel.app import app
from citadel.config import settings


def _make_jwt(user_id: int, email: str) -> str:
    payload = {
        "sub": email,
        "user_id": user_id,
        "exp": time.time() + 3600,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def _setup_users_and_keys(client: TestClient) -> dict:
    old_auth = settings.enable_auth
    settings.enable_auth = False
    try:
        admin_resp = client.post(
            "/api/v1/users",
            json={
                "name": "mcp-admin",
                "title": "MCP Admin",
                "email": "mcp-admin@test.local",
                "password": "adminpassword123",
                "is_superadmin": True,
                "is_active": True,
            },
        )
        assert admin_resp.status_code == 200, admin_resp.text
        admin = admin_resp.json()["data"]
        admin_jwt = _make_jwt(admin["id"], admin["email"])

        user_resp = client.post(
            "/api/v1/users",
            json={
                "name": "mcp-user",
                "title": "MCP User",
                "email": "mcp-user@test.local",
                "password": "userpassword123",
                "is_superadmin": False,
                "is_active": True,
            },
        )
        assert user_resp.status_code == 200, user_resp.text
        user = user_resp.json()["data"]
        user_jwt = _make_jwt(user["id"], user["email"])
    finally:
        settings.enable_auth = old_auth

    settings.enable_auth = True
    try:
        rw_key = client.post(
            "/api/v1/api-keys",
            json={"name": "mcp-rw", "read_only": False},
            headers={"Authorization": f"Bearer {admin_jwt}"},
        ).json()["data"]["api_key"]

        ro_key = client.post(
            "/api/v1/api-keys",
            json={"name": "mcp-ro", "read_only": True},
            headers={"Authorization": f"Bearer {admin_jwt}"},
        ).json()["data"]["api_key"]

        user_rw_key = client.post(
            "/api/v1/api-keys",
            json={"name": "user-rw", "read_only": False},
            headers={"Authorization": f"Bearer {user_jwt}"},
        ).json()["data"]["api_key"]
    finally:
        settings.enable_auth = old_auth

    return {
        "admin": admin,
        "admin_jwt": admin_jwt,
        "rw_key": rw_key,
        "ro_key": ro_key,
        "user_rw_key": user_rw_key,
    }


def _mcp_rpc(client: TestClient, method: str, params: dict | None = None, headers: dict | None = None, req_id: int = 1):
    req_headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        **(headers or {}),
    }
    payload = {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": method,
    }
    if params is not None:
        payload["params"] = params
    return client.post("/api/v1/mcp/", json=payload, headers=req_headers)


def test_mcp_auth_and_tools_list(client: TestClient):
    """MCP endpoint requires authentication and exposes Citadel tools."""
    ctx = _setup_users_and_keys(client)
    old_auth = settings.enable_auth
    settings.enable_auth = True
    try:
        with TestClient(app=app) as mcp_client:
            # Unauthenticated request must return 401
            unauth = _mcp_rpc(mcp_client, "tools/list")
            assert unauth.status_code == 401

            # Invalid API key must return 401
            bad = _mcp_rpc(
                mcp_client,
                "tools/list",
                headers={"Authorization": "Bearer ctd_invalid_123"},
            )
            assert bad.status_code == 401

            # Valid API key can list tools
            resp = _mcp_rpc(
                mcp_client,
                "tools/list",
                headers={"Authorization": f"Bearer {ctx['rw_key']}"},
            )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            tool_names = {t["name"] for t in body["result"]["tools"]}
            for expected in [
                "get_fleet_overview",
                "list_projects",
                "get_project",
                "list_k8s_clusters",
                "list_stacks",
                "list_blueprints",
                "list_platform_services",
                "get_platform_service",
                "get_platform_service_state",
                "inspect_platform_service_drift",
                "poll_platform_service",
                "list_data_platforms",
                "get_data_platform_status",
                "list_database_sources",
                "list_s3_storages",
                "sync_k8s_cluster",
                "sync_project",
                "deploy_platform_service",
                "provision_blueprint",
                "deploy_data_platform",
            ]:
                assert expected in tool_names
    finally:
        settings.enable_auth = old_auth


def test_mcp_read_tools_and_read_only_enforcement(client: TestClient):
    """Read-only API keys can run read tools but are blocked from mutating MCP tools."""
    ctx = _setup_users_and_keys(client)
    old_auth = settings.enable_auth
    settings.enable_auth = True
    try:
        with TestClient(app=app) as mcp_client:
            ro_headers = {"Authorization": f"Bearer {ctx['ro_key']}"}
            rw_headers = {"Authorization": f"Bearer {ctx['rw_key']}"}

            # Read tool: list_blueprints
            bp_resp = _mcp_rpc(
                mcp_client,
                "tools/call",
                params={"name": "list_blueprints", "arguments": {}},
                headers=ro_headers,
            )
            assert bp_resp.status_code == 200, bp_resp.text
            bp_result = bp_resp.json()["result"]
            assert not bp_result.get("isError", False)
            assert len(bp_result["content"]) > 0
            bp_data = json.loads(bp_result["content"][0]["text"])
            assert isinstance(bp_data, dict)
            assert "id" in bp_data

            # Read tool: get_fleet_overview
            fleet_resp = _mcp_rpc(
                mcp_client,
                "tools/call",
                params={"name": "get_fleet_overview", "arguments": {}},
                headers=ro_headers,
            )
            assert fleet_resp.status_code == 200, fleet_resp.text
            assert not fleet_resp.json()["result"].get("isError", False)

            # Mutating tool with read_only=True key must be rejected
            mut_resp = _mcp_rpc(
                mcp_client,
                "tools/call",
                params={
                    "name": "provision_blueprint",
                    "arguments": {
                        "blueprint_id": "lakehouse",
                        "project_id": 1,
                    },
                },
                headers=ro_headers,
            )
            assert mut_resp.status_code == 200, mut_resp.text
            mut_result = mut_resp.json()["result"]
            assert mut_result.get("isError", False) is True
            assert "read-only" in mut_result["content"][0]["text"].lower()

            # Mutating tool with non-admin regular user key must be rejected by permission check
            user_mut_resp = _mcp_rpc(
                mcp_client,
                "tools/call",
                params={
                    "name": "provision_blueprint",
                    "arguments": {
                        "blueprint_id": "lakehouse",
                        "project_id": 1,
                    },
                },
                headers={"Authorization": f"Bearer {ctx['user_rw_key']}"},
            )
            assert user_mut_resp.status_code == 200
            assert user_mut_resp.json()["result"].get("isError", False) is True

            # Mutating tool with admin rw key delegates to provision_blueprint
            with patch(
                "citadel.mcp.server.provision_blueprint_service",
                new=AsyncMock(return_value={"blueprint_id": "lakehouse", "status": "queued"}),
            ) as mock_prov:
                ok_resp = _mcp_rpc(
                    mcp_client,
                    "tools/call",
                    params={
                        "name": "provision_blueprint",
                        "arguments": {
                            "blueprint_id": "lakehouse",
                            "project_id": 1,
                            "name_prefix": "demo",
                        },
                    },
                    headers=rw_headers,
                )
                assert ok_resp.status_code == 200, ok_resp.text
                ok_result = ok_resp.json()["result"]
                assert not ok_result.get("isError", False)
                mock_prov.assert_awaited_once()
    finally:
        settings.enable_auth = old_auth


def test_mcp_platform_service_state_and_drift_tools(client: TestClient, test_project: dict):
    """MCP exposes platform service state, live drift inspection, and poll tools."""
    ctx = _setup_users_and_keys(client)
    old_auth = settings.enable_auth
    settings.enable_auth = True
    try:
        admin_headers = {"Authorization": f"Bearer {ctx['admin_jwt']}"}
        project_id = test_project["id"]

        pg_resp = client.post(
            "/api/v1/platform/pgsql",
            json={"name": "mcp-pg", "title": "MCP PG", "project_id": project_id},
            headers=admin_headers,
        )
        assert pg_resp.status_code == 200, pg_resp.text
        pg_id = pg_resp.json()["data"]["id"]

        with TestClient(app=app) as mcp_client:
            ro_headers = {"Authorization": f"Bearer {ctx['ro_key']}"}
            rw_headers = {"Authorization": f"Bearer {ctx['rw_key']}"}

            # 1. get_platform_service_state redacts sensitive fields and returns drift_details
            mock_state_payload = {
                "status": "outdated",
                "active": True,
                "message": "Config outdated (Phase: Cluster in healthy state, Instances: 1/1)",
                "db_user": "app",
                "db_pass": "super-secret-password",
                "drift_details": [{"app_name": "mcp-pg", "changes": []}],
                "extra_data": {
                    "drift_details": [{"app_name": "mcp-pg", "changes": []}],
                },
            }
            with patch(
                "citadel.platform_service.pgsql.state.PgSqlState.get",
                new=AsyncMock(return_value=mock_state_payload),
            ):
                state_resp = _mcp_rpc(
                    mcp_client,
                    "tools/call",
                    params={
                        "name": "get_platform_service_state",
                        "arguments": {
                            "service_type": "pgsql",
                            "service_id": pg_id,
                            "project_id": project_id,
                        },
                    },
                    headers=ro_headers,
                )
            assert state_resp.status_code == 200, state_resp.text
            state_result = state_resp.json()["result"]
            assert not state_result.get("isError", False), state_result
            state_data = json.loads(state_result["content"][0]["text"])
            assert state_data["status"] == "outdated"
            assert state_data["db_pass"] == "__REDACTED__"
            assert state_data["drift_details"] == [{"app_name": "mcp-pg", "changes": []}]

            # 2. inspect_platform_service_drift compares expected vs live ArgoCD Application
            expected_manifest = (
                "apiVersion: argoproj.io/v1alpha1\n"
                "kind: Application\n"
                "metadata:\n"
                "  name: mcp-pg\n"
                "  namespace: argocd\n"
                "spec:\n"
                "  source:\n"
                "    repoURL: https://charts.example.com\n"
                "    chart: cnpg-cluster\n"
                "    targetRevision: 0.2.0\n"
                "    helm:\n"
                "      values: |\n"
                "        cluster:\n"
                "          instances: 2\n"
            )
            live_app = {
                "spec": {
                    "source": {
                        "repoURL": "https://charts.example.com",
                        "chart": "cnpg-cluster",
                        "targetRevision": "0.1.0",
                        "helm": {"values": "cluster:\n  instances: 1\n"},
                    }
                },
                "status": {
                    "sync": {"status": "Synced"},
                    "health": {"status": "Healthy"},
                },
            }

            class _FakeCustomObjectsApi:
                def __init__(self, _client):
                    pass

                def get_namespaced_custom_object(self, **kwargs):
                    return live_app

            with (
                patch(
                    "citadel.platform_service.pgsql.service.PgSqlPlatformService.render_manifests",
                    new=AsyncMock(return_value=expected_manifest),
                ),
                patch(
                    "citadel.platform_service.pgsql.service.PgSqlPlatformService.kubeconfig",
                    new=AsyncMock(return_value=None),
                ),
                patch(
                    "citadel.platform_service.pgsql.service.PgSqlPlatformService._build_k8s_client",
                    return_value=object(),
                ),
                patch(
                    "citadel.mcp.server.k8s_client.CustomObjectsApi",
                    new=_FakeCustomObjectsApi,
                ),
            ):
                drift_resp = _mcp_rpc(
                    mcp_client,
                    "tools/call",
                    params={
                        "name": "inspect_platform_service_drift",
                        "arguments": {
                            "service_type": "pgsql",
                            "service_id": pg_id,
                            "project_id": project_id,
                        },
                    },
                    headers=ro_headers,
                )
            assert drift_resp.status_code == 200, drift_resp.text
            drift_result = drift_resp.json()["result"]
            assert not drift_result.get("isError", False), drift_result
            drift_data = json.loads(drift_result["content"][0]["text"])
            assert len(drift_data["applications"]) == 1
            app_info = drift_data["applications"][0]
            assert app_info["app_name"] == "mcp-pg"
            assert app_info["has_source_drift"] is True
            paths = {c["path"] for c in app_info["changes"]}
            assert "targetRevision" in paths
            assert "values.cluster.instances" in paths
            assert app_info["argo_status"]["sync_status"] == "Synced"

            # 3. poll_platform_service is blocked for read-only key and works for rw key
            ro_poll = _mcp_rpc(
                mcp_client,
                "tools/call",
                params={
                    "name": "poll_platform_service",
                    "arguments": {
                        "service_type": "pgsql",
                        "service_id": pg_id,
                        "project_id": project_id,
                    },
                },
                headers=ro_headers,
            )
            assert ro_poll.status_code == 200
            assert ro_poll.json()["result"].get("isError", False) is True

            with patch(
                "citadel.platform_service.pgsql.service.PgSqlPlatformService.poll_status",
                new=AsyncMock(return_value=None),
            ) as mock_poll:
                rw_poll = _mcp_rpc(
                    mcp_client,
                    "tools/call",
                    params={
                        "name": "poll_platform_service",
                        "arguments": {
                            "service_type": "pgsql",
                            "service_id": pg_id,
                            "project_id": project_id,
                        },
                    },
                    headers=rw_headers,
                )
            assert rw_poll.status_code == 200, rw_poll.text
            assert not rw_poll.json()["result"].get("isError", False)
            mock_poll.assert_awaited_once()
    finally:
        settings.enable_auth = old_auth
