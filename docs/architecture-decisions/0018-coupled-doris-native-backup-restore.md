# 0018. Native SQL Backup and Restore for Coupled Apache Doris

## Status

Accepted

## Context

Following ADR 0017 (separating coupled `doris` from decoupled `doris_disaggregated`), coupled Apache Doris clusters (`FE + BE`, `DorisCluster` CR) needed a maintainable, upstream-supported backup and restore workflow that works both for scheduled operations and for full-cluster disaster recovery across environments.

Apache Doris natively supports asynchronous `BACKUP SNAPSHOT` and `RESTORE SNAPSHOT` commands backed by S3-compatible object storage repositories (`CREATE [READ ONLY] REPOSITORY ... WITH S3`). Unlike the removed disaggregated FE BDBJE patching workflow, native SQL snapshots work directly through the Doris FE MySQL protocol without touching internal `doris-meta` directories or operator-managed `cluster_id` values.

## Decision

1. **In-Cluster Scheduled & On-Demand Backups (Zero RBAC)**:
   - Store backup configuration directly on `DorisPlatform` (`enable_backup`, `s3_storage_id`, `backup_destination`, `backup_schedule`, `backup_retention_count`, `backup_databases`, internal `restored_from_id`) — consolidated in squashed Alembic release migration `z9g5a6b7c8d9`.
   - Render a self-contained pure-Python-3-stdlib backup runner (`doris_backup.py`) in `{name}-backup-scripts` ConfigMap, credentials in `{name}-backup-secret`, and an optional `batch/v1` `CronJob` (`{name}-backup`, `concurrencyPolicy: Forbid`) using the cluster's FE image (`mysql` client + Python 3). No Kubernetes `ServiceAccount` or `Role` is required.
   - Each run ensures the S3 repository exists, iterates user databases (excluding `information_schema`, `__internal_schema`, and `mysql`; optionally filtered by `backup_databases`), runs `BACKUP SNAPSHOT`, polls `SHOW BACKUP`, records `SHOW SNAPSHOT` timestamps, uploads a manifest JSON to `_citadel_doris_backups/{cluster_name}/{backup_id}.json`, and prunes older snapshots when retention is exceeded on successful runs.
   - Delete operations remove Doris snapshot S3 prefixes (`__palo_repository_{repo}/__ss_{snap}/`) and the Citadel manifest after strict prefix-boundary checks (since Doris SQL `DROP REPOSITORY` does not delete remote S3 files).
2. **Crash-Resilient Multi-Target Restore Workflow (`doris_backup_tasks.py`)**:
   - Support two restore targets via `POST /api/v1/platform/doris/{id}/_restore`:
     - `same_cluster`: reuses the writable backup repository.
     - `existing_cluster`: attaches a temporary `READ ONLY` repository and drops it after verification.
     - *(Amended 2026-12-22: `new_cluster` restore provisioning was removed because `doris-operator` exhibited a missed-requeue race condition leaving newly restore-provisioned clusters with `beStatus: initializing` and no BE StatefulSet; users should provision a target Doris cluster normally and restore into it with `existing_cluster`.)*
   - Default `replication_num` to `min(3, target.be_replicas)` unless explicitly overridden.
   - Optional DR S3 override (`override_s3_storage_id`, `override_backup_destination`) lets restores read from externally replicated S3 buckets.
   - Persist step progress in `DorisPlatformState.extra_data["restore_state"]` and `BackgroundTaskRun`, protected by Redis heartbeat locks, `acks_late=True`, periodic Beat watchdog (`recover_stuck_doris_restore_tasks`), FastAPI startup hook, Celery `worker_ready` hook, and `POST /_restore-resume`.
3. **Security Controls**:
   - Strictly validate all Doris SQL identifiers, snapshot names, timestamps, and backup IDs against allow-list regexes and reject path traversal (`..`, `/`, `\`).
   - Pass credentials exclusively via Kubernetes Secrets, stdin JSON + `MYSQL_PWD`, and `shell=False` subprocess execution (never in argv, shell strings, or logs).
   - Enforce project-scoped RBAC checks on all custom views and cross-project restore targets.

## Consequences

- **Positive**:
  - Uses Apache Doris's native, upstream-supported backup/restore engine with no brittle BDBJE manipulation.
  - Scheduled backups continue running autonomously via Kubernetes `CronJob` even if Citadel is offline, and backup listings still read S3 manifests if the Kubernetes cluster is unreachable.
  - Supports granular per-database restore onto the same or an existing active cluster with crash recovery.
- **Trade-offs**:
  - Backup snapshots are per-database logical/tablet snapshots rather than instant block-level snapshots of the whole cluster.
  - Restoring into a separate cluster requires deploying that target Doris cluster first and then selecting `existing_cluster`.

<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->
