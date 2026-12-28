# 0020. Apache Kafka Disaster Recovery via Strimzi MirrorMaker 2

Date: 2026-12-28

## Status

Accepted

## Context

Citadel manages Apache Kafka clusters using the Strimzi Kafka Operator (`0.50.1`, Kafka `4.0.0`). Users need Disaster Recovery (DR) replication between Kafka clusters—either within the same Kubernetes cluster or across separate clusters connected via Cilium ClusterMesh—with automated failover, live lag visibility, and optional reverse replication, consistent with the PostgreSQL DR experience.

Unlike PostgreSQL (which exposes a single primary endpoint over TCP `5432`), Kafka clients first connect to a bootstrap server and then communicate directly with individual broker advertised addresses.

## Decision

1. **Replication Engine**: Use Strimzi's native `KafkaMirrorMaker2` (`kafka.strimzi.io/v1`) CR deployed alongside the DR replica Kafka cluster via the `kafka` Helm chart.
2. **Topic Naming Policy**: Default to active-passive replication using `IdentityReplicationPolicy` (preserving identical topic names and syncing consumer group offsets for seamless client failover), while allowing `DefaultReplicationPolicy` (source-prefixed topics) when explicitly selected.
3. **Cross-Cluster Networking**: Add a dedicated Strimzi `type: cluster-ip` replication listener (`repl`, port `9095`, TLS-encrypted) to Kafka clusters. For cross-cluster replicas without an explicit external bootstrap override, render Cilium ClusterMesh global Services on the primary and matching shadow Services (`service.cilium.io/affinity: "remote"`) on the replica cluster for both the bootstrap Service and every broker ordinal (`0..N-1`).
4. **TLS Trust**: Fetch `ca.crt` from the source primary's `<source>-tls` cert-manager Secret and mount it in the replica namespace as `<name>-replica-source-ca` for MirrorMaker 2 server verification.
5. **Failover Orchestration**: Run promotion as a crash-resilient, Redis-locked Celery workflow (`kafka_dr_tasks.py`) persisted in `KafkaPlatformState.extra_data["dr_state"]` and synchronized to `BackgroundTaskRun` (`task_type="kafka_failover"`). Support automatic reverse-replication of the old source when reachable, with an opt-out toggle (`reconfigure_source_as_replica`).

## Consequences

- **Positive**: Seamless topic/offset cutover with `IdentityReplicationPolicy`; no external LoadBalancer required when Cilium ClusterMesh is available; resilient, resumable failover workflows consistent with PostgreSQL DR.
- **Negative / Trade-offs**: Scaling a primary cluster's broker count while cross-cluster DR replicas exist requires re-syncing replicas so new per-broker shadow Services are rendered. Mutual TLS (`KafkaUser`) on the `repl` listener is deferred to a future iteration.

---

<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->
