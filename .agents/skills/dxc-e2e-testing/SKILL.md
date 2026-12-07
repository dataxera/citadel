---
name: Citadel E2E Testing
description: Guide for building, running, and troubleshooting Tier 2 (Playwright/Docker Compose) and Tier 3 (real Kubernetes) E2E tests in Citadel.
---
# Citadel E2E Testing

Citadel's end-to-end tests are split into two tiers orchestrated by `run-e2e-tests.sh` against `docker-compose.e2e.yml`.

## 1. Test Tiers & Locations

- **Tier 2 (`frontend/e2e/*.spec.js`)**: Playwright browser + API tests against `docker-compose.e2e.yml` (`web`, `worker`, `scheduler`, `proxy`, `frontend`, `db`, `redis`, `seaweedfs`, `mailpit`, `gitea`, `dex`). No Kubernetes cluster is required; blueprint tests use `deploy_immediately: false`.
  - `frontend/playwright.config.js` must keep `workers: 1` so specs do not race on first-admin registration against the shared live database.
  - Reuse `loginAsAdmin(page)` from `frontend/e2e/helpers.js`.
- **Tier 3 (`backend/e2e_k8s/*.py`)**: `pytest` suite against the live Tier 2 API stack + a real `kubectl` cluster (`KUBECONFIG` or `~/.kube/config`).
  - `backend/e2e_k8s/test_real_k8s_lifecycle.py`: individual platform service lifecycles (`custom_app`, `pgsql`, `hive_metastore`, `trino`, `superset`, `airflow`, `kafka`, `nifi`, `doris`).
  - `backend/e2e_k8s/test_blueprint_lifecycle.py`: full `DataPlatform` blueprint lifecycles (`managed-postgresql`, `sql-lakehouse`, `analytical-warehouse`, `batch-orchestration`, `data-engineering`, `realtime-streaming`).

## 2. Running & Filtering Tests

```bash
# Tier 2 only (default)
./run-e2e-tests.sh --tier2

# Tier 3 only (starts docker-compose.e2e.yml + runs pytest backend/e2e_k8s)
./run-e2e-tests.sh --tier3

# Filter a specific test or blueprint
./run-e2e-tests.sh --tier3 -k sql-lakehouse
./run-e2e-tests.sh --tier2 -k "provisions all 6 blueprints"

# Pass extra runner arguments after --
./run-e2e-tests.sh --tier3 -- -k "superset or trino" -x -s

# Clean up orphaned citadel-e2e-* namespaces, AppProjects, and ArgoCD Applications
./scripts/cleanup-e2e-k8s.sh
```

## 3. Rules for Writing New E2E Tests

1. **Background Poller**: `CITADEL_ENABLE_BACKGROUND_POLLER` defaults to `True` (disabled only in `docker-compose.yml` for local UI dev) so Celery Beat runs `poll_all_platforms` and `poll_all_k8s_clusters` every 30s without a browser open.
2. **Project & Stack Readiness**:
   - Use `e2e_cluster_and_project` in `backend/e2e_k8s/conftest.py`. It attaches `stack_id` from `GET /api/v1/stacks` and polls `GET /projects/{id}/_state` until `sync_state.status == "completed"` before starting deployments so `AppProject` exists in ArgoCD.
3. **In-Cluster Test Dependencies (No Public URLs)**:
   - Any test dependency needed by Kubernetes pods (e.g., Git repo for Airflow `git-sync`, S3 object storage for Hive Metastore/Airflow) must be deployed inside the `citadel-e2e-*` namespace and deleted on teardown — never rely on external/public URLs or Docker Compose hostnames (`http://gitea:3000`, `http://seaweedfs:8333`).
   - `e2e_git_repo` and `e2e_s3_storage` in `backend/e2e_k8s/conftest.py` deploy ephemeral in-cluster `e2e-git` (`gitea/gitea:1.22-rootless` for Smart HTTP `--depth=1` clones) and `e2e-s3` (`chrislusf/seaweedfs:3.80`) Services in the test namespace and clean them up in `finally`.
