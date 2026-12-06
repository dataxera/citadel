# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .models import BlueprintDefinition, BlueprintResourceEstimate, BlueprintStep

DATA_ENGINEERING_STARTER = BlueprintDefinition(
    id="data-engineering-starter",
    title="Data Engineering Stack",
    description="End-to-end batch ELT and analytics stack combining Apache Airflow, Apache Doris, Apache Superset, and dedicated PostgreSQL metadata databases.",
    category="Data Engineering",
    recommended=True,
    requires_git_repo=True,
    estimated_resources={
        "dev": BlueprintResourceEstimate(
            cpu="2.5–10 vCPU",
            ram="6–12 GiB",
            summary="Airflow + Doris (1 FE + 1 BE) + Superset + dedicated PostgreSQLs",
        ),
        "standard": BlueprintResourceEstimate(
            cpu="5–22 vCPU",
            ram="18–38 GiB",
            summary="Scaled Airflow + Doris (3 FE + 3 BE) + Superset + HA PostgreSQLs",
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
        BlueprintStep(
            step_key="doris",
            service_key="doris",
            label="Apache Doris",
            name_suffix="-doris",
            title_suffix="Apache Doris",
            route_prefix="/platform/doris",
            presets={
                "dev": {
                    "fe_replicas": 1,
                    "be_replicas": 1,
                    "fe_storage_size": "5Gi",
                    "be_storage_size": "20Gi",
                    "fe_cpu_request": 0.5,
                    "fe_cpu_limit": 2.0,
                    "fe_mem_request": 1.0,
                    "fe_mem_limit": 2.0,
                    "be_cpu_request": 0.5,
                    "be_cpu_limit": 2.0,
                    "be_mem_request": 1.0,
                    "be_mem_limit": 2.0,
                },
                "standard": {
                    "fe_replicas": 3,
                    "be_replicas": 3,
                    "fe_storage_size": "10Gi",
                    "be_storage_size": "50Gi",
                },
            },
            fk_wiring={},
        ),
        BlueprintStep(
            step_key="pgsql_superset",
            service_key="pgsql",
            label="Superset PostgreSQL",
            name_suffix="-superset-pg",
            title_suffix="Superset PostgreSQL",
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
                    "storage_size": "10Gi",
                },
            },
            fk_wiring={},
        ),
        BlueprintStep(
            step_key="superset",
            service_key="superset",
            label="Apache Superset",
            name_suffix="-superset",
            title_suffix="Superset",
            route_prefix="/platform/superset",
            presets={
                "dev": {
                    "sqllab_enabled": True,
                    "cpu_request": 0.5,
                    "cpu_limit": 2.0,
                    "mem_request": 1.0,
                    "mem_limit": 2.0,
                },
                "standard": {
                    "sqllab_enabled": True,
                },
            },
            fk_wiring={
                "platform_pgsql_id": "pgsql_superset",
                "doris_ids": ["doris"],
            },
        ),
    ],
)
