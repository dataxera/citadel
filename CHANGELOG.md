<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->

# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.5.1-alpha] - Unreleased

### Breaking Changes
- **Apache NiFi `nifi.sensitive.props.key` Auto-Generation**: Newly created Apache NiFi clusters now auto-generate a unique, Fernet-encrypted internal `sensitive_props_key` (`dxc_nifi_platform.sensitive_props_key`, hidden from UI forms and redacted in API responses) instead of using the legacy hardcoded `thisIsABadSensitiveKeyPassword` value.
  - Existing clusters with `sensitive_props_key = NULL` continue using the legacy fallback for backwards compatibility.
  - Flow backups capture the active `nifi.sensitive.props.key` from the pod's `nifi.properties`, and restores persist it encrypted onto the target cluster through ArgoCD. Manual flow exports/imports between two new NiFi clusters will no longer share the same encryption key unless restored through Citadel's NiFi backup service.

### Added
- **Project-Scoped WireGuard VPN over HTTPS/WSS (ADR 0022)**: Added per-project WireGuard VPN access tunneled over the cluster's single merged Envoy Gateway (`443/tcp`, zero extra UDP ports or LoadBalancers) with strict namespace + CoreDNS `NetworkPolicy` isolation and auto-allocated non-overlapping `/24` subnets per project.
  - Unprivileged userspace `wireguard-go` + `gVisor netstack` server (`citadel-wireguard`, runs with `readOnlyRootFilesystem: true`, `USER 65532:65532`, no `NET_ADMIN` / `iptables` / `ip_forward`) compatible with Cilium eBPF socket-LB, plus `wireguard.debug` flag (`CITADEL_VPN_DEBUG`) and zero-downtime peer disable/revoke hot reload.
  - Self-contained cross-platform `citadel-vpn` client (`up` embedded WireGuard TUN + split-DNS on Linux/macOS/Windows and rootless `proxy` SOCKS5/`-L` forwarding) distributed via compressed archives served directly from Citadel (`/downloads/`): `.tar.gz` for Linux/macOS and `.zip` bundling official signed `wintun.dll` for Windows.
  - New Project **VPN** tab with self-service peer creation (`project:view`, 30-day default TTL presets), admin management (`project:vpn_manage`), auto-sync on toggle, one-time YAML profile download with embedded project CA cert, and OS-specific setup tabs.
  - Independent `--release-probe-image`/`--probe-image-version` and `--release-wireguard-image`/`--wireguard-image-version` options in `dxc-releaser project-integrations`.

## [0.5.0] - 2026-12-23

### Breaking Changes
- **Cluster-Level FoundationDB Operator**: FoundationDB Operator (`fdb-operator`) is now deployed once per Kubernetes cluster as a Core Integration (watching all namespaces in Global Mode) instead of per-instance via `doris-foundationdb`. Clusters with existing `doris-foundationdb` deployments must decommission or migrate those deployments and clean up any orphaned CRDs from the older install before syncing the new cluster-level `fdb_operator` integration so two operators do not fight over the same `FoundationDBCluster` CR and conflicting-operator checks pass:
  ```bash
  # 1. Decommission existing doris-foundationdb services in Citadel (or remove old Helm releases),
  #    and verify no FoundationDBCluster resources remain:
  kubectl get foundationdbclusters -A

  # 2. Remove orphaned FoundationDB CRDs left behind by older doris-foundationdb installs:
  kubectl delete crd \
    foundationdbclusters.apps.foundationdb.org \
    foundationdbbackups.apps.foundationdb.org \
    foundationdbrestores.apps.foundationdb.org
  ```

