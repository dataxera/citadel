# 0014. Platform Service Versioning and Rollback

Date: 2026-12-04

## Status

Accepted

## Context

Platform services (`pgsql`, `hive_metastore`, `trino`, `superset`, `airflow`, `kafka`, `nifi`, `doris`, `custom_app`) update their configuration in place via `PUT /api/v1/platform/{service}/{id}` and automatically redeploy if active. Without configuration history, reverting a problematic edit required manually re-entering previous values.

## Decision

1. **Unified Snapshot Table (`platform_version`)**: Store immutable JSON configuration snapshots in a single `platform_version` table keyed by `(service_type, platform_id)` and `project_id`, rather than maintaining separate version tables per platform service.
2. **Encrypted-at-Rest, Redacted-on-Read Secrets**: Database snapshots store the already-encrypted values of sensitive fields so rollbacks can restore previous secrets without double-encrypting or requiring re-entry. All `GET .../_versions` responses pass snapshots through `post_process_model()` so sensitive fields are always redacted as `__REDACTED__`.
3. **Non-Destructive Rollback**: `POST .../_rollback` (requiring `update` permission) restores non-internal, non-immutable fields from the target version, records a new version entry (`action="rollback"`), and triggers `deploy()` + `poll_status()` if the service is currently active.
4. **Configurable Retention**: Version history older than `CITADEL_PLATFORM_VERSION_RETENTION_DAYS` (default `365` days) is pruned on new version creation and via a daily Celery beat task, while always preserving the latest version per instance.

## Consequences

- Every existing and future `PlatformService` subclass and `PlatformServiceView` page inherits versioning, diff inspection, and rollback automatically.
- Rollback operations are auditable and reversible because rolling back appends a new version rather than deleting history.

<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->