4. **Name & FQDN Length Limits**:
   - `Project.k8s_namespace` is capped at 22 chars, `BlueprintProvisionRequest.name_prefix` at 12 chars (`^[a-z0-9][a-z0-9-]{0,11}$`), and `{{ name }}.{{ namespace }}.svc.cluster.local` at 64 bytes (X.509 `commonName` limit). Keep E2E prefixes short (e.g., `bp-{short_bp}-{run_id[:4]}`).
5. **Dual-Signal Polling & Timeouts**:
   - Never wait blindly on Citadel `/_state` or `/_status` alone. Use `check_pods_ready(namespace, name_prefixes)` alongside API polling so:
     - If all K8s pods are `Running & Ready` for `E2E_POD_READY_GRACE_SECONDS` (default `60`s) while Citadel still hasn't reported `online`, the test fails fast with both pod summaries and `last_state`/`last_status`.
     - If `deploy_state.status` is `"error"` or `"failed"`, the test fails immediately.
   - `_hard_test_timeout` (`SIGALRM`, `E2E_TEST_TIMEOUT=900`s), `E2E_DEPLOY_TIMEOUT`, and `E2E_DECOMMISSION_TIMEOUT` (`360`s) prevent infinite hangs.
6. **Always Clean Up in `finally`**:
   - Decommission via `decommission_and_delete_service(...)` or `POST /data-platforms/{id}/_decommission`, poll until offline/404, then `DELETE` the resource and `DataPlatform` records.

## 4. Troubleshooting Playbook

- **No pods created in `citadel-e2e-*` namespace**:
  - Check `kubectl get app -n argocd -o custom-columns=NAME:.metadata.name,SYNC:.status.sync.status,COND:.status.conditions[0].message`:
    - `Application referencing project ... which does not exist`: `deploy_data_platform_task` ran before `sync_project_integration_task` created the `AppProject`.
    - `ComparisonError` (`object required`): invalid Helm `repoURL` (e.g. `oci://.../chart` combined with `chart:` instead of `ghcr.io/.../charts`).
- **Pod stuck `Pending` / `Unschedulable`**:
  - Check `pods=[...]` in the timeout error or `kubectl describe pod`:
    - `not enough free storage`: check Helm chart persistence defaults (e.g. Apache Airflow chart defaults to 100Gi PVCs on `workers.celery` and `triggerer` unless `persistence.enabled: false` or sized down).
    - `Init:ContainerCreating` / `git-sync`: verify `git_repo` URL/branch/subpath is reachable from the K8s node.
- **Pods `Running & Ready`, but Citadel reports `outdated` (`Config outdated`)**:
  - Check `has_argo_source_drift()` in `backend/src/citadel/fw/argocd_drift.py`. Ensure `render_manifests()` / `template_vars()` is **deterministic** across repeated calls (e.g., no random `bcrypt.gensalt()` on every render).
- **Decommission hangs (`pods` never receive stop instruction)**:
  - Check `kubectl get app <name> -n argocd -o jsonpath='{.status.operationState}'`:
    - If `operationState.phase == "Running"` (e.g., a `PostSync` hook like `superset-init-db` is still running), ArgoCD blocks `resources-finalizer.argocd.argoproj.io`. Ensure the service poller keeps status `pending` while `operationState.phase in ("Running", "Terminating")` and `decommission` patches `{"operation": None}` on `Application` before `delete`.
  - Check `worker` logs for `deploy_data_platform_task` holding the worker if a service was decommissioned mid-deploy.
- **Stale `e2e-*` pods reappear after `kubectl delete ns`**:
  - ArgoCD Applications in `argocd` namespace have `CreateNamespace=true` + `selfHeal: true`. Always run `./scripts/cleanup-e2e-k8s.sh` (which matches Applications by `.spec.destination.namespace`, clears finalizers, and deletes them before deleting `AppProject` and namespaces).
