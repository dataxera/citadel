<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->

# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.10-alpha] - Unreleased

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
