---
name: Citadel DataTable Component
description: Mandatory guide for using the reusable DataTable component (frontend/src/components/DataTable.jsx) whenever generating or updating tables in the Citadel frontend.
---
# Citadel DataTable Component

Whenever generating or refactoring a data table in the Citadel frontend, **always use `DataTable`** (`frontend/src/components/DataTable.jsx`) instead of writing raw `<table>` markup.

`DataTable` provides consistent `dxc-table` styling (uppercase `dxc-table-th` headers, `py-3 px-4 text-xs` body cells), optional card chrome and header bar, empty states, and built-in client-side pagination.

## Core Rules

1. **Always use `DataTable` for tabular data**: Import `DataTable` from `src/components/DataTable` (adjust relative path as needed). Do not hand-roll `<table>`, `<thead>`, `<tbody>`, or pagination bars for standard listings and detail tables.
2. **Put titles and descriptions inside the `DataTable` header**: Use the `title`, `subtitle`, `showCount`, and `icon` props instead of placing a separate heading/description block immediately above the table.
3. **Provide a semantic `id`**: Always pass a descriptive `id` prop (e.g., `id="pgsql-wal-recovery-table"`). `DataTable` automatically derives IDs for its pagination controls (`${id}-pagination-bar`, `${id}-page-size-select`, `${id}-page-prev-btn`, `${id}-page-next-btn`).
4. **Use stable `rowKey` values**: Pass a `rowKey` function when rows do not have a unique `id` field.
5. **Align action columns right**: Set `align: 'right'` on `actions` columns (this also applies `whitespace-nowrap`).
6. **Enable `paginated` for unbounded or potentially long lists**: Pair with `showCount` so users can see the total row count in the title and adjust page size.

## Props Reference

### Card & Header Props

| Prop | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `id` | `string` | `undefined` | Semantic DOM `id` on the `<table>` element (also prefixes pagination control IDs). |
| `title` | `string` | `undefined` | Header title text rendered inside the card header. |
| `subtitle` | `string` | `undefined` | Optional secondary description rendered directly under `title`. |
| `icon` | `ReactNode` | `null` | Optional icon element rendered in a rounded badge left of the title. |
| `iconClassName` | `string` | `'bg-indigo-500/10 text-indigo-600 dark:text-indigo-400'` | Tailwind classes for the icon badge container. |
| `showCount` | `boolean` | `false` | Appends ` (${totalRows})` to `title`. |
| `headerActions` | `ReactNode` | `null` | Right-aligned action elements (buttons, filters, refresh controls) in the header bar. |
| `headerTabs` | `Array<{ id?, label, count?, icon?, active, onClick, className? }>` | `null` | Segmented toggle tabs rendered on the right side of the header bar. |
| `bordered` | `boolean` | `true` | Wraps the header/table in a rounded card border (`rounded-2xl border ...`). Set `false` when already embedded inside another card. |

### Table & Row Props

| Prop | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `columns` | `Array<ColumnDef>` | *(required)* | Column definitions (see below). |
| `rows` | `Array<any>` | `[]` | Array of row data objects. |
| `rowKey` | `(row, idx) => Key` | `(row, idx) => row?.id ?? idx` | Unique React key extractor per row. |
| `getRowProps` | `(row, absoluteIdx) => object` | `undefined` | Optional extra `<tr>` props (including `className` and event handlers such as `onClick`). |
| `emptyMessage` | `ReactNode` | `'No records found.'` | Message shown when `rows` is empty. |
| `emptyVariant` | `'row' \| 'inline'` | `'row'` | `'row'` renders a centered empty table row; `'inline'` renders a plain `<p>` when there is no header. |

### Pagination & Layout Props

| Prop | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `paginated` | `boolean` | `false` | Enables client-side pagination bar (`Showing X–Y of Z`, `Rows per page`, `Prev / Page / Next`). |
| `defaultPageSize` | `number` | `10` | Initial number of rows per page when `paginated` is `true`. |
| `pageSizeOptions` | `Array<number>` | `[10, 20, 50, 100]` | Options in the `Rows per page` select dropdown. |
| `footer` | `ReactNode` | `null` | Optional element rendered below the table (and below pagination). |
| `className` | `string` | `undefined` | Extra classes for the outer wrapper. |
| `tableClassName` | `string` | `undefined` | Extra classes for the `<table>` element. |
| `bodyClassName` | `string` | `undefined` | Extra classes for the body container when `children` overrides the table. |
| `children` | `ReactNode` | `null` | Optional custom body content rendered inside the same card frame instead of the table. |

## Column Definition (`columns` Item)

| Key | Type | Description |
| :--- | :--- | :--- |
| `key` | `string` | Unique column identifier; also used as the default property lookup `row[col.key] ?? '—'`. |
| `label` | `ReactNode` | Header label rendered inside `<th className="dxc-table-th">`. |
| `render` | `(row, absoluteIdx) => ReactNode` | Custom cell renderer. Receives the row and its absolute (unpaginated) index. |
| `align` | `'left' \| 'right'` | Set `'right'` for numeric or action columns (`text-right whitespace-nowrap`). |
| `nowrap` | `boolean` | Adds `whitespace-nowrap` to body cells. |
| `mono` | `boolean` | Adds `font-mono` to body cells (useful for IDs, LSNs, hashes, or resource names). |
| `className` | `string` | Additional classes for `<td>`. |
| `headerClassName` | `string` | Additional classes for `<th>`. |

## Standard Usage Example

```jsx
import DataTable from '../../../components/DataTable';
import { Layers, RotateCcw } from 'lucide-react';

<DataTable
    id="pgsql-wal-recovery-table"
    title="WAL Recovery Windows"
    subtitle="Continuous WAL archiving windows for point-in-time recovery."
    icon={<Layers size={16} />}
    showCount
    paginated
    rows={recoveryWindows}
    rowKey={(win) => win.cluster_s3_key || win.source_cluster_name}
    emptyMessage={
        loading && recoveryWindows.length === 0
            ? 'Scanning recovery windows from S3...'
            : 'No recovery windows found.'
    }
    columns={[
        {
            key: 'source_cluster_name',
            label: 'Source Cluster',
            nowrap: true,
            className: 'font-medium text-slate-900 dark:text-white',
        },
        {
            key: 'latest_wal_at',
            label: 'Latest Archived WAL',
            nowrap: true,
            render: (win) => formatDateTime(win.latest_wal_at),
        },
        {
            key: 'wal_count',
            label: 'WAL Segments',
            nowrap: true,
        },
        {
            key: 'actions',
            label: 'Actions',
            align: 'right',
            render: (win) => (
                <button
                    type="button"
                    onClick={() => handleRestore(win)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium bg-blue-500/10 text-blue-600 dark:text-blue-400 hover:bg-blue-500/20"
                >
                    <RotateCcw size={12} /> Restore
                </button>
            ),
        },
    ]}
/>
```

## When Updating Existing Raw Tables

- Replace manual `<table>` wrappers and duplicate pagination logic with `DataTable`.
- Move any external section title/subtitle immediately above the table into `title` and `subtitle`.
- Keep existing semantic `id` attributes on the table and interactive row buttons for E2E/Playwright compatibility.
- Run `npm --prefix frontend run lint` after frontend edits.
