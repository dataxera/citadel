# 0015. Cluster-Scoped Stack Assignment

Date: 2026-12-07

## Status

Accepted

## Context

Previously, `stack_id` was stored on `Project` (`dxc_project`). However, a Citadel `Stack` defines versions for both project-level platform services and cluster-wide Kubernetes core integrations and operators (such as ArgoCD, Cert Manager, CloudNativePG, Strimzi, Doris Operator, Envoy Gateway, and Kube Prometheus Stack).

Because operators are installed once per cluster and shared across all projects in that cluster, binding `stack_id` to `Project` created an architectural mismatch:

- Cluster integration actions had to heuristically look up an arbitrary project on the cluster (or fall back to the latest stack) to determine operator versions.
- Upgrading a stack on one project could not cleanly represent upgrading the shared operators and workloads across the entire cluster.

## Decision

Move `stack_id` from `Project` (`dxc_project`) to `K8sCluster` (`dxc_k8s_cluster`):

1. **`K8sCluster` owns `stack_id`**: `K8sClusterService` defaults `stack_id` to the latest `Stack` on creation if omitted, validates that `stack_id` references an existing `Stack`, and prevents clearing `stack_id` on update.
2. **`Project` inherits stack from its cluster**: `Project` no longer has `stack_id`. Platform services (`PlatformServiceBase`) and project integrations (`project/k8s.py`) resolve the stack via `project.k8s_cluster_id -> K8sCluster.stack_id`.
3. **Cluster integrations resolve directly**: `K8sCluster` integration actions (`_resolve_stack`) resolve the stack directly from `self.model.stack_id`.
4. **Wizard & UI**: The Quickstart Wizard removes the project-level `StackSetupStep`; stack selection is configured on the Kubernetes cluster form.

## Consequences

- **Positive**: Operator and workload versions are guaranteed to be consistent across an entire Kubernetes cluster.
- **Positive**: Cluster core integrations have a direct, unambiguous stack reference even before any projects are created.
- **Migration**: Existing clusters inherit `stack_id` from their projects (or fall back to the latest stack) via Alembic migration `y1d4f7b82c91`.

---

<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->
