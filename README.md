<!--
SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->

# Dataxera Citadel

**An open-source Kubernetes control plane for deploying, connecting, and operating modern data and AI platforms.**

[![License: AGPL v3+](https://img.shields.io/badge/License-AGPLv3%2B-blue.svg)](LICENSE.txt)
[![Release](https://img.shields.io/badge/Release-v0.2.0-indigo.svg)](CHANGELOG.md)
[![Kubernetes](https://img.shields.io/badge/Kubernetes-1.28%2B-326CE5.svg)](docs/installation/citadel-production-deployment.md)

**Dataxera Citadel** unifies GitOps-driven infrastructure orchestration with centralized metadata, credential management, and multi-cluster operations—enabling platform teams to provision production-grade data lakes, warehouses, streaming pipelines, and BI stacks on Kubernetes in minutes.

---

## Quick Start (Production / Fresh Linux VM)

Deploy Citadel `v0.2.0` onto an existing Kubernetes cluster or a **fresh Linux VM** with a single command (if no cluster is detected on Linux, the installer automatically bootstraps single-node K3s and Helm):

```bash
curl -fsSL https://raw.githubusercontent.com/dataxera/citadel/v0.2.0/scripts/install.sh | bash
```

Or install directly using the official OCI Helm chart:

```bash
helm upgrade --install citadel oci://ghcr.io/dataxera/citadel/charts/citadel \
  --version 0.2.0 \
  --namespace citadel \
  --create-namespace \
  --set secret.fernetKey="$(python3 -c 'import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
```

> See the **[Production Deployment Guide](docs/installation/citadel-production-deployment.md)** for Gateway API (`HTTPRoute`), `existingSecret` management, external PostgreSQL/Redis, and OIDC configuration.

---

## Key Capabilities

### 1. GitOps Data Platform Orchestration
Citadel automates operator lifecycle and component deployment across one or more target Kubernetes clusters using **ArgoCD**, **Envoy Gateway** (Gateway API), **Cert-Manager**, and **CloudNativePG**:

| Category | Supported Components |
| :--- | :--- |
| **Storage & Warehousing** | PostgreSQL (CloudNativePG), Apache Doris, Hive Metastore |
| **Query & Analytics** | Trino, Apache Superset |
| **Streaming & Ingestion** | Apache Kafka (Strimzi), Apache NiFi (NiFiKop) |
| **Workflow Orchestration** | Apache Airflow |
| **Extensibility** | Custom Helm / GitOps Applications |

### 2. Centralized Metadata & Connectivity
- **Multi-Cluster & Multi-Project Isolation**: Register multiple Kubernetes clusters, bootstrap core operators, and isolate workloads by project with dedicated Envoy Gateways and wildcard TLS.
- **Unified Connections**: Manage S3 object storage, database data sources, container registries, Git repositories, and SSH keys from a single control plane.
- **Versioned Platform Stacks**: Pin and upgrade compatible component versions per stack.

### 3. Enterprise Security & Identity
- **End-to-End TLS**: Automated PKI and TLS certificate provisioning across deployed services.
- **Authentication & SSO**: Built-in JWT auth, OIDC / Dex integration, and global LDAP configuration.
- **Encrypted Secrets at Rest**: Fernet symmetric encryption (`CITADEL_FERNET_KEY`) for all stored kubeconfigs, passwords, and API keys, with CLI key rotation (`dxc crypto rotate-key`).

---

## Architecture

```mermaid
flowchart LR
    UI["React Web UI / API"] --> API["FastAPI Control Plane"]
    API --> PG["PostgreSQL (Metadata)"]
    API --> Redis["Valkey / Redis"]
    Redis --> Worker["Celery Workers & Beat"]
    Worker -->|Kubeconfig / Helm| Argo["Target K8s Cluster (ArgoCD + Operators)"]
    Argo --> Services["PostgreSQL · Trino · Kafka · Airflow · Superset · Doris · NiFi"]
```

---

## Documentation

| Guide | Description |
| :--- | :--- |
| **[Production Deployment (Helm)](docs/installation/citadel-production-deployment.md)** | One-line installer, OCI Helm chart, Gateway API (`HTTPRoute`), and Day-2 operations. |
| **[Hardware Requirements](docs/installation/production-hardware-requirements.md)** | CPU, RAM, NVMe endurance, disk partitioning, and networking specs. |
| **[K3s Quickstart Setup](docs/installation/k3s-quickstart.md)** | Production K3s cluster setup with Cilium CNI, OpenEBS `lvm-localpv`, and OS tuning. |
| **[K3s Disaster Recovery](docs/installation/k3s-disaster-recovery.md)** | Multi-cluster Cilium ClusterMesh and S3-backed `etcd` backup/restore. |
| **[Docker Quickstart](docs/installation/citadel-quickstart.md)** | Single-node Docker Compose setup for local evaluation. |
| **[User Guide](docs/user/index.md)** | Core concepts, deploying platform components, and managing metadata. |
| **[Administrator Manual](docs/admin/index.md)** | Cluster operations, OIDC/LDAP, TLS, and CLI maintenance runbooks. |
| **[Developer Guide](docs/developer/index.md)** | Backend (FastAPI/SQLModel), Frontend (React), and testing architecture. |

---

## Local Development

### Prerequisites
- **Python 3.13+** and **[uv](https://github.com/astral-sh/uv)**
- **Node.js 20+** and **npm**
- **Docker** and **Docker Compose** v2

### Start Development Environment

```bash
docker compose --profile=app up -d --build
python setup-dev.py
```

Access the development proxy at **`http://localhost:8080`** (routes to both the Vite frontend and FastAPI backend with hot-reloading).

### Run Tests

```bash
uv run --package citadel pytest backend/tests
```

---

## Roadmap

- **v0.2** *(Current)*: Production Kubernetes & Helm distribution, core Data Platform orchestration.
- **v0.3**: Data Ingestion pipelines and RAG / GraphRAG platform support.
- **v0.4**: Data Vault modeling and AI-powered visualization.

---

## License

Dataxera Citadel is licensed under the **GNU Affero General Public License v3.0 or later (`AGPLv3+`)**. See [LICENSE.txt](LICENSE.txt) for details.
