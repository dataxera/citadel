---
trigger: always_on
description: Constitution for this project
---

# Citadel Project Constitution

This document serves as the "constitution" for the Citadel project. It defines the core principles, technical standards, and development workflows that all developers and AI agents must follow to maintain consistency, security, and quality across the codebase.

---

## 1. Vision & Objectives

Citadel is a management tool for deploying data platform components on Kubernetes. It provides a metadata layer to manage core data warehousing, data lake, and AI platform components.

### Core Objectives:
- **Component Deployment**: Automate the deployment of data platform components (PostgreSQL, Kafka, Trino, Airflow, etc.) on Kubernetes using ArgoCD.
- **Metadata Management**: Provide a centralized layer for managing:
  - Projects (logical groupings of components).
  - Data sources and their authentication.
  - S3 connections.
  - AI model API connections (e.g., Gemini, OpenAI).
  - Knowledge Bases (storing knowledge for AI agents).
  - AI Agents (utilizing Knowledge Bases).
  - Ingestion jobs and their scheduling.
  - Kubernetes clusters and their kubeconfig.
- **Security**: Implement robust authentication based on OIDC and secure handling of sensitive data.
- **Unified Interface**: Provide a seamless experience between the backend API and the React frontend.

---

## 2. Technical Stack

- **Backend**: FastAPI (Python 3.11+)
- **ORM/Database**: SQLModel (SQLAlchemy 2.0 based)
- **Environment Management**: `uv`
- **Frontend**: React (Targeting Web/Desktop)
- **Orchestration**: Kubernetes, ArgoCD
- **Testing**: `pytest` (Backend), React test framework (Frontend)

---

## 3. Core Principles

- **Prioritize Backend**: Backend rules and data structures take precedence. Frontend implementation must match backend expectations.
- **Prefer Async**: The backend architecture is built around Python's `asyncio`. Use `async` for all I/O bound operations.
- **Test-Driven Development (TDD)**: Always start feature development by writing backend unit tests. Features are not complete until tests pass. Whenever making fixes in backend, update
the tests first before implementing the fixes.
- **Strict Data Handling**: Sensitive fields (passports, tokens, secret keys) must never be exposed in plain text via the API.

---

## 4. Backend Development Standards

### API Specification (JSON:API)
- Responses must follow **JSON:API 1.1** specification as much as possible.
- Error responses must use a structured format:
  ```python
  class ValidationErrorDetail(pydantic.BaseModel):
      msg: str
      type: str
      loc: list[str]

  class Error(pydantic.BaseModel):
      status: str
      type: str
      detail: str | list[ValidationErrorDetail]
  ```

### CRUD Naming & Routing
- Base prefixes:
  - Standard services: `/api/v1/{service_name}`
  - Platform deployment services: `/api/v1/platform/{service_name}`
- Endpoints:
  - `POST {base_prefix}`: Create
  - `GET {base_prefix}/{id}`: Read
  - `PUT {base_prefix}/{id}`: Update
  - `DELETE {base_prefix}/{id}`: Delete
  - `GET {base_prefix}`: Search/List (with pagination in `meta`)
- **Custom Views**: Must be prefixed with `_` to differentiate from collection resources or ID-based resources.
  - Collection-centric: `{base_prefix}/_{view_name}` (e.g., `/api/v1/service/_test-connection`)
  - Model-centric: `{base_prefix}/{id}/_{view_name}` (e.g., `/api/v1/platform/pgsql/{id}/_deploy`)
- **Standard Platform Actions**: For platform services, use `_deploy` and `_decommission` for deployment operations.

### Model Definitions
- Use `SQLModel` for all database-backed models.
- Implement field immutability where necessary (e.g., `project_id` or `name` should often be immutable after creation).
- **Form Metadata**: Backend models should specify UI metadata via `sa_column_kwargs` or custom attributes if available:
  - `order`: Integer to control field display sequence (e.g., `project_id` = 1, `name` = 2).
  - `column_span`: Control width in the form layout (e.g., `description` might span full width).
  - `label`: Override the default field name for UI display.
