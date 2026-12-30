---
name: Citadel Tech Preview Badge
description: How to mark a platform service or frontend module as Tech Preview using TechPreviewBanner or PlatformResourcePage's techPreview prop.
---
# Citadel Tech Preview Badge

Use `TechPreviewBanner` (`frontend/src/components/TechPreviewBanner.jsx`) to display a compact **Tech Preview** pill badge on the listing page of any platform service or frontend module that is still in Tech Preview.

## Which Pattern to Use

### 1. Platform Services (using `PlatformResourcePage`)

Pass the `techPreview` boolean prop directly to `PlatformResourcePage` (`frontend/src/components/PlatformResourcePage.jsx`). `PlatformResourcePage` automatically renders `<TechPreviewBanner serviceLabel={props.serviceLabel || listTitle} />` above `<ListingView />`.

Example (`frontend/src/pages/doris_disaggregated/Page.jsx`, `frontend/src/pages/foundationdb/Page.jsx`):

```jsx
<PlatformResourcePage
    useResourceHook={useDorisDisaggregated}
    resourcePropName="doris"
    basePath="/platform/doris-disaggregated"
    ListingView={ListingView}
    ServiceView={ServiceView}
    icon={Database}
    listTitle="Apache Doris (Disaggregated)"
    createTitle="Provision Disaggregated Doris Cluster"
    serviceLabel="Apache Doris (Disaggregated)"
    notFoundTitle="Apache Doris (Disaggregated) Cluster Not Found"
    techPreview
/>
```

### 2. Standard / Non-Platform Modules (using `GenericListingView` or custom `ListingView`)

Import `TechPreviewBanner` and render it in a React fragment (`<>...</>`) immediately above the listing view on the listing branch of the module's `Page.jsx`. Do **not** wrap the create or detail routes unless explicitly requested.

Example (`frontend/src/pages/trusted_certs/Page.jsx`, `frontend/src/pages/backup/doris/Page.jsx`, `frontend/src/pages/backup/nifi/Page.jsx`, `frontend/src/pages/backup/pgsql/Page.jsx`):

```jsx
import TechPreviewBanner from '../../components/TechPreviewBanner';

// Inside the listing return branch of Page.jsx:
return (
    <>
        <TechPreviewBanner serviceLabel="Trusted Certificates" />
        <ListingView
            darkMode={darkMode}
            selectedProject={selectedProject}
            certsHook={certsHook}
            onSelectCert={handleSelectCert}
        />
    </>
);
```

## Props

`TechPreviewBanner` accepts a single optional prop:

| Prop | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `serviceLabel` | `string` | `undefined` | Human-readable module/service name used in the tooltip `title` attribute (`"${serviceLabel} is in Tech Preview"`). Defaults to `'Tech Preview'` when omitted. |

## Conventions

- **Consistent placement**: Always render the badge at the top of the **listing view** (not inside the sidebar, command palette, or individual card rows) so it stays consistent across all Tech Preview modules.
- **Keep the shared component minimal**: Reuse `TechPreviewBanner` as-is (`id="platform-tech-preview-banner"`, `role="status"`, violet pill badge with `FlaskConical` icon) instead of hand-rolling inline pill markup.
- **Do not duplicate**: Never render `<TechPreviewBanner />` manually inside a page that already passes `techPreview` to `PlatformResourcePage`.

## Verification

After marking a module as Tech Preview, run:

```bash
npm --prefix frontend run lint
npm --prefix frontend test -- --run src/components/__tests__/TechPreviewBanner.test.jsx
```

If the module has its own page/view tests, include them in the `vitest` run as well.
