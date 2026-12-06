# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .models import BlueprintDefinition, BlueprintResourceEstimate, BlueprintStep

BATCH_WORKFLOW_STARTER = BlueprintDefinition(
    id="batch-workflow-starter",
    title="Batch Workflow Orchestration",
    description="Managed Apache Airflow paired with a dedicated CloudNativePG PostgreSQL metadata database for scheduling and orchestrating batch pipelines.",
    category="Orchestration",
    recommended=False,
    estimated_resources={
        "dev": BlueprintResourceEstimate(
            cpu="0.75–3 vCPU",
            ram="2.5–5 GiB",
            summary="Dedicated PostgreSQL (1 instance) + Apache Airflow",
        ),
        "standard": BlueprintResourceEstimate(
            cpu="1.5–6 vCPU",
            ram="5–10 GiB",
            summary="HA PostgreSQL (3 instances) + scaled Apache Airflow",
        ),
    },
    steps=[
        BlueprintStep(
            step_key="pgsql_airflow",
            service_key="pgsql",
            label="Airflow PostgreSQL",
            name_suffix="-airflow-pg",
            title_suffix="Airflow PostgreSQL",
            route_prefix="/platform/pgsql",
            presets={
                "dev": {
                    "instances": 1,
                    "storage_size": "5Gi",
                    "cpu_request": 0.25,
                    "cpu_limit": 1.0,
                    "mem_request": 0.5,
                    "mem_limit": 1.0,
                },
                "standard": {
                    "instances": 3,
                    "storage_size": "20Gi",
                    "cpu_request": 0.5,
                    "cpu_limit": 2.0,
                    "mem_request": 1.0,
                    "mem_limit": 2.0,
                },
            },
            fk_wiring={},
        ),
        BlueprintStep(
            step_key="airflow",
            service_key="airflow",
            label="Apache Airflow",
            name_suffix="-airflow",
            title_suffix="Airflow",
            route_prefix="/platform/airflow",
            presets={
                "dev": {
                    "cpu_request": 0.5,
                    "cpu_limit": 2.0,
                    "mem_request": 2.0,
                    "mem_limit": 4.0,
                },
                "standard": {
                    "cpu_request": 1.0,
                    "cpu_limit": 4.0,
                    "mem_request": 4.0,
                    "mem_limit": 8.0,
                },
            },
            fk_wiring={"platform_pgsql_id": "pgsql_airflow"},
        ),
    ],
)
