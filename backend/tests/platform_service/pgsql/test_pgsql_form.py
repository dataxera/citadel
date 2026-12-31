# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from fastapi.testclient import TestClient


def test_pgsql_form_fieldsets(client: TestClient):
    """Verify PostgreSQL _create-form and _edit-form expose grouped fieldsets."""
    for endpoint in (
        "/api/v1/platform/pgsql/_create-form",
        "/api/v1/platform/pgsql/_edit-form",
    ):
        resp = client.get(endpoint)
        assert resp.status_code == 200
        data = resp.json()["data"]

        fieldsets = data["fieldsets"]
        assert [fs["id"] for fs in fieldsets] == [
            "general",
            "resources",
            "storage",
            "backup",
            "networking",
            "replication",
        ]

        by_id = {fs["id"]: fs for fs in fieldsets}
        assert set(["project_id", "name", "title", "description"]).issubset(
            set(by_id["general"]["fields"])
        )
        assert set(
            [
                "instances",
                "cpu_request",
                "cpu_limit",
                "mem_request",
                "mem_limit",
                "cluster_role",
                "deployment_method",
            ]
        ).issubset(set(by_id["resources"]["fields"]))
        assert "storage_size" in by_id["storage"]["fields"]
        assert by_id["backup"]["fields"] == ["backup_repository_id"]
        assert set(
            [
                "pgbouncer_pool_mode",
                "pgbouncer_pool_size",
            ]
        ).issubset(set(by_id["networking"]["fields"]))
        assert "enable_loadbalancer" not in by_id["networking"]["fields"]

        # Every non-internal schema property should be assigned to at least one fieldset
        internal = set(data["internal_fields"])
        schema_fields = set(data["jsonschema"]["properties"].keys()) - internal
        assigned_fields = {f for fs in fieldsets for f in fs["fields"]}
        assert schema_fields.issubset(assigned_fields)

        # Verify backup repository link widget configuration
        widgets = data["widgets"]
        assert widgets["backup_repository_id"]["label"] == "Backup Repository"
        assert widgets["backup_repository_id"]["fieldset"] == "backup"