- **Deployment Status**: Platform components should use a state table inheriting from `PlatformStateBase` with `status` (bool) and `active` (bool) columns.
- **Templates**: Kubernetes manifests should use the `.yml.j2` extension (Jinja2).
- **Timezones**: Always use timezone-aware columns in database models.
- **Service**: Always refer to backend/src/citadel/fw/service.py to know how to handle services
- **Widget Label**: In backend model widget provider, for relationship fields that name ends with "ID", use a label that does not include the "ID" text . Eg: "Project ID" should be shown as "Project", "K8S Cluster ID" should be shown as "K8S Cluster" and so on
- **S3 Path Selection Widget**: For any form of S3 storage + bucket/path selection (e.g. backup destinations, warehouse dirs, storage roots), backend `widgets()` MUST use `"type": "s3-location"` with `"storage_field": "s3_storage_id"`, `"merged_fields": ["s3_storage_id"]`, `"scheme"` (e.g. `"s3"` or `"s3a"`), and `"column_span": 2`. Never use plain text inputs, separate `s3_bucket`/`s3_prefix` fields, or unsupported types like `"s3_uri"`.

### Code Quality & Deprecations
- If a deprecation warning appear in backend for newly written work, rectify the warning. ideally there should not be any deprecation warning for newly created work. Granted, sometimes it is not feasible (require major changes), if that happens, advise the developer accordingly
- Python imports MUST ALWAYS be at the top of the file. Get permission if you have to put inside functions / classes and there are no other choice.
- Avoid doing in-function imports. Import must always be at top of file 
  unless trying to workaround circular import, or when writing function
  for pickling (eg: pyspark udf, multiprocessing)

### Function documentation
- All generated functions must have docstring describing what the function is doing

---

## 5. Security & Sensitive Data

### Encrypted Fields
- Encrypted fields in the backend must be redacted when returned via GET endpoints. Use the literal string `__REDACTED__`.
- **Updating Encrypted Fields**:
  - To keep the existing value, provide `__REDACTED__` as input.
  - To clear the field, provide `__CLEAR__` as input (backend will set to an empty string).
  - Any other value will be treated as a new value and encrypted.

---

## 6. Frontend Development Standards

### UI/UX Consistency
- **Dynamic Forms**: Use `DynamicForm` for standard CRUD operations and simple data entry. It supports:
  - Automatic rendering from backend JSON schema.
  - Field ordering and column spanning.
  - Label overrides from backend metadata.
- **Custom Forms**: Implement a **Custom Form** (e.g., using `LargeDialog` / `Modal`) if a form requires:
  - Conditional field display (logic-based visibility).
  - Complex validation beyond basic types.
  - Multi-step logic or non-standard submission formats.
  - Specialized widgets not supported by `DynamicForm`.
- **Naming**: Custom view paths in frontend providers must match the `_` prefix used in the backend.
- **Identifier**: Key elements such as buttons, meaningful div, cards, and tables should have a semantic identifier (`id`) or class name applied to it.

