---
name: Citadel Frontend Development
description: Guide for creating frontend components, working with DynamicForm, and state management in Citadel.
---
# Citadel Frontend Development

This document outlines core skills for working with the Citadel frontend, built with **React**, **Vite**, and **Vanilla CSS** (accelerated by Tailwind utility logic).

## Project Structure

- `src/components`: Reusable UI components (Modals, Drawers, Cards).
- `src/hooks`: Custom React hooks, notably `useResources.js` for data fetching.
- `src/pages`: Feature-specific views (e.g., `src/pages/pgsql`).
- `src/providers`: React Context providers (Auth, Notifications).
- `src/services/api.js`: Axios instance with interceptors for authentication and error handling.

## State Management (`useResources`)

Data fetching is centralized in `src/hooks/useResources.js`. Each resource type (e.g., Projects, S3 Storage) has a dedicated hook that returns data, loading state, and CRUD methods.

```javascript
import { useProjects } from '../hooks/useResources';

const ProjectList = () => {
    const { projects, loading, error, deleteProject } = useProjects();

    if (loading) return <Spinner />;
    
    return (
        <ul>
            {projects.map(p => (
                <li key={p.id}>
                    {p.name}
                    <button onClick={() => deleteProject(p.id)}>Delete</button>
                </li>
            ))}
        </ul>
    );
};
```

## Form Handling

### Top-Level Resource Create Pages (`/new` Routes)
Top-level resource creation (platform services, clusters, projects, S3 storages, data sources, configs, etc.) MUST use a dedicated `/new` page instead of a floating `Modal`, so complex or multi-step create forms have full-page layout space:

1. **Routing (`src/main.jsx`)**: Register `<resource>/new` before `<resource>/:id` (e.g., `projects/new`, `platform/pgsql/new`).
2. **Listing Navigation (`ListingView.jsx`)**: Pass `to: '/<resource>/new'` in `PageLayout` / `GenericListingView`'s `createConfig` instead of relying on the modal fallback.
3. **Create Page (`Page.jsx` / `PlatformResourcePage.jsx`)**:
   - Match the `/new` route with `useMatch('/<resource>/new')` and render `ResourceCreatePage` (`src/components/ResourceCreatePage.jsx`), which provides breadcrumb navigation, header, permission guard, optional `banner`, and `PanelCard` wrapping `DynamicForm` (`mode="create"`).
   - For platform services using `PlatformResourcePage`, pass `icon`, `listTitle`, `createTitle`, and `serviceLabel` — or pass a custom `CreateView` prop when a complex create flow is needed.
   - For non-platform custom create forms, pass custom form `children` inside `ResourceCreatePage` instead of `DynamicForm`.
4. **Post-Create Navigation**: Navigate to `${basePath}/${created.id}` for resources with a `ServiceView`, or back to `${basePath}` for listing-only resources.

### Dynamic Forms
Use `DynamicForm` for standard CRUD (inside `ResourceCreatePage` for creation, or `ConfigurationTab` / `Modal` for editing). It fetches column metadata and widget types from the backend.

```jsx
import ResourceCreatePage from '../components/ResourceCreatePage';

<ResourceCreatePage
    title="Create My Resource"
    breadcrumbParent="My Resources"
    entityPath="/api/v1/my_models"
    onBack={() => navigate('/my-models')}
    onSuccess={(data) => {
        showSuccess('Created successfully');
        navigate(`/my-models/${data.id}`);
    }}
/>
```

### Custom Forms
For top-level resource creation with complex conditional logic or multi-step flows, build a dedicated `/new` page (passing custom `children` to `ResourceCreatePage` or a custom `CreateView` to `PlatformResourcePage`). Reserve `Modal` / `LargeDialog` for nested in-tab sub-resource dialogs, not top-level resource edit forms.

### Reusable Form Widgets (`S3LocationWidget`)
Whenever a custom form or wizard step (outside `DynamicForm`) needs the user to choose an S3 storage connection together with an S3 bucket and path/URI (e.g. `s3://bucket/prefix`), **always reuse `S3LocationWidget`** (`src/components/form_widgets/S3LocationWidget.jsx`) instead of building a plain text input or separate storage/bucket fields. It automatically handles S3 storage selection, live bucket listing via `/s3_storages/{id}/_fs`, and directory prefix autocomplete:

