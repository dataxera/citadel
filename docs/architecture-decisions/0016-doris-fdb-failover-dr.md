# 0016. Apache Doris and FoundationDB Failover & Disaster Recovery

## Status

Partially Superseded by [0017. Separate Apache Doris and Apache Doris (Disaggregated) Platform Services](0017-separate-doris-and-doris-disaggregated-services.md) (Phase 1 in-place FDB failover retained on `doris_disaggregated`; Phase 2 custom FE metadata backup & DR restore removed)

## Context

In Apache Doris 4.1.5 compute-storage decoupled (`deploy_mode=cloud`) mode, cluster state is split across three layers:

1. **Object Storage (S3)**: Tablet rowset and segment files (durability and cross-region replication handled externally).
2. **FoundationDB (via MetaService)**: Instance registry (`instance/<cloud_instance_id>`), storage vaults, tablet/rowset metadata, load transactions (`txn`), partition visible versions (`version`), `stats`, and the `recycle` queue. Keys are namespaced by the Doris `cloud_instance_id` (derived from `cluster_id` on initial boot when `cloud_unique_id` is unset).
3. **Frontend (FE) Local BDBJE (`doris-meta` PVC)**: Databases, tables, schemas, partitions, views, users, privileges, FE checkpoints (`image/`), and edit logs (`bdb/*.jdb`).

Because of this split, failing over FoundationDB and provisioning a brand-new Doris deployment pointing at the promoted FoundationDB loses all pre-failover databases, tables, and rows:

- The new FE StatefulSet starts with an empty `doris-meta` PVC containing no catalog metadata.
- `doris-operator` generates a new random `CLUSTER_ID` for each `DorisDisaggregatedCluster` CR, so the new cluster reads/writes a completely new `instance/<new_id>` keyspace inside FoundationDB instead of the original replicated instance.
- In addition, the upstream `https://charts.selectdb.com` `doris-disaggregated:25.8.0` Helm chart hardcodes ConfigMap names (`fe-configmap`, `ms-configmap`, `be-configmap`) without a cluster-name prefix, causing collisions when multiple decoupled Doris deployments share a namespace, overwriting FE JVM settings, and blocking clean decommission.

## Decision

Citadel adopts a **two-phase** failover and disaster recovery architecture for decoupled Apache Doris + FoundationDB:

```mermaid
flowchart TD
    subgraph Phase1["Phase 1: In-Place FDB Failover (FE PVCs Intact)"]
        P1A["Citadel doris-disaggregated chart (cluster-prefixed ConfigMaps)"] --> P1B["Track cloud_instance_id from Doris CR"]
        P1B --> P1C["FDB Promote (planned switch or unplanned abort)"]
        P1C --> P1D["Verify instance key & auto-repoint dependent Doris"]
        P1D --> P1E["Roll MetaService onto promoted FDB (same cluster_id & FE PVCs)"]
    end

    subgraph Phase2["Phase 2: Full Site DR (Backup & Restore / Cross-Cluster)"]
        P2A["K8s CronJob: sync_cloud_meta + export_meta to S3"] --> P2B["Promote DR FDB replica (unlocked primary)"]
        P2B --> P2C["Restore Doris from FE snapshot (optional separate DR Data/Backup S3)"]
        P2C --> P2D["Verify FDB instance key & seed fe-0 PVC from S3"]
        P2D --> P2E["Deploy recovery FE + MS, alter_cluster & rewrite Storage Vault if needed"]
        P2E --> P2F["Clear recovery annotation, scale FE/CG & verify cluster health"]
    end
```

### Phase 1 (Implemented)

1. **Citadel-Owned `charts/doris-disaggregated` Helm Chart**:
   - Maintained under `charts/doris-disaggregated/` and published to `ghcr.io/dataxera/citadel/charts` (released via `dxc-release doris-disaggregated`).
   - Uses cluster-prefixed ConfigMaps (`{name}-fe-config`, `{name}-ms-config`, `{name}-be-config`), eliminating multi-Doris namespace collisions and removing the standalone `fe-configmap` workaround and `ignoreDifferences` rule for Citadel-chart deployments.
   - Preserves compatibility with legacy `https://charts.selectdb.com` stacks (`citadel-0.2.0.yml`, `citadel-0.2.1.yml`) by keeping the fallback ConfigMap template conditional on `not is_citadel_disaggregated_chart`.
   - Exposes full `DorisDisaggregatedCluster` CRD support needed by both phases: `msSpec.fdb.address` (cross-cluster FDB), `feSpec.cloudUniqueId`, `feSpec.annotations`, `feSpec.envVars`, `feSpec.systemInitialization`, per-component `affinity`, FE JVM heap settings, and BE engine tunables.
   - Includes an explicit upstream maintenance checklist in `charts/doris-disaggregated/README.md` to keep the chart aligned with future Doris and `doris-operator` releases.
