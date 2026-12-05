---
name: Citadel Service Overview
description: Guide for enabling and customizing the Service Overview tab (pods, citadel-probe port health, CPU/RAM/storage usage, and Alertmanager/Prometheus alerts) for Citadel platform services.
---
# Citadel Service Overview

The Service Overview tab provides a unified operational view for deployed platform services:
- **Pods**: Phase, readiness (`ready/total`), restarts, node, pod IP, and age.
- **Services & Port Health**: Kubernetes Services and TCP ports actively probed from inside the project namespace using `citadel-probe` (`POST /api/v1/probe/tcp`).
- **Resource Usage**: CPU (cores), Memory (GiB), and Storage/PVCs (GiB) live utilization vs. requested/limit/capacity (via Prometheus, with `metrics.k8s.io` fallback for CPU/RAM).
- **Alerts**: Active/firing/suppressed alerts from Alertmanager (`/api/v2/alerts`), with fallback to Prometheus (`/api/v1/alerts`).

---

## 1. Backend Implementation

`PlatformService` in `backend/src/citadel/platform_service/base.py` automatically registers:
```
GET /api/v1/platform/{service}/{id}/_overview?refresh=false
```
which delegates to `collect_platform_overview(...)` in `backend/src/citadel/platform_service/overview.py` (with a 5-second Redis cache).

### Customizing `overview_spec` for a Platform Service

By default, `PlatformService.overview_spec(self, model)` uses `app.kubernetes.io/instance={model.name}` and ArgoCD `Application.status.resources` discovery. For operator-managed services (e.g. CloudNativePG, Strimzi, NiFiKop, Doris) that use custom labels or create extra services, override `overview_spec` in `service.py`:

```python
from citadel.platform_service.overview import ServiceOverviewSpec

async def overview_spec(self, model: MyPlatform) -> ServiceOverviewSpec:
    service_names = [f"{model.name}-primary"]
    if model.enable_loadbalancer:
        service_names.append(f"{model.name}-lb")

    return ServiceOverviewSpec(
        pod_label_selectors=[f"my-operator.io/cluster={model.name}"],
        service_names=service_names,
        pvc_label_selectors=[f"my-operator.io/cluster={model.name}"],
        discover_from_argocd=True,
        alert_match_names=[model.name],
    )
```

### `ServiceOverviewSpec` Fields
- `pod_label_selectors`: Label selectors to list Pods in the project namespace (deduplicated by pod name).
- `service_label_selectors`: Label selectors to list Services in the project namespace.
- `service_names`: Explicit Service names to read in the project namespace.
- `pvc_label_selectors`: Label selectors to list PVCs in the project namespace.
- `pvc_names`: Explicit PVC names to read in the project namespace.
- `discover_from_argocd`: When `True`, inspects ArgoCD `Application` (`argocd/{model.name}`) `status.resources` to auto-discover `Service` and `PersistentVolumeClaim` resources.
- `alert_match_names`: Extra tokens matched against Alertmanager/Prometheus alert labels (`pod`, `service`, `persistentvolumeclaim`, `cluster`, `instance`, `job`, etc.) within the service's namespace.

---

## 2. Frontend Implementation

`PlatformServiceView` (`frontend/src/components/PlatformServiceView.jsx`) automatically renders the **Overview** tab (`ServiceOverviewTab`) whenever `entityPath` and `platformId` are provided.

To make **Overview** the default landing tab for a specific platform service, set `initialTab = 'overview'` in its `ServiceView.jsx`:

```jsx
const ServiceView = ({
    darkMode,
    selectedPlatformId,
    selectedPlatform,
    onBack,
    initialTab = 'overview',
    myPlatform,
}) => {
    return (
        <PlatformServiceView
            ...
            initialTab={initialTab}
            entityPath="/platform/my-platform"
        />
    );
};
```

Ensure `entityPath` is passed to `PlatformServiceView` so `ServiceOverviewTab` can fetch `${entityPath}/${platformId}/_overview`.

---

## 3. Verification Checklist

1. Add/update unit tests in `backend/tests/platform_service/test_platform_overview.py` to verify `overview_spec` for the service.
2. Run backend tests:
   ```bash
   uv run --package citadel pytest backend/tests/platform_service/
   ```
3. Run frontend linting:
   ```bash
   cd frontend && npm run lint
   ```