```jsx
import S3LocationWidget from '../../components/form_widgets/S3LocationWidget';

<S3LocationWidget
    name="s3_location"
    storageField="s3_storage_id"
    widget={{ scheme: 's3', path_label: 'Storage Vault Path', path_placeholder: 'e.g. doris-data' }}
    value={s3Location || null}
    storageId={selectedS3StorageId ? Number(selectedS3StorageId) : null}
    storageOptions={storages}
    onChange={(fieldName, val) => {
        if (fieldName === 's3_storage_id') setSelectedS3StorageId(val ? String(val) : '');
        else if (fieldName === 's3_location') setS3Location(val || '');
    }}
    darkMode={darkMode}
    required
/>
```

## Resource Detail Pages (Overview & Configuration Tabs)

Do **not** use modal dialogs for editing top-level configuration or platform resources. Instead, follow the Platform Service detail-page design language:
- Clicking an item in a listing navigates to `/{resource-path}/:id` (defaulting to the `overview` tab).
- Clicking the edit action in a listing navigates to `/{resource-path}/:id?tab=configure` (the `configure` tab).
- **Platform Services**: Use `PlatformServiceView` (`src/components/PlatformServiceView.jsx`) with `PlatformResourcePage`.
- **Configuration Resources** (e.g., S3 Storage, Git Repos, Container Registries, LDAP, SMTP, SSH Keys, Trusted Certs): Use `ConfigServiceView` (`src/components/ConfigServiceView.jsx`), which pairs `ServiceDetailHeader` and `ServiceViewTabs` with:
  - **Overview tab**: Renders the resource's primary view (e.g., S3 storage browser, decoded certificate details, or `PanelCard` key-value summaries using `ConfigKeyValueRow`, `ConfigCopyableValue`, and `SecretStatusBadge`).
  - **Configuration tab**: Permission-gated (`canUpdate`) `ConfigurationTab` wrapping `DynamicForm` in `edit` mode, with optional `ProbeTestControls` via `onTestConnection`.

## Custom Views and Actions

Frontend providers should align with the backend's `_` prefix convention for custom endpoints.

```javascript
// Example in useResources.js
const testConnection = useCallback(async (id) => {
    const response = await apiClient.post(`/data_sources/${id}/_test-connection`);
    return response.data;
}, []);
```

## Notifications

Use the `useNotification` hook to provide feedback.

```javascript
import { useNotification } from '../providers/NotificationProvider';

const MyComponent = () => {
    const { showSuccess, showError } = useNotification();

    const handleAction = async () => {
        try {
            await doSomething();
            showSuccess('Done!');
        } catch (err) {
            showError('Failed: ' + err.message);
        }
    };
};
```

## UI/UX Best Practices

1.  **Consistent Styling**: Use Tailwind utility classes or custom CSS in `index.css`.
2.  **Icons**: Use `lucide-react` for all iconography.
3.  **Semantic Elements**: Use `ResourceCard` for listing entities and `PageLayout` for top-level headers.
4.  **Confirmations**: Use `ResourceConfirmModal` before destructive actions like deletions.

### Resource Badge / Pill Icon Mapping

Use the same icon and pill styling as `ServiceDetailHeader` / `Sidebar` when rendering resource metadata badges:

- **Project** (`dxc-project-pill`): `<Briefcase size={12} />` (`lucide-react`) with `inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-slate-500/10 text-slate-600 dark:text-slate-300 border border-slate-500/20`.
- **Kubernetes Cluster / Instance** (`dxc-k8s-pill` / `dxc-instance-pill`): `<Server size={12} />` (`lucide-react`) with `inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20`.

## Mandatory UI Sizing, Typography & Button Guidelines

All frontend views and components **must** follow Citadel's canonical tokens defined in `frontend/src/index.css` and `frontend/src/components/form_widgets/widgetStyles.js`. Do not invent ad-hoc font sizes, heights, radii, or custom button styles.

### 1. Typography Scale (Minimum `12px`)

Root baseline is `16px` (`Inter`). **Never use font sizes below `12px`** (no `text-[9px]`, `text-[10px]`, or `text-[11px]`).

