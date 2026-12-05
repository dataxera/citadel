# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    "endpoint,field,initial_size,larger_size,smaller_size",
    [
        ("/api/v1/platform/pgsql", "storage_size", "10Gi", "20Gi", "5Gi"),
        ("/api/v1/platform/pgsql", "storage_size", "1Gi", "2Gi", "512Mi"),
        ("/api/v1/platform/doris", "fe_storage_size", "10Gi", "20Gi", "5Gi"),
        ("/api/v1/platform/doris", "be_storage_size", "50Gi", "100Gi", "25Gi"),
        ("/api/v1/platform/kafka", "storage_size", "20Gi", "40Gi", "10Gi"),
        ("/api/v1/platform/nifi", "storage_size", "10Gi", "25Gi", "5Gi"),
    ],
)
def test_platform_storage_resize_validation(
    client: TestClient,
    test_project,
    endpoint: str,
    field: str,
    initial_size: str,
    larger_size: str,
    smaller_size: str,
):
    """Verify storage size fields are editable and can only be increased, not decreased."""
    headers = {"X-Project-Id": str(test_project["id"])}
    svc_slug = endpoint.rsplit("/", 1)[-1]
    name = f"resize-{svc_slug}-{field}".replace("_", "-")[:28]

    create_payload = {
        "name": name,
        "title": f"Resize {svc_slug}",
        "project_id": test_project["id"],
        field: initial_size,
    }
    resp = client.post(endpoint, json=create_payload, headers=headers)
    assert resp.status_code == 200, f"Create failed: {resp.text}"
    model_id = resp.json()["data"]["id"]
    assert resp.json()["data"][field] == initial_size

    # Unchanged size when updating another field must succeed
    resp = client.put(
        f"{endpoint}/{model_id}",
        json={"title": f"Resize {svc_slug} Updated", field: initial_size},
        headers=headers,
    )
    assert resp.status_code == 200, f"Unchanged update failed: {resp.text}"

    # Decreasing storage size must be rejected
    resp = client.put(
        f"{endpoint}/{model_id}",
        json={field: smaller_size},
        headers=headers,
    )
    assert resp.status_code == 422, f"Expected 422 for decrease, got {resp.status_code}: {resp.text}"
    assert "decrease" in resp.text.lower() or "cannot be decreased" in resp.text.lower()

    # Invalid storage size format must be rejected
    for invalid_size in ("invalid", "0Gi", "-5Gi"):
        resp = client.put(
            f"{endpoint}/{model_id}",
            json={field: invalid_size},
            headers=headers,
        )
        assert resp.status_code == 422, f"Expected 422 for '{invalid_size}', got {resp.status_code}: {resp.text}"

    # Increasing storage size must succeed
    resp = client.put(
        f"{endpoint}/{model_id}",
        json={field: larger_size},
        headers=headers,
    )
    assert resp.status_code == 200, f"Expected 200 for increase, got {resp.status_code}: {resp.text}"
    assert resp.json()["data"][field] == larger_size
