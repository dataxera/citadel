# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .models import BlueprintDefinition, BlueprintResourceEstimate, BlueprintStep

STREAMING_STARTER = BlueprintDefinition(
    id="streaming-starter",
    title="Real-Time Streaming Starter",
    description="Event-driven ingestion and streaming backbone combining Apache Kafka and Apache NiFi.",
    category="Streaming",
    recommended=False,
    estimated_resources={
        "dev": BlueprintResourceEstimate(
            cpu="0.75–3 vCPU",
            ram="2–4 GiB",
            summary="Kafka (1 broker) + NiFi (1 node)",
        ),
        "standard": BlueprintResourceEstimate(
            cpu="2–7 vCPU",
            ram="5–10 GiB",
            summary="Kafka (3 brokers) + NiFi (2 nodes)",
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
                    "storage_size": "10Gi",
                    "cpu_request": 0.25,
                    "cpu_limit": 1.0,
                    "mem_request": 1.0,
                    "mem_limit": 2.0,
                },
                "standard": {
                    "replica_count": 3,
                    "storage_size": "20Gi",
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
                    "storage_size": "10Gi",
                    "cpu_request": 0.5,
                    "cpu_limit": 2.0,
                    "mem_request": 1.0,
                    "mem_limit": 2.0,
                },
                "standard": {
                    "replica_count": 2,
                    "storage_size": "20Gi",
                },
            },
            fk_wiring={},
        ),
    ],
)