| Role | Class / Token | Size | Weight / Style |
| :--- | :--- | :--- | :--- |
| Page Title (`PageLayout` `<h2>`) | `text-lg sm:text-xl` | 18px / 20px | `font-bold tracking-tight` |
| Modal / Card / Section Heading | `text-base` or `text-lg` | 16px / 18px | `font-semibold` or `font-bold` |
| Page Subtitle / Body / Form Inputs / Nav Items | `text-sm` | 14px | `font-normal` (body), `font-medium` (nav), `font-semibold` (labels/buttons) |
| Badges, Pills, Helper Text, Captions, Table Headers | `text-xs` (`--font-size-xxs` / `--font-size-xs`) | 12px | `font-semibold` (badges/pills), `font-bold uppercase tracking-wider` (table headers) |
| Table Body Cells (`DataTable`) | `text-xs` (via `DataTable`) / `text-sm` (`.dxc-table-td`) | 12px / 14px | `font-normal` (`font-mono` for IDs/LSNs/hashes) |

### 2. Button Sizes (Reuse `.dxc-btn*` Classes)

Always use the `.dxc-btn*` utility classes from `frontend/src/index.css` instead of hand-rolling button heights, radii, or focus rings.

> **Important (Explicit Padding & Wrapping):** Always include `px-4 py-2 whitespace-nowrap` explicitly on `.dxc-btn-primary`, `.dxc-btn-secondary`, and `.dxc-btn-danger` (matching `ProjectVpnTab.jsx`). Relying on `.dxc-btn-*` alone can collapse horizontal padding in Tailwind v4 and cause text to touch the button border.

| Variant | Class | Min Height / Size | Padding & Radius | Text / Icon Size |
| :--- | :--- | :--- | :--- | :--- |
| Primary Action | `.dxc-btn-primary` | `min-h-[38px]` | `px-4 py-2 rounded-xl gap-2.5` | `text-sm font-semibold`, icon `size={16}` |
| Secondary / Cancel | `.dxc-btn-secondary` | `min-h-[38px]` | `px-4 py-2 rounded-xl gap-2.5` | `text-sm font-semibold`, icon `size={16}` |
| Danger Action | `.dxc-btn-danger` | `min-h-[38px]` | `px-4 py-2 rounded-xl gap-2.5` | `text-sm font-semibold`, icon `size={16}` |
| Inline Table Row Action | compact button | `min-h-[28px]` | `px-2.5 py-1 rounded-md gap-1` | `text-xs font-medium`, icon `size={12}` |
| Standard Icon Button | `.dxc-btn-icon` / `.dxc-btn-icon-danger` | `min-w-[38px] min-h-[38px]` | `p-2.5 rounded-xl` | icon `size={16}`–`18` |
| Compact Icon Button | `.dxc-btn-icon-sm` / `.dxc-btn-icon-sm-danger` | `min-w-[36px] min-h-[36px]` | `p-2 rounded-lg` | icon `size={14}`–`16` |
| Full-Emphasis Success CTA | `.dxc-btn-success` | `min-h-[42px]` | `px-5 py-2.5 rounded-2xl gap-3` | `text-base font-bold`, icon `size={18}` |

### 3. Form Controls & Widget Sizes

| Control | Class / Helper | Height / Padding | Radius | Font Size |
| :--- | :--- | :--- | :--- | :--- |
| Text / Number / Password Input | `.dxc-input` | `px-4 py-2.5` (~`42px` height) | `rounded-xl` | `text-sm` (14px) |
| Search Box | `.dxc-search-box` | `px-4 py-2` | `rounded-xl` | `text-sm` (14px) |
| Select / Multi-Select (`react-select`) | `getSelectStyles()` in `widgetStyles.js` | `minHeight: '42px'` | `0.75rem` (`rounded-xl`) | `0.875rem` (`text-sm`) |
| Form Label | `.dxc-label` | `px-1` | — | `text-sm font-semibold` (14px) |
| Range Slider | `.dxc-range` | `h-2` track, `w-6 h-6` thumb | `rounded-lg` / `rounded-full` | `text-xs` value badge |
| Status Badge | `.dxc-badge*` | `px-2 py-0.5` | `rounded-md` | `text-xs font-semibold` (12px) |
| Resource Pill | `dxc-project-pill` / `dxc-k8s-pill` | `px-2.5 py-0.5` | `rounded-full` | `text-xs font-semibold` (12px), icon `size={12}` |

