# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .models import BlueprintDefinition, BlueprintResourceEstimate, BlueprintStep

MANAGED_POSTGRESQL = BlueprintDefinition(
    id="managed-postgresql",
    title="Managed PostgreSQL",
    description="Deploy a managed CloudNativePG PostgreSQL cluster—ideal as your first database or metadata store.",
    category="Database",
    recommended=False,
    estimated_resources={
        "dev": BlueprintResourceEstimate(
            cpu="0.5–2 vCPU",
            ram="1–2 GiB",
            summary="1 PostgreSQL instance (10Gi storage)",
        ),
        "standard": BlueprintResourceEstimate(
            cpu="3–12 vCPU",
            ram="6–12 GiB",
            summary="3 PostgreSQL instances HA (50Gi per instance, 150Gi total)",
        ),
    },
    steps=[
        BlueprintStep(
            step_key="pgsql",
            service_key="pgsql",
            label="CloudNativePG",
            name_suffix="-pg",
            title_suffix="PostgreSQL",
            route_prefix="/platform/pgsql",
            presets={
                "dev": {
                    "instances": 1,
                    "storage_size": "10Gi",
                    "cpu_request": 0.5,
                    "cpu_limit": 2.0,
                    "mem_request": 1.0,
                    "mem_limit": 2.0,
                    "enable_loadbalancer": True,
                },
                "standard": {
                    "instances": 3,
                    "storage_size": "50Gi",
                    "cpu_request": 1.0,
                    "cpu_limit": 4.0,
                    "mem_request": 2.0,
                    "mem_limit": 4.0,
                    "enable_loadbalancer": True,
                },
            },
            fk_wiring={},
        ),
    ],
)
