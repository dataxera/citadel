# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from fastapi.testclient import TestClient
import pytest

from citadel.platform_service.base import PlatformService


@pytest.mark.parametrize(
    "service_cls",
    PlatformService._registered_services,
    ids=lambda cls: cls.__name__,
)
def test_platform_service_form_fieldsets_cover_all_fields(
    client: TestClient, service_cls: type[PlatformService]
):
    """Verify every platform service defines fieldsets covering all non-internal fields."""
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
