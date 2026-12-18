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