### Added
- **Global Backup Service for PostgreSQL & Apache Doris**: Introduced centralized `backup_service` repositories, schedules, and backup records for both PostgreSQL and Apache Doris, decoupled from individual service instances (with composite `s3-location` selection).
- **Multi-Mode Apache Doris Backups & Restore**: Added native SQL `BACKUP SNAPSHOT` / `RESTORE SNAPSHOT` (with table/partition scoping via `TargetScopePicker`), **DDL & Metadata** backups (including a `schema_only` preset), and portable **Parquet Data Exports** with S3 TVF restore workflows under a unified Doris Backup Repository UI.
- **Apache Doris FE HTTPS & MySQL SSL**: Added cert-manager TLS certificate provisioning for Apache Doris FE HTTPS endpoints and MySQL SSL connections, along with a dedicated `charts/doris` Helm chart.
- **Apache Doris / Doris (Disaggregated) Service Split**: Separated coupled Apache Doris (`doris`) and compute-storage decoupled Apache Doris (`doris_disaggregated`) into independent platform services (ADR 0017), with a Tech Preview banner and feature flag to hide FoundationDB and Doris Disaggregated when disabled.
- **FoundationDB Backup, Restore & Disaster Recovery**: Added S3 continuous backups, on-demand snapshots, restore UI, DR replication, failover workflow, DR UI, overview topology widget, and encrypted/masked connection strings.
- **Cluster-Level `fdb-operator` & Standalone `foundationdb` Charts (`citadel-0.3.0`)**: Added the `citadel-0.3.0` stack definition with `charts/fdb-operator` (`globalMode.enabled: true`) and `charts/foundationdb`, plus `dxc-releaser` commands and `citadel-0.3.0` integration metadata.
- **Kubernetes Cluster Pods & PV/PVC Management**: Added a Cluster Pods tab with reusable `PodsTable` (logs, terminal, delete actions), PV/PVC management sub-tabs (delete, resize, pagination, node fallback), paginated node topology table, and a shared storage panel across platform services.
- **Database Metadata Search & `DbObjectSelectionWidget`**: Added generic `db_object_metadata` / `db_metadata_sync_state` caching with Celery sync tasks, search endpoints (PostgreSQL, Trino, Doris), and the reusable `DbObjectSelectionWidget`.
- **MCP Server Operational Tools**: Added `get_platform_service_state`, `inspect_platform_service_drift`, and `poll_platform_service` tools to the MCP server.
- **System Updates Retry & Manual Command**: Added a retry button and copyable manual Helm upgrade command for the latest failed system update.

### Changed
- **FoundationDB Platform Service**: Updated `FoundationDBPlatformService` to deploy standalone `FoundationDBCluster` resources via `charts/foundationdb` without per-deployment operators, and updated `restart_service` to patch the `FoundationDBCluster` CR directly.
- **Unified `DataTable` & UI Style Consistency**: Migrated backup, cluster, project, and topology tables to the reusable `DataTable` component (with table icons and unified database selection in `TargetScopePicker`) and standardized typography, sizing, and widget styles across the frontend.
- **Apache Doris Restore Workflow**: Removed `new_cluster` restore mode in favor of restoring onto existing active clusters (`existing_cluster` / `same_cluster`).
- **Platform Namespace Length & Cert CommonName**: Enforced certificate `commonName` suffix and lowered the maximum generated namespace length to 16 characters.

### Fixed
- **PostgreSQL Backup & DR Repository Support**: Updated PostgreSQL DR/restore workflows for `backup_repository_id` and scoped backup and WAL paths by cluster UUID.
- **Apache Doris Backup & Restore Reliability**: Retained failed backup pods for debugging, captured full sanitized logs on early failures, avoided the Doris 4.1.5 `BackupCommand` Nereids bug, switched to the resilient task widget, and fixed restore lock/resume handling.
- **Apache Doris Networking & JVM Defaults**: Fixed LoadBalancer selector, HTTPRoute backend, service names, and FE JVM heap configuration.
- **Backup Repository S3 Selector**: Switched backup repository forms to use the composite `s3-location` widget.

## [0.4.0] - 2026-12-18

