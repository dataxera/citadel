# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from fastapi.testclient import TestClient
import pytest

from citadel.service.data_platform.service import DataPlatformService
from citadel.service.k8s_cluster.service import K8sClusterService
from citadel.service.project.service import ProjectService


@pytest.mark.parametrize(
    "service_cls",
    [ProjectService, K8sClusterService, DataPlatformService],
    ids=lambda cls: cls.__name__,
)
def test_core_service_form_fieldsets_cover_all_fields(
    client: TestClient, service_cls: type
):
    """Verify core resource services define fieldsets covering all non-internal fields."""
    base_path = f"/api/v1{service_cls.service_path()}"
    for suffix in ("_create-form", "_edit-form"):
        resp = client.get(f"{base_path}/{suffix}")
        assert resp.status_code == 200
        data = resp.json()["data"]

        fieldsets = data["fieldsets"]
        assert len(fieldsets) >= 2, f"{service_cls.__name__} should define fieldsets"

        internal = set(data["internal_fields"])
        schema_fields = set(data["jsonschema"]["properties"].keys()) - internal
        assigned_fields = {f for fs in fieldsets for f in fs["fields"]}

        missing = schema_fields - assigned_fields
        assert not missing, (
            f"{service_cls.__name__} ({suffix}) has unassigned fields: {sorted(missing)}"
        )

        # Negative check: no fieldset should reference an unknown field
        all_schema_fields = set(data["jsonschema"]["properties"].keys())
        unknown = assigned_fields - all_schema_fields
        assert not unknown, (
            f"{service_cls.__name__} ({suffix}) references unknown fields: {sorted(unknown)}"
        )
