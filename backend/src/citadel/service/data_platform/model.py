# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any
from sqlalchemy_utils import JSONType
from sqlmodel import Field
from citadel.fw.model import NamedBase, ts_now


def build_initial_deploy_state(services: list[dict[str, Any]]) -> dict[str, Any]:
    """Build the initial persisted deploy_state dictionary for a DataPlatform."""
    now_iso = ts_now().isoformat()
    steps: dict[str, dict[str, Any]] = {}
    for entry in services or []:
        step_key = entry.get("step_key") or entry.get("name")
        steps[step_key] = {
            "status": "pending",
            "label": entry.get("label") or entry.get("title") or step_key,
            "message": "Queued for deployment",
            "updated_at": now_iso,
            "attempts": 0,
        }
    return {
        "status": "in_progress",
        "started_at": now_iso,
        "updated_at": now_iso,
        "completed_at": None,
        "current_step": None,
        "message": "Queued for sequential deployment",
        "steps": steps,
    }


class DataPlatform(NamedBase, table=True):
    """Logical grouping representing a deployed data platform blueprint."""

    __tablename__ = "dxc_data_platform"

    project_id: int = Field(foreign_key="dxc_project.id", index=True)
    blueprint_id: str
    size_preset: str = Field(default="dev")
    description: str = Field(default="")
    services: list[dict[str, Any]] = Field(default_factory=list, sa_type=JSONType())
    deploy_state: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())