### Added
- **PostgreSQL Backup & Restore Management**: Added a Backups tab for PostgreSQL services supporting on-demand backups, backup encryption options, S3/Barman image support, and Point-in-Time Recovery (PITR) / cluster restore configuration.
- **PostgreSQL Disaster Recovery (DR) Replicas & Automated Failover**: Added DR replica deployment, synchronization status tracking in the Disaster Recovery tab, replica source badges in service views and listings, inter-cluster streaming replication via Cilium ClusterMesh, and resilient automated DR failover and promotion.
- **PostgreSQL Stop / Start (Hibernate) Actions**: Added stop and start (hibernate) lifecycle actions for PostgreSQL clusters and the `pgsql` Helm chart.
- **Unified Background Task History Tracker**: Added background task run tracking and UI progress/resume support for long-running operations (such as DR failover), restricting resume to the latest failed run.
- **Configuration Drift Audit Details**: Added a Configuration Drift details modal on out-of-sync platform services, Kubernetes cluster integrations, and project integrations.
- **`citadel-0.2.1` Stack**: Added the `citadel-0.2.1` stack definition with updated PostgreSQL Barman/chart support.

### Changed
- **PostgreSQL DR Replication Defaults**: Defaulted PostgreSQL DR replication to `streaming` mode and rejected object-store replication modes when backup is not configured.
- **`install.sh` LoadBalancer Validation**: Inferred LoadBalancer IP ranges automatically in `scripts/install.sh`, requiring a minimum of 3 IPs and disallowing skip or host IP overlap.
- **Warning Action Button Styling**: Updated warning/promote action buttons to use tinted amber pill styling with readable contrast.

### Fixed
- **Decommission Resource Cleanup**: Used foreground deletion during service decommissioning and cleaned up orphaned ArgoCD and TLS resources.
- **ArgoCD Initial Deployment Status**: Reported `pending` instead of `error` for newly deployed ArgoCD services while resources are initializing.
- **Progress Resume Behavior**: Displayed the Resume button on failed progress states and allowed resuming from `error` state.
- **PostgreSQL Streaming Timeline**: Preferred `pg_stat_wal_receiver` `received_tli` when reporting streaming replication status.
- **Trino & Hive Metastore Defaults**: Used binary `DataSize` units for Trino heap validation/defaults, backfilled Trino JVM/memory defaults for legacy rows, and capped Hive Metastore `jvm_xms_gb` at `1.0 GiB` (defaulting to `0.5 GiB`).
- **FoundationDB & Framework Fixes**: Registered `foundationdb` in the `data_platform` service map and skipped response validation on `GET` list and detail endpoints.

## [0.3.9] - 2026-12-11

### Added
- **User API Keys & MCP Server**: Added user API key management (with optional read-only scope and expiration dates) in User Settings, along with an authenticated Model Context Protocol (MCP) server at `/api/v1/mcp` for inspecting and managing clusters, projects, blueprints, and platform services.
- **Standalone FoundationDB Service**: Added FoundationDB as a standalone platform service with per-component resource and placement configuration for cluster controllers, log processes, and storage processes.
- **Apache Doris Decoupled Compute-Storage Mode**: Added `decoupled` deployment mode for Apache Doris with FoundationDB metadata, S3 Storage Vault configuration, MetaService (MS), and Compute Groups (CG).
- **Analytical Data Warehouse (Decoupled) Blueprint**: Added the `analytical-warehouse-decoupled` blueprint provisioning FoundationDB, decoupled Apache Doris (FE + MS + Compute Group), PostgreSQL, and Apache Superset.
- **`citadel-0.2.0` Stack**: Added the `citadel-0.2.0` stack definition with FoundationDB support.

### Changed
- **Per-Component Placement Policies**: Moved node selector, affinity, and toleration placement policies to per-component configuration across platform services ahead of resource tunables.
- **Blueprint Resource Estimates**: Updated CPU and memory estimates across blueprints and switched the blueprint wizard RAM indicator to the `MemoryStick` icon.