### Mandatory Reusable UI Widgets
Always reuse Citadel's shared components and `form_widgets/` instead of hand-rolling raw HTML elements or duplicate UI patterns:
- **Tables (`DataTable`)**: Whenever creating or refactoring any tabular display in the frontend, **MUST use `DataTable`** (`frontend/src/components/DataTable.jsx`) instead of raw `<table>`, `<thead>`, `<tbody>`, or custom pagination bars.
  - Place headings and descriptions inside `title`, `subtitle`, `icon`, and `showCount` props rather than separate headings above the table.
  - Always pass a semantic `id` prop (pagination control IDs are derived automatically).
  - Use a stable `rowKey`, align action columns with `align: 'right'`, and enable `paginated` for unbounded or potentially long lists.
  - See [dxc-datatable](file:///home/izhar/Projects/mindweaver/.agents/skills/dxc-datatable/SKILL.md) for full props and examples.
- **S3 Path Selection (`S3LocationWidget`)**: Whenever any frontend form, settings tab, or wizard step (whether via `DynamicForm` with `type: "s3-location"` or a custom form) needs S3 storage + bucket/path selection, **MUST use `S3LocationWidget`** (`frontend/src/components/form_widgets/S3LocationWidget.jsx`). Never use plain text inputs or separate `s3_bucket`/`s3_prefix` fields.
- **Resource Cards (`ResourceCard`)**: Use `ResourceCard` (`frontend/src/components/ResourceCard.jsx`) for card-based resource displays (enforced by `.agents/rules/frontend.md`).
- **Form Widgets (`frontend/src/components/form_widgets/`)**: Reuse existing form widgets rather than building ad-hoc inputs — e.g., `KeyValueWidget`, `SecretKeyValueWidget`, `PortMappingsWidget`, `AuthRoleMappingWidget`, `DataPlatformServicesWidget`, `RelationshipWidget`, `PasswordWidget`, `RangeWidget`, `SelectWidget`, `BooleanWidget`, `InputWidget`, `TextAreaWidget`.
- **Shared Operational & Layout Components**: Prefer existing components for standard UI chrome — `PageLayout`, `PanelCard`, `StatusBadge`, `PodsTable`, `StoragePvcsTable`, `SyncProgressAccordion`, `MultiStepTaskWidget`, `WizardStepper`, `ResourceCreatePage`, `PlatformResourcePage`, `PlatformServiceView`, `ConfigServiceView`, `GenericListingView`, and `service_tabs/` (`ServiceOverviewTab`, `ConfigurationTab`, `ConnectionTab`, `AdministrativeTab`, `VersionHistoryTab`, `ServiceDetailHeader`, `ServiceViewTabs`).

### Mandatory Styling, Typography & Sizing Standards
Always use Citadel's canonical design tokens in `frontend/src/index.css` and `frontend/src/components/form_widgets/widgetStyles.js` (full tables in [dxc-frontend](file:///home/izhar/Projects/mindweaver/.agents/skills/dxc-frontend/SKILL.md)):
- **Font Sizes (Minimum `12px`)**: Never use `text-[9px]`, `text-[10px]`, or `text-[11px]` in new/updated UI. Use `text-xs` (12px) for badges/pills/helper text/table headers & cells, `text-sm` (14px) for body/inputs/labels/buttons/nav/tabs, `text-base`–`text-lg` (16–18px) for section/card headings, and `text-lg sm:text-xl` (18–20px) for page and modal titles.
- **Tables (`DataTable`)**: Title `text-sm font-bold`, subtitle `text-xs`, `.dxc-table-th` headers (`text-xs font-bold uppercase tracking-wider px-4 py-3`), body cells `text-xs px-4 py-3` (`font-mono` for IDs/LSNs), row actions `text-xs` with `size={12}` icons and `align: 'right'`, pagination/empty state `text-xs`.
- **Sidebar (`Sidebar`)**: Brand `text-xl font-bold`, `.dxc-sidebar-section` (`text-xs font-bold uppercase tracking-[0.14em]`), `.dxc-nav-item` (`min-h-[38px] px-3 py-1.5 rounded-lg text-sm font-medium`, active `font-semibold`, icon `size={18}`).
- **Tabs (`ServiceViewTabs` & Segmented)**: Page/service tabs use `min-h-[40px] px-3.5 py-2 text-sm font-semibold border-b-2`; card-header segmented tabs (`DataTable` `headerTabs`) use `min-h-[30px] px-2.5 py-1 text-xs font-semibold rounded-md`.
- **Pills & Badges**: Status badges use `StatusBadge` / `.dxc-badge*` (`px-2 py-0.5 rounded-md text-xs font-semibold`); metadata pills (`dxc-project-pill`, `dxc-k8s-pill`) use `px-2.5 py-0.5 rounded-full text-xs font-semibold gap-1.5` with `size={12}` icons.
- **Dialogs & Modals (`Modal`, `ResourceConfirmModal`)**: `.dxc-modal` (`rounded-[24px]`), header `px-4 py-3 sm:px-6 sm:py-4` with `text-lg sm:text-xl font-bold` title, body `p-4 sm:p-6 text-sm`, action bar buttons sharing `min-h-[38px]`.
- **Forms (`DynamicForm` & Custom)**: `.dxc-label` (`text-sm font-semibold`), `.dxc-input` / `InputWidget` / `getSelectStyles()` aligned at `42px` height (`rounded-xl text-sm`), helper/error text `text-xs`, `.dxc-search-box` (`px-4 py-2 rounded-xl`).
- **Buttons**: Reuse `.dxc-btn-primary`, `.dxc-btn-secondary`, `.dxc-btn-danger` (`min-h-[38px] px-4 py-2 rounded-xl text-sm font-semibold`), `.dxc-btn-icon` (`min-w-[38px] min-h-[38px] rounded-xl`), or `.dxc-btn-icon-sm` (`min-w-[36px] min-h-[36px] rounded-lg`). Never mix button heights within the same toolbar.
- **Containers & Icons**: `.dxc-card` / `.dxc-panel` (`rounded-2xl p-4 sm:p-5`), `.dxc-list-item` (`rounded-xl px-5 py-4`). `lucide-react` icons: `size={12}` in badges/pills/compact row actions, `size={14}`–`16` in compact icon buttons, `size={16}` in standard buttons/labels, `size={16}`–`18` in headers/search/sidebar nav/standard icon buttons.


### Backend Synchronization
- Always fetch JSON schema and form metadata from the backend to render dynamic forms.
- Prioritize backend labels and widget configurations; only override in frontend when absolutely necessary for UX.

---

## 7. Development Workflow

1. **Research & Plan**: Understand the requirements and existing patterns.
2. **Backend implementation**:
   - Write `pytest` unit tests in `backend/tests`. Remember to create negative tests alongside normal tests.
   - Implement models and service logic.
   - Run `uv run --package citadel pytest tests` to verify.
3. **Frontend Implementation**:
   - Create models and providers.
   - Implement pages/components.
   - Perform manual verification.
4. **Verification**:
   - Run the full unit tests:
     - Backend: `uv run --package citadel pytest`

---

## 8. AI Agent Instructions

- **Consult the Rules & Skills**: Always check `.agents/rules/` before proposing changes, and read the relevant `.agents/skills/<skill>/SKILL.md` listed in Section 10 before working in that domain.
- **Be Concise**: When updating code, make targeted edits rather than replacing entire files.
- **Verify**: Never assume code works; run tests and provide proof of verification in walkthroughs.
- **Frontend Linting**: Always run `npm run lint` to lint the frontend code if there were changes made in frontend.
- **Communicate**: If a design decision is ambiguous, ask the user for clarification before proceeding.
- **Advise Correction**: If user made a request based on a statement that is not true, explain what is really happening and ask for confirmation first. 
- **Session Commit**: Session commit is already handled by the session object dependency. No explicit commit on views. Celery tasks require explicit commit because it does not use dependency injection.
- **Remember Lessons**: Maintain a lessons learned registry in .agents/custom/MEMORY.md of any corrections instructed by user.
- **Architecture Decision Record**: Maintain a ADR registry in docs/architecture-decisions/ of any architectural decisions. one .md file per record.

---

## 9. Repository Structure

### Root Directory
- `pyproject.toml`, `uv.lock`: `uv` workspace root (`backend`, `releaser`) and locked dependencies.
- `VERSION.txt`, `CHANGELOG.md`, `LICENSE.txt`: Application version, release changelog, and license.
- `Dockerfile`, `docker-compose.yml`, `docker-compose.e2e.yml`: Container build and local/E2E orchestration definitions.
- `setup-dev.py`, `start-dev.py`, `start.sh`, `stop.sh`: Local development environment setup and start/stop scripts.
- `run-all-tests.sh`, `run-e2e-tests.sh`: Docker-based full test suite and E2E test runners.
- `mkdocs.yml`, `.readthedocs.yaml`: MkDocs documentation site configuration.
- `HACKING.md`, `README.md`, `TODO.md`: Contributor guide, project overview, and task notes.
- `values.yml`, `values-hms.yml`, `ippool.yml`: Local/example Helm values and IP pool manifests.

### `.agents/` (Agent Rules, Skills & Memory)
- `.agents/rules/`: Always-loaded and glob-triggered project rules (`constitution.md`, `frontend.md`, `spdx.md`).
- `.agents/skills/`: Domain-specific `dxc-*` skills (`SKILL.md`) mapped in Section 10.
- `.agents/custom/MEMORY.md`: Lessons learned registry from user corrections.

### `backend/` (FastAPI + SQLModel + Celery Backend)
- `backend/pyproject.toml`, `backend/alembic.ini`, `backend/repo.yml`: Python package config, Alembic migration settings, and repo config.
- `backend/migration/`: Alembic migration environment (`env.py`, `script.py.mako`) and versioned migrations (`versions/`).
- `backend/src/citadel/`:
  - `app.py`, `celery_app.py`, `cli.py`, `config.py`, `crypto.py`: FastAPI entrypoint, Celery app, CLI, settings, and encryption helpers.
  - `fw/`: Core framework — base models (`model.py`), CRUD/service engine (`service.py`), actions (`action.py`), hooks (`hooks.py`), permissions (`permission.py`), schemas (`schema.py`), registry (`registry.py`), state (`state.py`), exceptions (`exc.py`), hashing (`hash.py`), utilities (`util.py`), auth (`auth/`), mixins (`mixins/`), ArgoCD drift (`argocd_drift.py`), cert-manager (`cert_manager.py`), and K8s metrics (`k8s_metrics.py`).
  - `service/`: Standard metadata and control-plane services (`api_key`, `container_registry`, `data_platform`, `dependency_tracker`, `fleet`, `git_repo`, `k8s_cluster`, `ldap_config`, `name_tracker`, `project`, `project_user`, `s3_storage`, `smtp_config`, `ssh_key`, `stack`, `system_license`, `system_update`, `trusted_certs`, `user`), plus `base.py`.
  - `platform_service/`: Kubernetes-deployed platform component services (`airflow`, `custom_app`, `doris`, `doris_disaggregated`, `elasticsearch`, `foundationdb`, `hive_metastore`, `kafka`, `nifi`, `pgsql`, `ranger`, `solr`, `superset`, `trino`, `zookeeper`), plus shared `base.py`, `actions.py`, `overview.py`, `version.py`.
  - `backup_service/`: Backup and restore services (`base.py`, `doris/`, `pgsql/`).
  - `datasource_service/`: Data source connectors (`base.py`, `api_source/`, `database_source/`, `streaming_source/`, `web_source/`).
  - `ext/`: Extension modules (`data_source/`).
  - `mcp/`: Model Context Protocol (MCP) server integration (`server.py`).
  - `operator/`: Kubernetes CRD definitions and operator handlers (`crd.py`, `crdgenerator.py`, `operator.py`, `handler/`).
  - `tasks/`: Celery background tasks (`base.py`, `tracker.py`, `resiliency.py`, `poll_coordinator.py`, `platform_status.py`, `platform_version.py`, `k8s_cluster_status.py`, `project_status.py`, `project_tasks.py`, `data_platform_tasks.py`, `backup_tasks.py`, `doris_backup_tasks.py`, `foundationdb_dr_tasks.py`, `pgsql_dr_tasks.py`, `name_tracker.py`, `system_update.py`).
  - `resources/`: Bundled static assets (`assets/`), license texts/keys (`licenses/`), stack definitions (`stacks/citadel-*.yml`), and Jinja2 K8s templates (`templates/`).
- `backend/tests/`: `pytest` unit/integration tests mirroring `citadel/` (`backup_service/`, `datasource_service/`, `fw/`, `mcp/`, `platforms/`, `platform_service/`, `resources/`, `service/`, `tasks/`, plus top-level config/CLI/worker tests).
- `backend/e2e_k8s/`: Tier 3 real-Kubernetes E2E lifecycle tests (`test_blueprint_lifecycle.py`, `test_real_k8s_lifecycle.py`).

### `frontend/` (React + Vite Web UI)
- `frontend/package.json`, `frontend/vite.config.js`, `frontend/eslint.config.js`, `frontend/playwright.config.js`: Node dependencies, Vite build, ESLint, and Playwright config.
- `frontend/src/`:
  - `main.jsx`, `App.jsx`, `index.css`: App bootstrap, routes, and global styles.
  - `components/`: Reusable UI components (`DataTable.jsx`, `DynamicForm.jsx`, `ResourceCard.jsx`, `ResourceCreatePage.jsx`, `PlatformResourcePage.jsx`, `PlatformServiceView.jsx`, `ConfigServiceView.jsx`, `GenericListingView.jsx`, `CommandPalette.jsx`, `MultiStepTaskWidget.jsx`, `SyncProgressAccordion.jsx`, `WizardStepper.jsx`, `PodsTable.jsx`, `StoragePvcsTable.jsx`, `StatusBadge.jsx`, `PanelCard.jsx`, `Modal.jsx`, `Drawer.jsx`, `ResizeVolumeModal.jsx`, `DriftDetailsModal.jsx`, `fleet/`, `form_widgets/`, `service_tabs/`).
  - `pages/`: Feature pages per service/platform component (`airflow`, `backup`, `container_registries`, `custom_app`, `data_platforms`, `data_sources`, `doris`, `doris_disaggregated`, `foundationdb`, `getting_started`, `git_repos`, `hive_metastore`, `k8s_clusters`, `kafka`, `ldap_config`, `nifi`, `pgsql`, `projects`, `s3_storage`, `smtp_config`, `ssh_keys`, `stacks`, `superset`, `system_license`, `system_updates`, `trino`, `trusted_certs`, `users`, `user_settings`, plus `HomePage.jsx`, `LoginPage.jsx`, `CallbackPage.jsx`).
  - `hooks/`: Custom React hooks (`usePermissions.js`, `useResources.js`, `useStatePolling.js`).
  - `layouts/`: Page layouts (`MainLayout.jsx`).
  - `providers/`: React context providers (`AuthProvider.jsx`, `NotificationProvider.jsx`).
  - `services/`: API client and service helpers (`api.js`, `systemUpdate.js`).
  - `utils/`: Shared frontend utilities (`cn.js`, `deployProgress.js`, `statusStyles.js`).
  - `test/`: Frontend unit test setup (`setup.js`).
- `frontend/e2e/`: Tier 2 Playwright end-to-end tests (`auth-and-crud.spec.js`, `blueprints-and-platforms.spec.js`, `helpers.js`).

### `charts/`, `images/`, `container/`, `releaser/`, `scripts/`, `docs/`, `ext_src/`
- `charts/`: Helm charts (`citadel`, `citadel-project-integrations`, `custom-app`, `doris`, `doris-disaggregated`, `fdb-operator`, `foundationdb`, `hive-metastore`, `kafka`, `nifi`, `pgsql`).
- `images/`: Custom container image builds and version markers (`airflow`, `citadel-probe` [Rust probe], `hive-metastore`, `kafka`, `nifi`, `pgsql`, `superset`, `trino`).
- `container/`: Runtime container configs (`nginx.conf`, `nginx.dev.conf`, `nginx.e2e.conf`, `nginx-tls.conf`, `start.sh`, `dex-config.e2e.yaml`, `seaweedfs-s3.e2e.json`).
- `releaser/`: `dxc_releaser` Python package (`src/dxc_releaser/`, `tests/`) for building, versioning, and releasing Helm charts and container images.
- `scripts/`: Utility scripts (`install.sh`, `cleanup-e2e-k8s.sh`, `license_tool.py`).
- `docs/`: MkDocs documentation (`user/`, `admin/`, `installation/`, `developer/`, `architecture-decisions/` [ADRs `0001`–`0019`]).
- `ext_src/`: Vendored external source/binaries (`ranger-2.8.0-usersync/`).

---

## 10. Project Skills Mapping

Read the corresponding `SKILL.md` under `.agents/skills/` before starting work in any of the domains below.

### Backend Core, Config & Security
| Skill | Path | When to Use |
| :--- | :--- | :--- |
| `dxc-backend-core` | `.agents/skills/dxc-backend-core/SKILL.md` | Creating standard CRUD models and backend services. |
| `dxc-backend-config` | `.agents/skills/dxc-backend-config/SKILL.md` | Configuring UI widgets, field settings, and secret/encrypted fields in backend models. |
| `dxc-backend-extensions` | `.agents/skills/dxc-backend-extensions/SKILL.md` | Extending services with custom actions (`@register_action`), views, hooks, and state. |
| `dxc-backend-permission` | `.agents/skills/dxc-backend-permission/SKILL.md` | Defining class-based service permissions, inheritance, and endpoint protection. |
| `dxc-backend-advanced` | `.agents/skills/dxc-backend-advanced/SKILL.md` | Multi-tenancy, advanced framework operations, background tasks, and error handling. |
| `dxc-orm-nullable-template-vars` | `.agents/skills/dxc-orm-nullable-template-vars/SKILL.md` | Preventing `NoneType` errors when rendering Jinja2 templates or reading legacy SQLModel rows with `NULL` columns. |
| `dxc-migration-merge` | `.agents/skills/dxc-migration-merge/SKILL.md` | Squashing new Alembic migrations in `backend/migration/versions/` into a single release migration before merging into `main`. |

### Platform Services, Kubernetes & Operations
| Skill | Path | When to Use |
| :--- | :--- | :--- |
| `dxc-service-creation` | `.agents/skills/dxc-service-creation/SKILL.md` | End-to-end guide for creating a new platform service from backend to frontend. |
| `dxc-backend-platform` | `.agents/skills/dxc-backend-platform/SKILL.md` | Implementing platform services that manage external/Kubernetes resources. |
| `dxc-dependency-tracker` | `.agents/skills/dxc-dependency-tracker/SKILL.md` | Defining and tracking upstream/downstream service dependencies in platform services and modules. |
| `dxc-service-overview` | `.agents/skills/dxc-service-overview/SKILL.md` | Enabling/customizing the Service Overview tab (pods, `citadel-probe` port health, CPU/RAM/storage, alerts). |
| `dxc-fleet-overview` | `.agents/skills/dxc-fleet-overview/SKILL.md` | Registering new platform services and cluster core integrations in the Fleet Overview aggregator and dashboard. |
| `dxc-tls-prep` | `.agents/skills/dxc-tls-prep/SKILL.md` | Preparing TLS certificates, Java keystores (`.jks`), and credential stores (`.jceks`) in Kubernetes `initContainer`s. |

### Background Tasks, Sync & Polling
| Skill | Path | When to Use |
| :--- | :--- | :--- |
| `dxc-background-task-resiliency` | `.agents/skills/dxc-background-task-resiliency/SKILL.md` | Building crash-resilient, idempotent, and resumable Celery background tasks that survive restarts. |
| `dxc-integration-sync-architecture` | `.agents/skills/dxc-integration-sync-architecture/SKILL.md` | Multi-step integration syncs with orchestrator/subtask fan-out, Redis locking, buffered log streaming, stuck-task recovery, and progress UI. |
| `dxc-status-polling` | `.agents/skills/dxc-status-polling/SKILL.md` | Frontend visibility-aware polling (max once every 3s) and backend Redis-deduplicated Celery polling. |

### Frontend & UI Components
| Skill | Path | When to Use |
| :--- | :--- | :--- |
| `dxc-frontend` | `.agents/skills/dxc-frontend/SKILL.md` | Creating frontend components, working with `DynamicForm`, hooks, and state management. |
| `dxc-datatable` | `.agents/skills/dxc-datatable/SKILL.md` | Mandatory guide for using `DataTable` (`frontend/src/components/DataTable.jsx`) for all frontend tables. |
| `dxc-db-object-selection` | `.agents/skills/dxc-db-object-selection/SKILL.md` | Using `DbObjectSelectionWidget` (`type: "db-object-selection"`) for cluster + catalog/database/schema/table/column/partition selection across RDBMS/lakehouse engines. |
| `dxc-tech-preview` | `.agents/skills/dxc-tech-preview/SKILL.md` | Marking a platform service or frontend module as Tech Preview using `TechPreviewBanner` or `PlatformResourcePage`'s `techPreview` prop. |

### Testing
| Skill | Path | When to Use |
| :--- | :--- | :--- |
| `dxc-backend-testing` | `.agents/skills/dxc-backend-testing/SKILL.md` | Writing and running `pytest` unit tests for the Citadel backend. |
| `dxc-e2e-testing` | `.agents/skills/dxc-e2e-testing/SKILL.md` | Building, running, and troubleshooting Tier 2 (Playwright/Docker Compose) and Tier 3 (real Kubernetes) E2E tests. |

### Packaging, Stacks, Releases & Documentation
| Skill | Path | When to Use |
| :--- | :--- | :--- |
| `dxc-packaging` | `.agents/skills/dxc-packaging/SKILL.md` | Helm chart and container image packaging rules, `VERSION.txt` versioning, and tagging strategy. |
| `dxc-stack-release` | `.agents/skills/dxc-stack-release/SKILL.md` | Creating a new Citadel stack YAML (`citadel-*.yml`) and upgrading component chart/image versions across stacks. |
| `dxc-stack-version-locking` | `.agents/skills/dxc-stack-version-locking/SKILL.md` | Keeping platform services, K8s integrations, stack YAMLs, and unit tests aligned when adding services/image roles or updating stacks. |
| `dxc-docs-navigation` | `.agents/skills/dxc-docs-navigation/SKILL.md` | Adding, renaming, or removing docs and ADRs under `docs/` while keeping `mkdocs.yml` and `index.md` files in sync. |
| `dxc-discord-announcement` | `.agents/skills/dxc-discord-announcement/SKILL.md` | Analyzing changes since the previous release, updating `CHANGELOG.md`, and drafting a Discord announcement. |