### 4. Containers, Cards & Modals

| Element | Class | Padding | Border Radius |
| :--- | :--- | :--- | :--- |
| Card / Interactive Card | `.dxc-card` / `.dxc-card-interactive` | `p-4 sm:p-5` | `rounded-2xl` |
| Panel (`PanelCard`) | `.dxc-panel` | inner sections `p-4 sm:p-5` | `rounded-2xl` |
| List Item | `.dxc-list-item` | `px-5 py-4` | `rounded-xl` |
| Modal / Dialog | `.dxc-modal` | `p-5`–`p-6` | `rounded-[24px]` |
| Data Table Card | `DataTable` | header/pagination `px-4 py-3`, cells `px-4 py-3` | `rounded-2xl` |

### 5. Icon Sizing (`lucide-react`)

- Inside badges, pills, and compact table row buttons: `size={12}`
- Inside compact icon buttons (`.dxc-btn-icon-sm`): `size={14}`–`16`
- Inside standard buttons (`.dxc-btn-*`), nav items, and form labels: `size={16}`
- Inside search boxes, standard icon buttons (`.dxc-btn-icon`), and table/card header badges: `size={16}`–`18`
- Inside page/hero headers or empty-state icons: `size={20}`–`24` (empty-state illustrations up to `32`–`48`)

### 6. Component-Specific Standards (Tables, Sidebar, Tabs, Pills, Dialogs, Forms)

| Component Area | Element | Required Font Size / Weight | Sizing, Padding & Radius | Canonical Class / Component |
| :--- | :--- | :--- | :--- | :--- |
| **Tables** (`DataTable`) | Card Title / Subtitle | Title `text-sm font-bold`, subtitle `text-xs` | Header `px-4 py-3.5`, icon badge `h-8 w-8 rounded-lg` | `DataTable` props (`title`, `subtitle`, `icon`) |
| | Header (`<th>`) | `text-xs font-bold uppercase tracking-wider` | `px-4 py-3`, `whitespace-nowrap` | `.dxc-table-th` |
| | Body Cells (`<td>`) | `text-xs` (`font-mono` for IDs/LSNs/hashes) | `px-4 py-3`, `align-middle` | `DataTable` default (`.dxc-table-tr`) |
| | Empty State / Pagination | `text-xs` (`tabular-nums` for counts) | `px-4 py-3` bar, empty `py-8 px-4` | `DataTable` (`paginated`, `emptyMessage`) |
| | Row Actions | `text-xs font-medium`, icon `size={12}` | `px-2.5 py-1 rounded-md`, column `align: 'right'` | Compact action buttons |
| **Sidebar** (`Sidebar`) | Brand Name | `text-xl font-bold tracking-tight` | Header `h-16 px-5`, logo box `w-9 h-9 rounded-xl` | `Sidebar.jsx` |
| | Section Heading | `text-xs font-bold uppercase tracking-[0.14em]` | `px-3 mt-4 mb-1.5` | `.dxc-sidebar-section` |
| | Nav Item | `text-sm font-medium` (active `font-semibold`) | `min-h-[38px] px-3 py-1.5 rounded-lg gap-2.5`, icon `size={18}` | `.dxc-nav-item` |
| | Alert / Edition Pill | `text-xs font-bold tabular-nums` (avoid `<12px` in new UI) | `min-w-[20px] h-5 px-1.5 rounded-full` | `.sidebar-alert-pill` |
| **Tabs** (`ServiceViewTabs`) | Page / Service Tab Bar | `text-sm font-semibold tracking-wide` | `min-h-[40px] px-3.5 py-2 border-b-2 whitespace-nowrap` | `ServiceViewTabs` (`.dxc-service-tab-btn`) |
| | Segmented / Card Header Tabs | `text-xs font-semibold` | `min-h-[30px] px-2.5 py-1 rounded-md gap-1.5` | `DataTable` `headerTabs` |
| **Pills & Badges** | Status Badge | `text-xs font-semibold tracking-wide` (uppercase) | `px-2 py-0.5 rounded-md border`, optional dot `w-1.5 h-1.5` | `StatusBadge` / `.dxc-badge-*` |
| | Metadata Pill (Project / K8s) | `text-xs font-semibold` | `px-2.5 py-0.5 rounded-full border gap-1.5`, icon `size={12}` | `dxc-project-pill` / `dxc-k8s-pill` |
| **Dialogs & Modals** | Modal Frame | — | `rounded-[24px]`, default `max-w-4xl` (`max-w-lg` for confirms) | `Modal` (`.dxc-modal`) |
| | Modal Header Title / Close | `text-lg sm:text-xl font-bold tracking-tight` | `px-4 py-3 sm:px-6 sm:py-4`, close icon `size={20}`–`24` | `Modal.jsx` |
| | Modal Body / Confirm Copy | Body `text-sm` (`leading-relaxed`) | `p-4 sm:p-6`, `max-h-[85vh] sm:max-h-[80vh] overflow-y-auto` | `Modal.jsx` / `ResourceConfirmModal.jsx` |
| **Forms** (`DynamicForm`) | Fieldset / Section Title | `text-base font-semibold` | Card padding `p-4 sm:p-5 rounded-2xl` | `PanelCard` / fieldset wrapper |
| | Field Label | `text-sm font-semibold tracking-wide` | `px-1` | `.dxc-label` |
| | Inputs & Selects | `text-sm` | `h-[42px]` (`minHeight: '42px'`), `px-3.5`–`px-4 rounded-xl` | `.dxc-input`, `InputWidget`, `getSelectStyles()` |
| | Helper / Error Text | `text-xs` (`text-rose-500` for errors) | `mt-1 px-1` | Inline field feedback |
| | Form Action Bar | `text-sm font-semibold`, icon `size={16}` | `min-h-[38px] px-4 py-2 rounded-xl`, `gap-2`–`3` | `.dxc-btn-primary` / `.dxc-btn-secondary` |
| **Page Headers** | Page Title / Subtitle | Title `text-lg sm:text-xl font-bold`, subtitle `text-sm` | `pb-3 border-b gap-3` | `PageLayout` (`.dxc-page-header`) |