### Fixed
- **Offline Container Startup**: Set `UV_NO_SYNC=1` and `UV_OFFLINE=1` in the container image and compose startup commands so `uv run` no longer requires network access on startup.

## [0.3.8] - 2026-12-10

### Fixed
- Use immutable `citadel.selectorLabels` instead of `citadel.labels` in the `citadel-db` `StatefulSet` `volumeClaimTemplates` metadata so chart version bumps no longer fail Helm upgrades with `StatefulSet.apps "citadel-db" is invalid: spec: Forbidden`.

### Upgrade Notes
- **Upgrading from `0.3.6` or `0.3.7`**: Existing `citadel-db` `StatefulSet` resources created by `0.3.6` or `0.3.7` still carry versioned `helm.sh/chart` / `app.kubernetes.io/version` labels in `spec.volumeClaimTemplates`, which Kubernetes forbids patching. Before running `helm upgrade`, orphan-delete only the `StatefulSet` controller (this preserves the running pod and PVC data), then upgrade:
  ```bash
  kubectl delete statefulset citadel-db -n citadel --cascade=orphan

  helm upgrade citadel oci://ghcr.io/dataxera/citadel/charts/citadel \
    --version 0.3.8 \
    --namespace citadel \
    --reuse-values \
    --wait
  ```

## [0.3.7] - 2026-12-09

### Added
- OOM-safe resource defaults, JVM/engine memory tunables, and per-component fieldsets across Airflow, Doris, Hive Metastore, Kafka, NiFi, PostgreSQL, Superset, and Trino.
- Separate CPU and memory configuration for Superset web, worker, and scheduler components (including blueprint resource allocation tables).
- Per-component resource configuration, web/worker replica scaling, and worker storage options for Airflow.
- Operator conflict detection to block Kubernetes cluster integration sync when conflicting or newer operators are already installed.
- **Sync Config** button and out-of-sync alert on `PlatformServiceView`.
- **Open in ArgoCD** link in the platform service actions menu.
- System update alerts in the sidebar and Fleet Overview.

### Changed
- Removed `cert-manager` dependency from `scripts/install.sh` and defaulted to HTTP NodePort.

### Fixed
- Only display sync buttons on service views when a sync is needed or in progress.
- Report `Terminating` state for pods with a `deletion_timestamp` in platform service overview.
- Schedule hourly non-retriable system update check and filter for newer releases.

## [0.3.6] - 2026-12-08

### Changed
- Use a standard PostgreSQL `StatefulSet` instead of CloudNativePG in the Citadel Helm chart and `scripts/install.sh`.

## [0.3.5] - 2026-12-08

### Added
- Composite S3 location widget for PostgreSQL backup configuration and Hive Metastore (with backend-driven scheme).

### Changed
- Converted resource create forms from modals to dedicated `/new` pages.
- Converted configuration edit modals to tabbed Overview & Configuration pages.
- Upgraded Apache Doris FE/BE images to `4.1.5`.

### Fixed
- Styled disabled S3 toolbar buttons properly in dark mode.

## [0.3.4] - 2026-12-08

### Fixed
- Passed `BearerToken` `auth_settings` in `proxy_json_get` for Kubernetes metrics requests.

## [0.3.3] - 2026-12-08

### Added
- Direct and in-cluster `citadel-probe` support for all database engines.
- Displayed version in the project integrations overview widget.
- Added `--image-version` and renamed `--next-version` to `--next-image-version` in `releaser`.

### Changed
- Required Git repository configuration for the `batch-orchestration` blueprint.
- Polished quickstart wizard sync alert and resource table alignment.

### Fixed
- Added authenticated S3 probe support, rejected `403` responses, and displayed a success toaster.
- Stored explicit `Project.probe_token` and fixed Kubernetes proxy authentication for probes.

## [0.3.2] - 2026-12-08

