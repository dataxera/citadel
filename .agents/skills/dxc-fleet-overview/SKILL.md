---
name: Citadel Fleet Overview
description: Checklist for registering new platform services and cluster core integrations in the Fleet Overview backend aggregator and frontend dashboard.
---
# Citadel Fleet Overview

Whenever you add a new **Platform Service** or **Cluster Core Integration** to Citadel, you must register it in Fleet Overview so system administrators see its health, status counts, and action-required alerts on `/`.

---

## 1. Adding a New Platform Service

### Backend (`backend/src/citadel/service/fleet/service.py`)
1. Import the new service's model and state model (inheriting `PlatformBase` and `PlatformStateBase`) at the top of `backend/src/citadel/service/fleet/service.py`.
2. Add an entry to `PLATFORM_REGISTRY`:
   ```python
   {
       "key": "my_service",
       "label": "My Service",
       "route": "/platform/my-service",
       "model": MyServicePlatform,
       "state_model": MyServicePlatformState,
   },
   ```
   - `route` must match the frontend route so Action Required items and Platform Health Matrix cards navigate to `/platform/my-service` and `/platform/my-service/{id}`.

### Frontend (`frontend/src/pages/HomePage.jsx`)
1. Import the matching Lucide icon at the top of `frontend/src/pages/HomePage.jsx`.
2. Add the icon and badge color entry to `PLATFORM_META` keyed by the same `key` used in `PLATFORM_REGISTRY`:
   ```jsx
   my_service: { icon: Server, color: 'text-emerald-500 bg-emerald-500/10' },
   ```

---

## 2. Adding a New Cluster Core Integration

If you add a new cluster-level operator/integration to `K8sClusterStatus` and `K8sClusterService`:
1. Add its `(key, display_label, installed_field)` tuple to `CORE_INTEGRATIONS` in `backend/src/citadel/service/fleet/service.py` (matching `CORE_INTEGRATIONS_CONFIG` in `frontend/src/pages/k8s_clusters/coreIntegrations.js`):
   ```python
   ("my_operator", "My Operator", "my_operator_installed"),
   ```
   This ensures `needs_sync` and the Fleet Overview **Action Required** queue flag clusters missing the integration or reporting an error.

---

## 3. Verification Checklist

1. Update `backend/tests/service/test_fleet_overview.py` (for example, `test_fleet_overview_empty` asserts `len(data["platforms"]) == len(PLATFORM_REGISTRY)`).
2. Run backend tests:
   ```bash
   uv run --package citadel pytest backend/tests/service/test_fleet_overview.py
   ```
3. Run frontend lint and tests:
   ```bash
   cd frontend && npm run lint && npm test
   ```
