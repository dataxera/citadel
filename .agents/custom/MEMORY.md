# Agent Memory / Lessons Learned

## NiFiKop: JKS Secret Cleanup on Decommission (2026-06-25)

When NiFiKop uses `sslSecrets.create: true` with an external `issuerRef`, the `FinalizePKI` 
function does NOT clean up the per-node JKS password secrets (e.g., `{name}-0-server-certificate`).
These secrets must be manually deleted before redeploying a NiFiCluster with the same name.

Symptoms of stale JKS secrets: 
- `"could not create secret with jks password: secrets already exists"`
- `"failed to decode x509 certificate from PEM"` (cascading error)

Fix: `kubectl delete secret {nifi-name}-{nodeId}-server-certificate -n {namespace}`

## Force Decommission vs Active Service Dependencies (2026-10-26)

Force decommission (`force=True`) is intended to bypass Kubernetes cluster communication issues (unreachable cluster or cluster resource deletion errors), but it MUST NOT bypass the dependency check when there are still active/deployed running services depending on this service. Decommissioning a dependency while consumers are still running orphans the consumers and prevents them from rendering manifests or decommissioning cleanly. Only when dependent services are inactive (`active=False`) or already decommissioned should decommissioning proceed.

## Container Management: start.sh and stop.sh (2026-11-15)

Always use `./stop.sh` and `./start.sh` in the project root to stop and start the local development containers rather than manual `docker compose` or `docker compose restart` commands.
- `./stop.sh`: invokes `docker compose --profile=app down` ensuring all profiled services (`web`, `worker`, `scheduler`, `frontend`, `proxy`, `migrate`) are cleanly brought down.
- `./start.sh`: invokes `docker compose --profile=app up -d` ensuring the full stack and migration checks run properly.

## Always Use `S3LocationWidget` for S3 Storage + Bucket/Path Inputs (2026-12-10)

Whenever a frontend form or wizard step (including custom forms and Quickstart Blueprint Wizard steps outside `DynamicForm`) needs an S3 storage connection plus an S3 bucket/path URI (`s3://bucket/prefix`), always use `S3LocationWidget` (`frontend/src/components/form_widgets/S3LocationWidget.jsx`) instead of a plain text input. It provides S3 storage selection, live bucket dropdowns, and directory prefix autocomplete.

## FoundationDB Operator: Do Not Put `foundationdb.org/fdb-cluster-name` on Non-Operator Pods (2026-12-20)

`fdb-kubernetes-operator` selects cluster member pods via `foundationdb.org/fdb-cluster-name=<cluster-name>` and expects every matching pod to carry a valid `foundationdb.org/fdb-process-group-id` label. Putting `foundationdb.org/fdb-cluster-name` on auxiliary pods (such as `dr-agent` Deployments or backup Jobs) creates a phantom process group with an empty `processGroupID` and crashes `controllers.addProcessGroups` with `could not parse process group ID `, preventing cluster initialization (`ProcessGroups: 0/N`). Use `app.kubernetes.io/instance` and Citadel-specific labels (e.g. `citadel.dataxera.com/fdb-dr-agent`) instead, and add those to `overview_spec().pod_label_selectors`.

## Frontend Styling: Button Padding, Light/Dark Contrast & Shared Component Props (2027-01-01)

- Always pass `px-4 py-2 whitespace-nowrap` explicitly on `.dxc-btn-primary`, `.dxc-btn-secondary`, and `.dxc-btn-danger` — without it, button horizontal padding collapses in Tailwind v4 and text touches the borders.
- Always pair light-mode and dark-mode contrast classes (`text-blue-700 dark:text-sky-300`, `text-rose-700 dark:text-rose-300`, `text-slate-600 dark:text-slate-400`, `border-slate-200 dark:border-slate-700`) — never use dark-only tokens bare (e.g. `bg-sky-500/20 text-sky-300` is unreadable in light mode).
- Add `block` to `.dxc-label` above segmented toggles and `h-[42px] px-3.5` on native `.dxc-input` `<input>`/`<select>` elements.
- Shared component prop contracts: `PanelCard` (`icon={Comp}`, `headerRight`), `DataTable` (`icon={<Comp size={16} />}`, `headerActions`, `rowKey={(r) => r.id}`), `StatusBadge` (`label="..."`, not `children`).
