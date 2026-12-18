---
name: Citadel ORM Nullable Template Vars
description: Rules and patterns to prevent NoneType errors (such as TypeError unsupported operand type(s) for * NoneType and int) when rendering Jinja2 templates or reading legacy SQLModel rows with NULL columns.
---
# Preventing `NoneType` Errors from ORM-Hydrated Nullable Columns

## Root Cause

When SQLAlchemy / SQLModel loads an existing row from the database (ORM hydration), it populates attributes directly on the instance **without calling `__init__` or Pydantic `@model_validator` hooks**.

If a `table=True` model adds new `Optional[...]` fields (for example `jvm_xms_gb`, `jvm_xmx_gb`, `jvm_extra_opts`) whose defaults are computed in `__init__` or `@model_validator`:
1. Newly created rows via API/Python have computed values.
2. **Legacy database rows** (created before the column was added, or migrated with `NULL`) have `None` for those attributes when loaded from the DB.
3. Calling `model.model_dump()` in `template_vars()` passes `None` into Jinja2 `.yml.j2` templates.
4. Any arithmetic or string operation in Jinja2 (such as `{{ (jvm_xms_gb * 1024) | int }}`) fails during `_deploy` or `_decommission` with:
   `TypeError: unsupported operand type(s) for *: 'NoneType' and 'int'`

## Mandatory Rules

1. **Backfill Defaults in `template_vars()`**
   - Never rely solely on `__init__` or `@model_validator` to populate values needed by `.yml.j2` templates.
   - Always backfill `None` values in `template_vars(self, model)` before returning `vars`:
     ```python
     async def template_vars(self, model: MyPlatform) -> dict:
         vars = await super().template_vars(model)
         # Backfill computed defaults for legacy DB rows with NULL columns loaded via ORM
         vars.update(MyPlatform._compute_memory_defaults(vars))
         if vars.get("jvm_max_metaspace_mb") is None:
             vars["jvm_max_metaspace_mb"] = 512
         if vars.get("jvm_extra_opts") is None:
             vars["jvm_extra_opts"] = ""
         return vars
     ```
   - Reference implementations:
     - `backend/src/citadel/platform_service/trino/service.py` (`TrinoPlatformService.template_vars`)
     - `backend/src/citadel/platform_service/hive_metastore/service.py` (`HiveMetastorePlatformService.template_vars`)

2. **Add Defense-in-Depth in `.yml.j2` Templates**
   - Avoid bare arithmetic on variables that could be `None`; prefer `(var or fallback)` when a sensible fallback exists.

3. **Keep `GET` Endpoints Resilient Too**
   - List/detail `GET` endpoints also load legacy rows via ORM without running validators; ensure response serialization does not crash on `NULL` columns.

4. **Test with Simulated `NULL` DB Rows**
   - Whenever adding `Optional[...]` or computed fields to a `PlatformBase` model, add a unit test that:
     1. Creates a record normally via `POST`.
     2. Executes a raw SQL `UPDATE ... SET <col> = NULL WHERE id = :id` to simulate a legacy row.
     3. Verifies `GET` list/detail endpoints AND `_decommission` / `render_manifests` succeed without `TypeError`.
