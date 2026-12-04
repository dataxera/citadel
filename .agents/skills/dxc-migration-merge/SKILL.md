---
name: Citadel Migration Merging
description: Procedure for squashing new Alembic migrations in backend/migration/versions/ into a single release migration before merging a feature/dev branch into main.
---
# Citadel Migration Merging

Use this skill whenever preparing `dev` (or a long-lived feature branch) to be merged into `main` and multiple new Alembic migrations exist in `backend/migration/versions/`.

---

## 1. Inspect Migrations Since `main`

1. List migration files added since `main`:
   ```bash
   git diff --name-status main...HEAD -- backend/migration/versions/
   ```
2. Inspect the Alembic graph and identify the **base revision on `main`** (`<main_head>`) and the **final head revision** (`<final_rev>`):
   ```bash
   uv run --package citadel alembic -c backend/alembic.ini heads
   uv run --package citadel alembic -c backend/alembic.ini history -r <main_head>:head
   ```
3. Check that none of the intermediate revision IDs are referenced elsewhere in `backend/`, `docs/`, or `scripts/`.

---

## 2. Create the Single Merged Migration

1. **Preserve the final revision ID**:
   - Set `revision: str = "<final_rev>"` (the same revision ID as the final head being merged) so existing databases already at `head` remain compatible without re-stamping.
   - Set `down_revision` to `"<main_head>"`.
2. **File naming**:
   - Name the file `<final_rev>_release_YYYY_MM_DD.py` in `backend/migration/versions/`.
3. **Combine operations**:
   - Merge all `upgrade()` operations in topological order (e.g., create referenced tables before adding foreign keys; create parent tables before child/state tables).
   - Merge all `downgrade()` operations in exact reverse order (e.g., drop foreign keys and indexes before dropping referenced tables).
   - Consolidate all required imports at the top of the file (`alembic.op`, `sqlalchemy`, `sqlalchemy_utils`, `sqlmodel`, etc.).
4. **Project standards**:
   - Include the SPDX header at the top of the file:
     ```python
     # SPDX-FileCopyrightText: Copyright © {year} Mohd Izhar Firdaus Bin Ismail
     # SPDX-License-Identifier: AGPLv3+
     ```
   - Include docstrings on the module, `upgrade()`, and `downgrade()`.
5. **Remove intermediate files**:
   - Delete all the individual migration files added since `main` so that `git diff --name-status main...HEAD -- backend/migration/versions/` shows only 1 new file (`A`).

---

## 3. Verify the Merged Migration

1. Confirm a single Alembic head and clean linear history:
   ```bash
   uv run --package citadel alembic -c backend/alembic.ini heads
   uv run --package citadel alembic -c backend/alembic.ini history
   ```
2. Verify offline SQL generation for both upgrade and downgrade:
   ```bash
   uv run --package citadel alembic -c backend/alembic.ini upgrade <main_head>:head --sql > /dev/null
   uv run --package citadel alembic -c backend/alembic.ini downgrade head:<main_head> --sql > /dev/null
   ```
3. Verify online execution (`upgrade head` → `downgrade <main_head>` → `upgrade head`) against an ephemeral PostgreSQL instance using `pytest_postgresql.executor.PostgreSQLExecutor` and `DatabaseJanitor`.
