# 0017. Separate Apache Doris and Apache Doris (Disaggregated) Platform Services

## Status

Accepted

## Context

Citadel previously modeled both coupled Apache Doris (`FE + BE`, `DorisCluster` CR) and compute-storage decoupled Apache Doris (`FE + MetaService + Compute Group + FoundationDB + S3 Storage Vault`, `DorisDisaggregatedCluster` CR) inside a single `doris` platform service controlled by `deployment_mode`.

That unified model created accumulating complexity and operational risk:

- Form schemas, fieldsets, templates, pollers, and service logic had to branch on `deployment_mode`, carrying 25+ nullable decoupled/backup columns on `dxc_doris_platform` that did not apply to coupled clusters.
- Coupled and disaggregated Doris have fundamentally different backup and disaster recovery models:
  - Coupled Doris supports native SQL `BACKUP SNAPSHOT` / `RESTORE SNAPSHOT` against S3 repositories (planned as a follow-up phase).
  - Disaggregated Doris relies on FoundationDB + S3 + local FE BDBJE (`doris-meta`). Experimentation with out-of-band FE metadata backup and restore (`doris_dr_tasks.py`, `fe_backup_scripts.py`, `dr_helpers.py`) hit upstream `doris-operator` reconciliation constraints (including operator-managed `cluster_id` mismatch during recovery), making the custom backup/restore workflow brittle and unmaintainable.

## Decision

1. **Split into two independent platform services**:
   - **`doris`** (`/platform/doris`, label **Apache Doris**, tables `dxc_doris_platform` and `dxc_doris_platform_state`): coupled FE + BE clusters only.
   - **`doris_disaggregated`** (`/platform/doris-disaggregated`, label **Apache Doris (Disaggregated)**, tables `dxc_doris_disaggregated_platform` and `dxc_doris_disaggregated_platform_state`): decoupled FE + MetaService + Compute Group clusters backed by FoundationDB and S3 Storage Vault.
2. **Retain in-place FoundationDB failover primitives for `doris_disaggregated`**:
   - Keep `charts/doris-disaggregated`, `cloud_instance_id` tracking, manual `POST /api/v1/platform/doris-disaggregated/{id}/_switch-fdb`, FoundationDB DR Promote auto-repointing (`repoint_dependent_doris`), and Celery worker `--pool=prefork` concurrency.
3. **Remove disaggregated FE metadata backup and DR restore code**:
   - Delete `doris_dr_tasks.py`, `fe_backup_scripts.py`, `dr_helpers.py`, the FE backup ConfigMap/RBAC/CronJob templates, and `BackupsTab.jsx` until upstream Apache Doris provides a native backup and restore mechanism for disaggregated mode.
4. **Share the single `doris` stack component**:
   - Both services continue referencing the `doris` stack entry (`charts.main` for `doris`, `charts.disaggregated` for `doris_disaggregated`, and shared `images.fe`, `images.be`, `images.ms`).
5. **Migrate existing records forward via Alembic (`z9g5a6b7c8d9`)**:
   - Move existing `deployment_mode = 'decoupled'` rows (and their state rows, stripping legacy `dr_state`) into `dxc_doris_disaggregated_platform*`, remap `dxc_dependency_tracker`, `platform_version`, `dxc_name_tracker`, `dxc_superset_platform` (`doris_ids` -> `doris_disaggregated_ids`), and `dxc_data_platform` (`services`/`deploy_state`), then drop the legacy decoupled and FE-backup/DR columns from `dxc_doris_platform`.
6. **Separate backup/restore roadmaps**:
   - Native Doris SQL `BACKUP`/`RESTORE` will be implemented on coupled `doris` in a follow-up phase.

## Consequences

- **Positive**:
  - Clean separation of models, forms, templates, pollers, and UI views without `deployment_mode` branching.
  - Eliminates fragile custom FE BDBJE patching and recovery orchestration for disaggregated deployments.
  - Clear operator expectations: in-place FoundationDB failover works for disaggregated Doris, while full-cluster backup/restore is intentionally omitted until upstream support exists.
- **Trade-offs**:
  - Existing deployments must run `alembic upgrade head` (revision `z9g5a6b7c8d9`, squashed release migration) to migrate decoupled Doris records and add `doris_disaggregated_ids` to `dxc_superset_platform`.
  - Superset, Blueprints, Data Platforms, and Fleet Overview now track `doris` and `doris_disaggregated` as distinct service keys.

<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->
