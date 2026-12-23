---
name: Citadel DbObjectSelectionWidget
description: Guide for using the reusable composite DbObjectSelectionWidget (type "db-object-selection") in DynamicForm and backend widget metadata to select catalog/database/schema/table/column/partition across Doris, PostgreSQL, Trino, Spark SQL, MSSQL, Oracle, and MySQL.
---
# Citadel DbObjectSelectionWidget

Whenever a form or action dialog needs the user to choose a database/lakehouse cluster or data source **together with** object scope selection (any subset of `catalog`, `database`, `schema`, `table`, `column`, `partition`), **always use `DbObjectSelectionWidget`** (`frontend/src/components/form_widgets/DbObjectSelectionWidget.jsx`) via `DynamicForm` (`type: "db-object-selection"`).

It mirrors the `S3LocationWidget` composite pattern (`merged_fields`) and follows Citadel's `index.css` and `widgetStyles.js` tokens.

## Canonical 6-Level Hierarchy

```text
catalog -> database -> schema -> table -> (column | partition)
```

- **Container levels** (navigated as expandable tree nodes): `catalog`, `database`, `schema`, `table`.
- **Leaf levels** (rendered as selectable chip groups under a selected table): `column`, `partition`.

### Default Levels by Engine Preset

| `engine` | Default `selectable_levels` | Notes |
| :--- | :--- | :--- |
| `doris` | `["database", "table", "partition"]` | Filters `table_type` to tables; add `"catalog"` / `"column"` when needed. |
| `pgsql` | `["database", "schema", "table", "column", "partition"]` | Uses `/platform/pgsql/{id}/_metadata/...`. |
| `trino` | `["catalog", "schema", "table", "column"]` | Uses `/platform/trino/{id}/_metadata/...`. |
| `sparksql` | `["catalog", "database", "table", "column", "partition"]` | Uses `/platform/sparksql/{id}/_metadata/...`. |
| `mssql` | `["database", "schema", "table", "column", "partition"]` | Uses `/data_sources/database/{id}/_metadata/...`. |
| `oracle` | `["schema", "table", "column", "partition"]` | Overrides `schema` label to `"Owner"`. |
| `mysql` | `["database", "table", "column", "partition"]` | Uses `/data_sources/database/{id}/_metadata/...`. |

## Backend Schema & Widget Metadata

Pair the scope field with the source relationship field using `merged_fields` (exactly like `s3-location`):

```python
"widgets": {
    "platform_id": {
        "type": "relationship",
        "endpoint": "/api/v1/platform/doris",
        "label": "Doris Cluster",
        "order": 1,
    },
    "table_scope": {
        "type": "db-object-selection",
        "engine": "doris",  # doris | pgsql | trino | sparksql | mssql | oracle | mysql
        "source_field": "platform_id",
        "merged_fields": ["platform_id"],
        "source_endpoint": "/api/v1/platform/doris",
        "source_label": "Doris Cluster",
        "metadata_base_url": f"/api/v1/backup/doris/{id}/_metadata",
        "selectable_levels": ["database", "table", "partition"],
        "allow_all": True,
        "allow_exclude": True,
        "allow_manual_entry": False,
        "label": "Target Scope",
        "order": 1,
        "column_span": 2,
    },
}
```

### Widget Config Keys

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `type` | `string` | *(required)* | Must be `"db-object-selection"`. |
| `engine` | `string` | `"doris"` | Engine preset (`doris`, `pgsql`, `trino`, `sparksql`, `mssql`, `oracle`, `mysql`). |
| `source_field` | `string` | `"platform_id"` | Field name holding the selected cluster/data-source ID. |
| `merged_fields` | `list[str]` | `["platform_id"]` | Must include `source_field` so `DynamicForm` hides the standalone dropdown. |
| `source_label` | `string` | From preset | Label shown above the source `react-select` dropdown. |
| `metadata_base_url` | `string` | From preset | Base URL prefix; widget appends `/{sourceId}` and level path segments. |
| `metadata_endpoints` | `dict` | `None` | Optional per-level path segment overrides (e.g., `{"schema": "/owners"}`). |
| `selectable_levels` | `list[str]` | From preset | Ordered subset of `["catalog", "database", "schema", "table", "column", "partition"]`. |
| `level_labels` | `dict` | From preset | Optional label overrides (e.g., `{"schema": "Owner"}`). |
| `allow_all` | `bool` | `True` | Shows the `"All"` mode option in the segmented toggle. |
| `allow_exclude` | `bool` | `True` | Shows the `"Exclude"` mode option in the segmented toggle. |
| `allow_manual_entry` | `bool` | `False` | When `True`, renders manual text inputs + add button below the tree. |
| `max_visible_items` | `int` | `50` | Maximum items rendered per tree level or leaf chip group before showing a **Show more** control. |

## Value Shape

The widget emits:

```json
{
  "mode": "all | include | exclude",
  "entries": [
    {
      "catalog": "iceberg",
      "database": null,
      "schema": "sales",
      "table": "orders",
      "columns": ["id", "total"],
      "partitions": ["p202601"]
    }
  ]
}
```

Only keys for the enabled `selectable_levels` are populated on each entry, keeping existing consumers (such as Doris `{ database, table, partitions }`) backwards-compatible.

## Using with Action Dialogs (`DynamicForm`)

For non-CRUD dialogs (e.g., trigger backup, create schedule), define a backend form-schema endpoint (such as `GET /api/v1/backup/doris/{id}/_trigger-form`) and pass `formView`, `submitPath`, `submitLabel`, and optional `transformPayload` to `DynamicForm`:

```jsx
<DynamicForm
    entityPath={basePath}
    formView="_trigger-form"
    submitPath={`${basePath}/_backups`}
    submitLabel="Trigger"
    mode="create"
    darkMode={darkMode}
    initialData={{
        platform_id: null,
        backup_id: '',
        table_scope: { mode: 'all', entries: [] },
    }}
    transformPayload={(d) => ({
        platform_id: d.platform_id ? Number(d.platform_id) : null,
        backup_id: d.backup_id || null,
        table_scope: d.table_scope?.mode !== 'all' ? d.table_scope : null,
    })}
    onCancel={() => setTriggerOpen(false)}
    onSuccess={onDone}
/>
```

## Metadata Endpoint Convention

The widget fetches nested REST paths under `{metadata_base_url}/{sourceId}` (or the preset base URL):

- `GET /{level_plural}` (e.g. `/catalogs` or `/databases`)
- `GET /{parent_plural}/{parent_value}/.../{level_plural}`
- Leaf endpoints return either `string[]` or `{ name: string, type?: string, table_type?: string }[]` wrapped in `{ "data": [...] }`.

All backend metadata helpers **must** validate identifiers with a strict regex allowlist before interpolating into SQL statements to prevent SQL injection.
