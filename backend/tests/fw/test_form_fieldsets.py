# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any
from fastapi.testclient import TestClient
from sqlmodel import Field

from citadel.fw.model import NamedBase
from citadel.fw.service import Service


class DefaultFieldsetModel(NamedBase):
    """Mock model without custom fieldsets."""

    setting_a: str = Field(default="a")


class DefaultFieldsetService(Service[DefaultFieldsetModel]):
    """Mock service without fieldsets override."""

    @classmethod
    def model_class(cls) -> type[DefaultFieldsetModel]:
        return DefaultFieldsetModel


class TabbedFieldsetModel(NamedBase):
    """Mock model with multiple fieldsets."""

    cpu: int = Field(default=1)
    memory: int = Field(default=2)
    disk_size: str = Field(default="10Gi")
    backup_enabled: bool = Field(default=False)


class TabbedFieldsetService(Service[TabbedFieldsetModel]):
    """Mock service defining fieldsets via both fieldsets() and widgets()."""

    @classmethod
    def model_class(cls) -> type[TabbedFieldsetModel]:
        return TabbedFieldsetModel

    @classmethod
    def fieldsets(cls) -> list[dict[str, Any]]:
        return [
            {
                "id": "storage",
                "label": "Storage",
                "order": 2,
                "fields": ["disk_size"],
            },
            {
                "id": "general",
                "label": "General",
                "description": "Basic resource identity",
                "order": 0,
                "fields": ["name", "title", "description"],
            },
            {
                "id": "resources",
                "label": "Resources",
                "order": 1,
                "fields": ["cpu"],
            },
            {
                "id": "backup",
                "label": "Backup",
                "order": 3,
            },
        ]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        return {
            "cpu": {"order": 10, "fieldset": "resources"},
            "memory": {"order": 11, "fieldset": "resources"},
            "disk_size": {"order": 20, "fieldset": "storage"},
            "backup_enabled": {"order": 30, "fieldset": "backup"},
        }


def test_default_fieldsets_empty():
    """Services without fieldsets() return an empty list."""
    assert DefaultFieldsetService.fieldsets() == []
    assert DefaultFieldsetService.get_fieldsets() == []


def test_get_fieldsets_merges_and_sorts():
    """get_fieldsets() sorts by order, merges widget fieldset assignments, and deduplicates."""
    fieldsets = TabbedFieldsetService.get_fieldsets()
    assert [fs["id"] for fs in fieldsets] == [
        "general",
        "resources",
        "storage",
        "backup",
    ]
    assert fieldsets[0]["description"] == "Basic resource identity"
    assert fieldsets[0]["fields"] == ["name", "title", "description"]

    # 'cpu' from fieldsets() and 'memory' from widgets() without duplicates
    assert fieldsets[1]["fields"] == ["cpu", "memory"]

    # 'disk_size' specified in both should appear only once
    assert fieldsets[2]["fields"] == ["disk_size"]

    # 'backup_enabled' inferred from widgets()
    assert fieldsets[3]["fields"] == ["backup_enabled"]


def test_form_endpoints_include_fieldsets(client: TestClient):
    """_create-form and _edit-form endpoints expose the fieldsets key."""
    create_resp = client.get("/api/v1/projects/_create-form")
    assert create_resp.status_code == 200
    fieldsets = create_resp.json()["data"]["fieldsets"]
    assert [fs["id"] for fs in fieldsets] == ["general", "infrastructure", "integrations"]

    edit_resp = client.get("/api/v1/projects/_edit-form")
    assert edit_resp.status_code == 200
    edit_fieldsets = edit_resp.json()["data"]["fieldsets"]
    assert [fs["id"] for fs in edit_fieldsets] == ["general", "infrastructure", "integrations"]

    s3_resp = client.get("/api/v1/s3_storages/_create-form")
    assert s3_resp.status_code == 200
    assert s3_resp.json()["data"]["fieldsets"] == []