### 7. Consistency Rules

1. **Always check `frontend/src/index.css` first** before writing raw Tailwind size/padding classes on buttons, inputs, badges, tabs, modals, or cards.
2. **Never use arbitrary tiny fonts** (`text-[9px]`, `text-[10px]`, `text-[11px]`) in new or updated UI; floor is `text-xs` (`12px`).
3. **Never mix button heights in the same toolbar**; all peer buttons in a header/footer/form bar should share `.dxc-btn-primary` / `.dxc-btn-secondary` / `.dxc-btn-danger` (`min-h-[38px]`).
4. **Never mix input heights in the same form**; align text inputs (`.dxc-input`, `InputWidget`) and selects (`getSelectStyles()`) at `42px` height and `rounded-xl`. For native `<input>` / `<select>` elements using `.dxc-input`, explicitly pass `h-[42px] px-3.5`.
5. **Always pass `px-4 py-2 whitespace-nowrap` on `.dxc-btn-primary`, `.dxc-btn-secondary`, and `.dxc-btn-danger`** so buttons never render with collapsed horizontal padding or wrapped labels.
6. **Always design for both light and dark modes**: Never use dark-only color tokens bare (e.g., `text-sky-300`, `text-sky-400`, `text-rose-300`, `text-indigo-300`, `text-slate-400`, `bg-sky-500/20`, `border-slate-700`). Always pair high-contrast light-mode classes with `dark:` variants (e.g., `text-blue-700 dark:text-sky-300`, `text-rose-700 dark:text-rose-300`, `text-slate-600 dark:text-slate-400`, `bg-white dark:bg-sky-500/20`, `border-slate-200 dark:border-slate-700`).
7. **Stack form labels cleanly**: Add `block` to `.dxc-label` when followed by non-full-width controls such as segmented toggle groups so the label does not sit inline next to the control.
8. **Match exact shared component prop contracts**:
   - `PanelCard`: `icon` takes a **component reference** (`icon={ShieldCheck}`), right header slot is `headerRight`.
   - `DataTable`: `icon` takes a **JSX element** (`icon={<Layers size={16} />}`), right header slot is `headerActions`, `rowKey` takes a **function** (`rowKey={(row) => row.id}`).
   - `StatusBadge`: pass display text via the `label` prop (`<StatusBadge status="online" label="Enabled" />`), not `children`.
