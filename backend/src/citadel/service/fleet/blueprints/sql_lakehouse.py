# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .models import BlueprintDefinition, BlueprintResourceEstimate, BlueprintStep

SQL_LAKEHOUSE = BlueprintDefinition(
    id="sql-lakehouse",
    title="SQL Lakehouse",
    description="Full open-source lakehouse platform: dedicated PostgreSQL DBs for Hive Metastore and Superset, Trino SQL engine, and Apache Superset BI.",
    category="Lakehouse",
    recommended=False,
    requires_s3_storage=True,
    estimated_resources={
        "dev": BlueprintResourceEstimate(
            cpu="2.75–11 vCPU",
            ram="9–18 GiB",
            summary="5 services (dedicated PG 10Gi each, HMS, Trino coord+1 worker, Superset 2 pods)",
        ),
        "standard": BlueprintResourceEstimate(
            cpu="9–32 vCPU",
            ram="26–52 GiB",
            summary="5 services (HA PostgreSQLs 120Gi total, 2x HMS, Trino coord+2 workers, Superset 2 pods)",
        ),
    },
    steps=[
        BlueprintStep(
            step_key="pgsql_hms",
            service_key="pgsql",
            label="HMS PostgreSQL",
            name_suffix="-hms-pg",
            title_suffix="HMS PostgreSQL",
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
            step_key="hms",
            service_key="hive_metastore",
            label="Hive Metastore",
            name_suffix="-hms",
            title_suffix="Hive Metastore",
            route_prefix="/platform/hive-metastore",
            presets={
                "dev": {
                    "replica_count": 1,
                    "iceberg_enabled": True,
                    "cpu_request": 0.25,
                    "cpu_limit": 1.0,
                    "mem_request": 1.0,
                    "mem_limit": 2.0,
                },
                "standard": {
                    "replica_count": 2,
                    "iceberg_enabled": True,
                    "cpu_request": 0.5,
                    "cpu_limit": 2.0,
                    "mem_request": 2.0,
                    "mem_limit": 4.0,
                },
            },
            fk_wiring={"database_id": "pgsql_hms"},
        ),
        BlueprintStep(
            step_key="trino",
            service_key="trino",
            label="Trino Cluster",
            name_suffix="-trino",
            title_suffix="Trino",
            route_prefix="/platform/trino",
            presets={
                "dev": {
                    "replica_count": 1,
                    "cpu_request": 0.5,
                    "cpu_limit": 2.0,
                    "mem_request": 2.0,
                    "mem_limit": 4.0,
                },
                "standard": {
                    "replica_count": 2,
                    "cpu_request": 1.0,
                    "cpu_limit": 4.0,
                    "mem_request": 4.0,
                    "mem_limit": 8.0,
                },
            },
            fk_wiring={"hms_ids": ["hms"]},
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
                "trino_ids": ["trino"],
            },
        ),
    ],
)
