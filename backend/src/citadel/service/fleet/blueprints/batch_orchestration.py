# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .models import BlueprintDefinition, BlueprintResourceEstimate, BlueprintStep

BATCH_ORCHESTRATION = BlueprintDefinition(
    id="batch-orchestration",
    title="Batch Workflow Orchestration",
    description="Managed Apache Airflow paired with a dedicated CloudNativePG PostgreSQL metadata database for scheduling and orchestrating batch pipelines.",
    category="Orchestration",
    recommended=False,
    requires_git_repo=True,
    estimated_resources={
        "dev": BlueprintResourceEstimate(
            cpu="1.75–7 vCPU",
            ram="6.5–13 GiB",
            summary="Dedicated PostgreSQL (1 instance, 10Gi) + Apache Airflow (3 pods)",
        ),
        "standard": BlueprintResourceEstimate(
            cpu="4.5–18 vCPU",
            ram="15–30 GiB",
            summary="HA PostgreSQL (3 instances, 150Gi total) + scaled Apache Airflow (3 pods)",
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
                    "storage_size": "10Gi",
                    "cpu_request": 0.25,
                    "cpu_limit": 1.0,
                    "mem_request": 0.5,
                    "mem_limit": 1.0,
                },
                "standard": {
                    "instances": 3,
                    "storage_size": "50Gi",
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
                    "web_replicas": 1,
                    "worker_replicas": 1,
                    "worker_storage_size": "10Gi",
                    "web_cpu_request": 0.5,
                    "web_cpu_limit": 2.0,
                    "web_mem_request": 2.0,
                    "web_mem_limit": 4.0,
                    "worker_cpu_request": 0.5,
                    "worker_cpu_limit": 2.0,
                    "worker_mem_request": 2.0,
                    "worker_mem_limit": 4.0,
                    "scheduler_cpu_request": 0.5,
                    "scheduler_cpu_limit": 2.0,
                    "scheduler_mem_request": 2.0,
                    "scheduler_mem_limit": 4.0,
                },
                "standard": {
                    "web_replicas": 2,
                    "worker_replicas": 2,
                    "worker_storage_size": "20Gi",
                    "web_cpu_request": 1.0,
                    "web_cpu_limit": 4.0,
                    "web_mem_request": 4.0,
                    "web_mem_limit": 8.0,
                    "worker_cpu_request": 1.0,
                    "worker_cpu_limit": 4.0,
                    "worker_mem_request": 4.0,
                    "worker_mem_limit": 8.0,
                    "scheduler_cpu_request": 1.0,
                    "scheduler_cpu_limit": 4.0,
                    "scheduler_mem_request": 4.0,
                    "scheduler_mem_limit": 8.0,
                },
            },
            fk_wiring={"platform_pgsql_id": "pgsql_airflow"},
        ),
    ],
)