### Added
- Added `citadel-0.1.1` stack with ArgoCD `v3.3.19` and locked stacks to compatible Kubernetes versions.
- Unified test connection controls with in-cluster probe support for S3, Git, Container Registry, and Data Sources.

### Changed
- Moved stack assignment from `Project` to `K8sCluster` (and fixed poller decommission race).
- Redesigned Data Platform overview with connection guides and compact service cards.
- Improved Fleet Overview layout, cluster cards, and KPI strip.
- Improved login page typography, tagline, and backend auto-reconnect polling.
- Moved external configs and credentials to the **Integrations** sidebar group, sorted stacks newest-to-oldest, and used `bp-<random>` as the default blueprint resource name prefix.

### Fixed
- Upgraded cluster and project integrations on version drift and surfaced alerts in Fleet Overview.
- Triggered cluster sync before project integration sync in the quickstart wizard.
- Added `P-384` to `backendTLS` `ecdhCurves` in EnvoyProxy configs.

## [0.3.1] - 2026-12-07

### Added
- Prompted for and configured Cilium LoadBalancer IP pool in `scripts/install.sh` (including checking existing clusters).
- Required synced Kubernetes cluster integrations on the target project step in the quickstart wizard.
- Added Tier 2 Playwright and Tier 3 real-Kubernetes E2E lifecycle test harness.

### Changed
- Defaulted cert-manager certificates to ECDSA P-384 PKCS8.
- Locked K3s version to `v1.31.2+k3s1` in `scripts/install.sh`.

### Fixed
- Hardened `scripts/install.sh` for K3s + Cilium: firewalld/ufw rules, Cilium CRD version handling, `operator.replicas=1`, NodePort opening, OpenSSL auto-install, and resumable K3s bootstrap retries.
- Skipped already-installed integrations during Kubernetes cluster core sync.
- Resolved user before project scoping in `collect_fleet_overview`.
- Rejected project deletion before decommission.

## [0.2.7-alpha] - Unreleased

## [0.2.6-alpha] - Unreleased

## [0.2.5-alpha] - Unreleased

## [0.2.4-alpha] - Unreleased

## [0.2.2-alpha] - Unreleased

## [0.2.1-alpha] - Unreleased

## [0.2.0] - 2026-12-05

### Added
- Official production Kubernetes deployment via OCI Helm chart (`oci://ghcr.io/dataxera/citadel/charts/citadel`) with Gateway API (`Gateway` / `HTTPRoute`), `existingSecret` support, and automated database migration + stack import.
- One-line curl-installable Kubernetes deployment script (`scripts/install.sh`).
- Production Kubernetes deployment documentation (`docs/installation/citadel-production-deployment.md`).
- Automated `v*` tag-based container image and OCI Helm chart release publishing in GitHub Actions.

### Fixed
- Fixed Helm chart deployment commands (`dxc` CLI instead of `citadel`) and external database secret condition.
- Improved container entrypoint (`container/start.sh`) with signal handling and process supervision.

## [0.1.3] - 2026-06-29

### Added
- Initial MVP release offering core framework orchestration capabilities to deploy and manage data platform components on Kubernetes, including:
  - **PostgreSQL**: High-availability relational database service.
  - **Apache Kafka**: Event streaming platform.
  - **Apache Airflow**: Workflow orchestration engine.
  - **Trino**: Distributed SQL query engine.
  - **Hive Metastore**: Centralized schema metadata repository.
  - **Apache NiFi**: Data integration and routing system.
  - **Elasticsearch**: Search, analytics, and indexing engine.
  - **Apache Superset**: Data exploration and visualization dashboard.
- Out-of-the-box SSL/TLS support configured across all deployed services.
- Metadata management for Projects, K8S Clusters, S3 Connections, Git Repositories, LDAP Configurations, and Container Registries.

### Changed
- Centralized user authentication framework. Authorization support is currently omitted as Apache Ranger was determined to be unsuitable for the architecture.
- **Breaking:** Database migrations have been reset. You will need to drop all existing tables and rerun the migrations.
