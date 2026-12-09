# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .models import BlueprintDefinition, BlueprintResourceEstimate, BlueprintStep

REALTIME_STREAMING = BlueprintDefinition(
    id="realtime-streaming",
    title="Real-Time Streaming",
    description="Event-driven ingestion and streaming backbone combining Apache Kafka and Apache NiFi.",
    category="Streaming",
    recommended=False,
    estimated_resources={
        "dev": BlueprintResourceEstimate(
            cpu="0.75–3 vCPU",
            ram="4–8 GiB",
            summary="Kafka (1 broker, 20Gi) + NiFi (1 node, 20Gi)",
        ),
        "standard": BlueprintResourceEstimate(
            cpu="3.5–14 vCPU",
            ram="20–36 GiB",
            summary="Kafka (3 brokers, 300Gi) + NiFi (2 nodes, 200Gi)",
        ),
    },
    steps=[
        BlueprintStep(
            step_key="kafka",
            service_key="kafka",
            label="Apache Kafka",
            name_suffix="-kafka",
            title_suffix="Kafka",
            route_prefix="/platform/kafka",
            presets={
                "dev": {
                    "replica_count": 1,
                    "storage_size": "20Gi",
                    "cpu_request": 0.25,
                    "cpu_limit": 1.0,
                    "mem_request": 1.0,
                    "mem_limit": 2.0,
                },
                "standard": {
                    "replica_count": 3,
                    "storage_size": "100Gi",
                    "cpu_request": 0.5,
                    "cpu_limit": 2.0,
                    "mem_request": 2.0,
                    "mem_limit": 4.0,
                },
            },
            fk_wiring={},
        ),
        BlueprintStep(
            step_key="nifi",
            service_key="nifi",
            label="Apache NiFi",
            name_suffix="-nifi",
            title_suffix="NiFi",
            route_prefix="/platform/nifi",
            presets={
                "dev": {
                    "replica_count": 1,
                    "storage_size": "20Gi",
                    "cpu_request": 0.5,
                    "cpu_limit": 2.0,
                    "mem_request": 2.0,
                    "mem_limit": 4.0,
                },
                "standard": {
                    "replica_count": 2,
                    "storage_size": "100Gi",
                    "cpu_request": 1.0,
                    "cpu_limit": 4.0,
                    "mem_request": 4.0,
                    "mem_limit": 8.0,
                },
            },
            fk_wiring={},
        ),
    ],
)
