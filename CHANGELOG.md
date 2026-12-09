<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->

# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.8-alpha] - Unreleased

## [0.3.7-alpha] - Unreleased

## [0.3.6-alpha] - Unreleased

## [0.3.5-alpha] - Unreleased

## [0.3.4-alpha] - Unreleased

## [0.3.3-alpha] - Unreleased

## [0.3.2-alpha] - Unreleased

## [0.3.1-alpha] - Unreleased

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
