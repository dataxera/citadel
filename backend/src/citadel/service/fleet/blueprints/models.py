# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any, Literal
from pydantic import BaseModel, Field


class BlueprintStep(BaseModel):
    """Declarative definition for a single service step inside a deployment blueprint."""

    step_key: str
    service_key: str
    label: str
    name_suffix: str
    title_suffix: str
    route_prefix: str
    presets: dict[Literal["dev", "standard"], dict[str, Any]] = Field(
        default_factory=dict
    )
    fk_wiring: dict[str, str | list[str]] = Field(default_factory=dict)


class BlueprintResourceEstimate(BaseModel):
    """Summary of estimated CPU, RAM, and replicas for a preset."""

    cpu: str
    ram: str
    summary: str


class BlueprintDefinition(BaseModel):
    """Declarative starter data platform blueprint."""

    id: str
    title: str
    description: str
    category: str
    recommended: bool = False
    requires_s3_storage: bool = False
    requires_git_repo: bool = False
    estimated_resources: dict[Literal["dev", "standard"], BlueprintResourceEstimate]
    steps: list[BlueprintStep]