2. **Tier 1 In-Place FoundationDB Failover & Switchover**:
   - `DorisPoller` extracts `status.feStatus.clusterId` from `DorisDisaggregatedCluster` and persists it as `DorisPlatform.cloud_instance_id` (internal field, exposed via state).
   - FoundationDB provides `_parse_fdb_doris_instances()` and `check_doris_instance_exists()` to detect locked databases (`error 1038`) and verify that `instance/<cloud_instance_id>` exists before re-pointing.
   - FoundationDB DR promotion (`foundationdb_dr_tasks.py`) includes an idempotent `repoint_dependent_doris` step (enabled by default, toggleable via `repoint_dependents`) that verifies each dependent Doris instance key exists in the promoted FDB, calls `DorisPlatformService.switch_fdb(..., wait_ready=True)`, updates `DependencyTracker`, and records completed re-points in workflow context.
   - Manual `POST /api/v1/platform/doris/{id}/_switch-fdb` lets operators re-point an existing decoupled Doris cluster between healthy, unlocked FoundationDB clusters with pre-flight validation (plus explicit `force` override).
   - `GET /api/v1/platform/foundationdb/{id}/_doris-dependents` lists active decoupled Doris clusters depending on a primary or replica's source FDB so the Promote modal displays impacted clusters clearly.
   - `DorisPlatformService` validates that two active decoupled Doris clusters do not share the exact same normalized `(s3_storage_id, s3_location)` prefix.
   - Cross-cluster FDB references render `msSpec.fdb.address` using `_rewrite_connection_string_for_cross_cluster()`.

### Phase 2 (Superseded / Removed)

> **Note:** Phase 2 (`doris_dr_tasks.py`, `fe_backup_scripts.py`, `dr_helpers.py`, FE backup CronJob templates, and `BackupsTab.jsx`) was removed in ADR 0017 because upstream `doris-operator` reconciliation prevented maintainable out-of-band FE BDBJE restore and `cluster_id` alignment. Disaggregated Doris has been split into the standalone `doris_disaggregated` platform service (`/platform/doris-disaggregated`), retaining Phase 1 in-place FoundationDB failover (`_switch-fdb` and FDB DR promote auto-repointing) until upstream Doris provides native disaggregated backup and restore.

The original Phase 2 design is preserved below for historical context:

1. **Scheduled FE Metadata Backups via In-Cluster Kubernetes `CronJob`**:
   - Uses a namespace-scoped `ServiceAccount` / `Role` with `pods/exec` restricted to `{name}-fe-*` so backups continue even when Citadel is offline.
   - Calls Doris 4.1.5 `POST /rest/v2/manager/backup/sync_cloud_meta?allow_redirect=true` and `POST /rest/v2/manager/backup/export_meta?allow_redirect=true`.
   - Uploads `fe-meta.tar.gz` and `manifest.json` (`snapshot_id`, `cloud_instance_id`, `journal_id`, `committed_version`, `versionstamp`, `storage_vault_name`, `s3_location`, `compute_group_name`) to S3 with retention pruning.
2. **Backup-and-Restore DR (No Cold DR Standby Model)**:
   - Decoupled Doris does **not** model a cold DR standby (`is_dr_standby` / `dr_source_id` were explicitly removed) because Doris pods cannot run passively against a locked (`error 1038`) FoundationDB DR replica, FE BDBJE has no passive cross-cluster tailing, and dual live MetaServices against the same `cloud_instance_id` risk split-brain S3 recycling.
   - Instead, operators promote the FoundationDB DR replica first—or enable the optional `promote_fdb` flag in the Restore modal / `POST /api/v1/platform/doris/{id}/_restore` to promote the target FoundationDB DR replica (`repoint_dependents=False`) automatically before seeding Doris FE metadata. FE backups, DR restore, and restore run history (with Resume support) are managed directly in the Doris **Backups** tab (there is no separate Doris Disaster Recovery tab or `/_dr-status` endpoint).
   - Restore permits configuring a separate DR Data S3 (`s3_storage_id`, `s3_location`) and/or a separate DR Backup S3 (`fe_backup_s3_storage_id`, `fe_backup_destination`) because S3 bucket replication across sites is handled externally, and allows reusing the source primary's exact S3 prefix even if the unreachable primary is still marked `active=True`.
3. **Coordinated Restore Workflow (`doris_dr_tasks.py`)**:
   - Crash-resilient Celery workflow using `BackgroundTaskRun`, Redis heartbeat lock, and stuck-task recovery hooks:
     1. Fail fast if the target FoundationDB cluster is still a locked DR replica or missing `instance/<cloud_instance_id>`.
     2. Seed `fe-0`'s `doris-meta` PVC from S3 (using `restore_fe_*` / source cluster name), deploy recovery FE (`selectdb.com.doris/recovery: "true"` + pinned `cloud_unique_id = 1:<cloud_instance_id>:fe`) and MetaService, call `/MetaService/http/alter_cluster` to rewire the instance nodes, and rewrite the default Storage Vault in FoundationDB if the DR S3 endpoint/bucket differs.
     3. Wait for FE SQL readiness, clear the recovery annotation, re-enable FE backups if configured, scale FE and Compute Group replicas back to target counts, and verify frontends, backends, databases, and storage vaults.

## Consequences

- **Positive**:
  - Multiple decoupled Doris deployments can safely coexist in the same Kubernetes namespace with independent FE/MS/BE ConfigMaps and JVM settings.
  - Same-cluster (and cross-cluster) FoundationDB failovers preserve Doris databases, tables, rows, `cloud_instance_id`, and FE PVCs automatically with zero catalog loss.
  - Shared-prefix S3 collisions between independent active decoupled Doris clusters are prevented at create/update time.
  - Phase 2 has a verified chart and CRD foundation (`address`, `cloudUniqueId`, `annotations`, `systemInitialization`) ready for implementation.
- **Trade-offs / Operational Obligations**:
  - Citadel must maintain `charts/doris-disaggregated/` in sync with upstream `apache/doris-operator` CRD and config changes during future Doris/operator upgrades (documented in `charts/doris-disaggregated/README.md`).
  - Before deploying decoupled Doris on stack `0.3.0`, `charts/doris-disaggregated` (`0.1.0`) must be released to GHCR and stacks re-imported (`dxc stack import`).

<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->
