# 0019. Multi-Mode Backup & Restore inside Doris Backup Repositories

## Status

Accepted

## Context

Following ADR 0018 (native SQL backup/restore for coupled Apache Doris), `DorisBackupRepository` only supported whole-database `BACKUP SNAPSHOT` / `RESTORE SNAPSHOT` operations. In practice, Doris operators need:

- Table- and partition-level native SQL snapshots (`ON` / `EXCLUDE`, `PARTITION`, and `AS <alias>` table rename on restore).
- Backup and replay of non-OLAP/metadata objects that native `BACKUP SNAPSHOT` skips or cannot isolate without data (external catalogs, views, async materialized views, roles, users, grants, and schema-only DDL dumps).
- Portable **Parquet** data exports (`EXPORT TABLE ... TO "s3://..."`) that can be reloaded via the Doris S3 Table-Valued Function (`INSERT INTO ... SELECT * FROM S3(...)`).

## Decision

1. **Three Sub-Tabs & Three DB Table Pairs**:
   - Extend existing `dxc_doris_backup_schedule` and `dxc_doris_backup_record` with optional `table_scope` JSON for **Snapshots**.
   - Add `dxc_doris_ddl_backup_schedule` and `dxc_doris_ddl_backup_record` for **DDL & Metadata** (including a `schema_only` preset).
   - Add `dxc_doris_export_schedule` and `dxc_doris_export_record` for **Data Exports** (Parquet only in initial release).
   - Alembic migration: `z9g5a6b7c8d9_release_2026_12_23.py` (squashed release migration).
2. **Isolated S3 Subdirectories**:
   - Snapshots: `{base}/__palo_repository_{repo}/__ss_{snap}/` + `{base}/_citadel_doris_backups/{cluster}/{id}.json`
   - DDL & Metadata: `{base}/_citadel_doris_ddl_backups/{cluster}/{id}/` (`bundle.json`, `schema.sql`, `manifest.json`)
   - Data Exports: `{base}/_citadel_doris_exports/{cluster}/{id}/{db}/{table}/` (`*.parquet`, `manifest.json`)
   - All S3 delete helpers verify prefix containment within their allowed subdirectory root.
3. **Modular In-Cluster Runner Scripts (Zero RBAC)**:
   - Extract runner code into `runner_scripts.py` and mount 4 files together in the backup ConfigMap: `doris_backup_common.py`, `doris_backup.py`, `doris_ddl_backup.py`, and `doris_export_backup.py`.
   - Preserve Doris 4.1.5 Nereids workaround (omit `PROPERTIES` on `BACKUP SNAPSHOT`).
4. **Live Metadata Discovery & Restore Workflows**:
   - Add `/_metadata/{platform_id}/...` endpoints powering `TargetScopePicker` with manual text fallback when a cluster is unreachable.
   - Replay DDL in dependency order (`catalog → database → table → view → materialized_view → role → user → grant`) with `conflict_mode` (`skip` / `error` / `replace`) and password-reset warnings instead of failing on auth hash mismatches.
   - Restore Parquet exports via S3 TVF `INSERT INTO ... SELECT * FROM S3(...)` with optional target database override and `truncate_before_load`.

## Consequences

- **Positive**:
  - Full coverage of Doris native snapshots (granular & renameable), DDL/metadata (incl. schema-only), and portable Parquet exports under a single repository UI.
  - Independent CronJob schedules and retention pruning per backup type with isolated S3 prefixes.
- **Trade-offs**:
  - Separate DB tables duplicate some listing/sync boilerplate in exchange for clean schema evolution per backup mode.
  - Export restores require the target table schema to exist beforehand (pair with a Schema-only DDL backup when restoring into a blank cluster).

<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->
