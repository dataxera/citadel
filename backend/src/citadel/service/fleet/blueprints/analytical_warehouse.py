# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .models import BlueprintDefinition, BlueprintResourceEstimate, BlueprintStep

ANALYTICAL_WAREHOUSE = BlueprintDefinition(
    id="analytical-warehouse",
    title="Analytical Data Warehouse",
    description="High-concurrency MPP analytical data warehouse with Apache Doris, PostgreSQL, and Apache Superset dashboards.",
    category="Data Warehouse",
    recommended=False,
    estimated_resources={
        "dev": BlueprintResourceEstimate(
            cpu="2.75–9 vCPU",
            ram="7.5–15 GiB",
            summary="Doris (1 FE + 1 BE), PostgreSQL & Superset (50Gi total)",
        ),
        "standard": BlueprintResourceEstimate(
            cpu="12.5–28 vCPU",
            ram="25–50 GiB",
            summary="Doris (3 FE + 3 BE), HA PostgreSQL & Superset (720Gi total)",
        ),
    },
    steps=[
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
                    "fe_storage_size": "10Gi",
                    "be_storage_size": "30Gi",
                    "fe_cpu_request": 0.5,
                    "fe_cpu_limit": 2.0,
                    "fe_mem_request": 2.0,
                    "fe_mem_limit": 4.0,
                    "be_cpu_request": 1.0,
                    "be_cpu_limit": 2.0,
                    "be_mem_request": 2.0,
                    "be_mem_limit": 4.0,
                },
                "standard": {
                    "fe_replicas": 3,
                    "be_replicas": 3,
                    "fe_storage_size": "20Gi",
                    "be_storage_size": "200Gi",
                    "fe_cpu_request": 1.0,
                    "fe_cpu_limit": 2.0,
                    "fe_mem_request": 2.0,
                    "fe_mem_limit": 4.0,
                    "be_cpu_request": 2.0,
                    "be_cpu_limit": 4.0,
                    "be_mem_request": 4.0,
                    "be_mem_limit": 8.0,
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
                    "storage_size": "10Gi",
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
                    "mem_request": 1.5,
                    "mem_limit": 3.0,
                },
                "standard": {
                    "sqllab_enabled": True,
                    "cpu_request": 1.0,
                    "cpu_limit": 2.0,
                    "mem_request": 2.0,
                    "mem_limit": 4.0,
                },
            },
            fk_wiring={
                "platform_pgsql_id": "pgsql_superset",
                "doris_ids": ["doris"],
            },
        ),
    ],
)
