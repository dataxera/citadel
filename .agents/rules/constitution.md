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
- **Custom Forms**: Implement a **Custom Form** (e.g., using `LargeDialog`) if a form requires:
  - Conditional field display (logic-based visibility).
  - Complex validation beyond basic types.
  - Multi-step logic or non-standard submission formats.
  - Specialized widgets not supported by `DynamicForm`.
- **Naming**: Custom view paths in frontend providers must match the `_` prefix used in the backend.
- **Identifier**: Key elements such as buttons, meaningful div, cards should have semantic identifier or class name applied to it.
- **S3 Path Selection (`S3LocationWidget`)**: Whenever any frontend form, settings tab, or wizard step (whether via `DynamicForm` with `type: "s3-location"` or a custom form) needs S3 storage + bucket/path selection, MUST use `S3LocationWidget` (`frontend/src/components/form_widgets/S3LocationWidget.jsx`).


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

- **Consult the Rules**: Always check `.agent/rules/` before proposing changes.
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
- `pyproject.toml`: `uv` workspace root (`backend`, `releaser`).
- `VERSION.txt`, `CHANGELOG.md`: Application version and release changelog.
- `Dockerfile`, `docker-compose.yml`, `docker-compose.e2e.yml`: Container build and local/E2E orchestration definitions.
- `setup-dev.py`, `start-dev.py`, `start.sh`, `stop.sh`: Local development environment setup and start/stop scripts.
- `run-all-tests.sh`, `run-e2e-tests.sh`: Docker-based full test suite and E2E test runners.
- `mkdocs.yml`, `.readthedocs.yaml`: MkDocs documentation site configuration.
- `HACKING.md`, `README.md`, `TODO.md`: Contributor guide, project overview, and task notes.

### `.agents/` (Agent Rules, Skills & Memory)
- `.agents/rules/`: Always-loaded project rules (`constitution.md`, `frontend.md`, `spdx.md`).
- `.agents/skills/`: Domain-specific `dxc-*` skills (`SKILL.md`) for backend, frontend, packaging, testing, and releases.
- `.agents/custom/MEMORY.md`: Lessons learned registry from user corrections.

### `backend/` (FastAPI + SQLModel + Celery Backend)
- `backend/pyproject.toml`, `backend/alembic.ini`: Python package config and Alembic migration settings.
- `backend/migration/`: Alembic migration environment (`env.py`) and versioned migrations (`versions/`).
- `backend/src/citadel/`:
  - `app.py`, `celery_app.py`, `cli.py`, `config.py`, `crypto.py`: FastAPI entrypoint, Celery app, CLI, settings, and encryption helpers.
  - `fw/`: Core framework — base models (`model.py`), CRUD/service engine (`service.py`), actions (`action.py`), hooks (`hooks.py`), permissions (`permission.py`), schemas (`schema.py`), registry (`registry.py`), auth (`auth/`), mixins (`mixins/`), ArgoCD drift, cert-manager, and K8s metrics.
  - `service/`: Standard metadata and control-plane services (`project`, `k8s_cluster`, `data_platform`, `stack`, `s3_storage`, `git_repo`, `container_registry`, `ssh_key`, `trusted_certs`, `ldap_config`, `smtp_config`, `user`, `project_user`, `system_license`, `system_update`, `fleet`, `dependency_tracker`, `name_tracker`).
  - `platform_service/`: Kubernetes-deployed platform component services (`airflow`, `custom_app`, `doris`, `elasticsearch`, `hive_metastore`, `kafka`, `nifi`, `pgsql`, `ranger`, `solr`, `superset`, `trino`, `zookeeper`), plus shared `actions.py`, `overview.py`, `version.py`.
  - `datasource_service/`: Data source connectors (`api_source`, `database_source`, `streaming_source`, `web_source`).
  - `ext/`: Extension modules (e.g., `data_source/`).
  - `operator/`: Kubernetes CRD definitions and operator handlers (`crd.py`, `crdgenerator.py`, `operator.py`, `handler/`).
  - `tasks/`: Celery background tasks (`platform_status.py`, `k8s_cluster_status.py`, `project_status.py`, `project_tasks.py`, `data_platform_tasks.py`, `platform_version.py`, `poll_coordinator.py`, `resiliency.py`, `system_update.py`, `name_tracker.py`).
  - `resources/`: Bundled static assets (`assets/`), license texts/keys (`licenses/`), stack definitions (`stacks/citadel-*.yml`), and Jinja2 K8s templates (`templates/`).
- `backend/tests/`: `pytest` unit/integration tests mirroring `citadel/` (`fw/`, `service/`, `platform_service/`, `datasource_service/`, `operator/`, `tasks/`, `security/`).
- `backend/e2e_k8s/`: Tier 3 real-Kubernetes E2E lifecycle tests.

### `frontend/` (React + Vite Web UI)
- `frontend/package.json`, `frontend/vite.config.js`, `frontend/eslint.config.js`, `frontend/playwright.config.js`: Node dependencies, Vite build, ESLint, and Playwright config.
- `frontend/src/`:
  - `main.jsx`, `index.css`: App bootstrap and global styles.
  - `components/`: Reusable UI components (`DynamicForm`, `ResourceCard`, `ResourceCreatePage`, `WizardStepper`, `SyncProgressAccordion`, `service_tabs/`, etc.).
  - `pages/`: Feature pages per service/platform component (`projects`, `k8s_clusters`, `data_platforms`, `pgsql`, `kafka`, `trino`, `airflow`, `superset`, `doris`, `nifi`, `hive_metastore`, `custom_app`, `system_updates`, etc.).
  - `hooks/`: Custom React hooks (`usePermissions.js`, `useResources.js`, `useStatePolling.js`).
  - `layouts/`: Page layouts (`MainLayout.jsx`).
  - `providers/`: React context providers (`AuthProvider.jsx`, `NotificationProvider.jsx`).
  - `services/`: API client and service helpers (`api.js`, `systemUpdate.js`).
  - `utils/`: Shared frontend utilities (`cn.js`, `deployProgress.js`, `statusStyles.js`).
  - `test/`: Frontend unit test setup (`setup.js`).
- `frontend/e2e/`: Tier 2 Playwright end-to-end tests.

### `charts/`, `images/`, `container/`, `releaser/`, `scripts/`, `docs/`, `ext_src/`
- `charts/`: Helm charts (`citadel`, `citadel-project-integrations`, `custom-app`, `hive-metastore`, `kafka`, `nifi`).
- `images/`: Custom container image builds and version markers (`airflow`, `citadel-probe` [Rust probe], `hive-metastore`, `kafka`, `nifi`, `superset`, `trino`).
- `container/`: Runtime container configs (`nginx*.conf`, `start.sh`, `dex-config.e2e.yaml`, `seaweedfs-s3.e2e.json`).
- `releaser/`: `dxc_releaser` Python package for building, versioning, and releasing Helm charts and container images.
- `scripts/`: Utility scripts (`install.sh`, `cleanup-e2e-k8s.sh`, `license_tool.py`).
- `docs/`: MkDocs documentation (`user/`, `admin/`, `installation/`, `developer/`, `architecture-decisions/`).
- `ext_src/`: Vendored external source/binaries (e.g., `ranger-2.8.0-usersync/`).
