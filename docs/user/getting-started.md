# Getting Started: Deploying Your First Data Platform

This guide walks new Citadel users through connecting a Kubernetes cluster, creating a project, and deploying their first data platform.

```mermaid
flowchart LR
    A["1. Register K8s Cluster"] --> B["2. Sync Core Integrations"]
    B --> C["3. Create Project"]
    C --> D["4. Sync Project Integrations"]
    D --> E["5. Quickstart Blueprint Wizard"]
```

## Prerequisites

- A running Citadel instance (see the [Installation Guide](../installation/index.md) if you need to install Citadel).
- A **Kubernetes cluster** with its `kubeconfig` (if you don't have one yet, follow the [K3s Quickstart Setup](../installation/k3s-quickstart.md)).

## Step 1: Register Your Kubernetes Cluster

1. Open **Environment → K8s Clusters** in the sidebar (or click **Register Cluster** on the Fleet Overview).
2. Create a new cluster and paste your `kubeconfig`.
3. Open the cluster's detail view and run **Sync Core Integrations** to install ArgoCD, Cert Manager, Envoy Gateway, and the data platform operators.

## Step 2: Create a Project

1. Open **Environment → Projects** in the sidebar.
2. Create a project, select your online Kubernetes cluster, and configure an ingress domain if applicable.
3. Open the project and run **Sync Project Integrations** so Citadel provisions the Kubernetes namespace, ArgoCD AppProject, and gateway resources.

## Step 3: Deploy Your First Data Platform

### Option A: Quickstart Blueprint Wizard (Recommended)

1. Click **Quickstart Wizard** in the sidebar (or on the Fleet Overview welcome banner).
2. Choose a starter blueprint:
   - **PostgreSQL Quickstart**: Single managed CloudNativePG database (fastest way to start).
   - **SQL Lakehouse Starter**: PostgreSQL + Hive Metastore (Iceberg) + Trino + Apache Superset.
   - **Analytical Warehouse (Apache Doris)**: Apache Doris + PostgreSQL + Apache Superset.
   - **Real-Time Streaming Starter**: Apache Kafka + Apache NiFi.
   - **Batch Workflow Orchestration**: Dedicated PostgreSQL + Apache Airflow.
   - **Data Engineering Stack**: Apache Airflow + Apache Doris + Apache Superset + dedicated PostgreSQLs.
3. Select your target **Project**, choose a resource prefix and sizing preset (**Dev / Evaluation** or **Standard**), and click **Provision & Deploy**.

### Option B: Individual Platform Services

You can also deploy services individually from the **Platform Services** section of the sidebar. Note that some services depend on others—for example, **Hive Metastore** and **Apache Superset** require a **PostgreSQL** deployment first.

## Next Steps

- Learn about Citadel's resource model in **[Core Concepts](core-concepts.md)**.
- Explore individual services in **[Platform Components](platform-components.md)**.
- Need a quick refresher in the UI? Click the **`?`** Help icon in the top-right header anytime.
