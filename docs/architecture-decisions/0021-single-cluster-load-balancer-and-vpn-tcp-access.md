# 0021. Single Cluster LoadBalancer and VPN-Only Direct TCP Access

**Date**: 2026-12-31

**Status**: Accepted

## Context

Previously, Citadel provisioned Kubernetes `LoadBalancer` Services at multiple layers:
- One standalone `argocd-server-lb` LoadBalancer per cluster.
- One dedicated `EnvoyProxy` Deployment and LoadBalancer Service per project namespace.
- Optional or default per-service LoadBalancer Services for PostgreSQL (`5432`), Apache Doris / Disaggregated Doris (`3306` → `9030`), Trino (`8443`), Kafka (`9094`), and Custom Apps (arbitrary TCP/UDP ports).

With the increase in automated attacks against data infrastructure, exposing dozens of public LoadBalancer entry points and raw TCP database/messaging ports makes centralized monitoring, rate limiting, and attacker blocking difficult.

## Decision

1. **Single LoadBalancer per Kubernetes Cluster (`mergeGateways: true`)**:
   - Configure the cluster-level `EnvoyProxy` (`envoy-gateway-config` in `envoy-gateway-system`) with `spec.mergeGateways: true`.
   - All `Gateway` resources referencing `gatewayClassName: envoy-gateway` merge onto a single Envoy Proxy Deployment and a single Kubernetes `LoadBalancer` Service per cluster.
2. **Cluster `default_ingress_domain` & ArgoCD Ingress (`sslip.io` Fallback)**:
   - Add an optional `default_ingress_domain` column on `dxc_k8s_cluster`.
   - Remove `argocd-server-lb` and configure ArgoCD (`configs.params.server.insecure=true`) behind a `Gateway`/`HTTPRoute` (`argocd-gateway` / `argocd-route`) at `https://argocd.<effective_domain>`.
   - When `default_ingress_domain` is unset, `<effective_domain>` falls back to `<dashed-lb-ip>.sslip.io` derived from the cluster Envoy Gateway LoadBalancer IP.
   - Projects without an explicit `ingress_domain` inherit the cluster's `default_ingress_domain`.
3. **Remove Project-Specific LoadBalancers**:
   - Remove `01-envoy-proxy.yml.j2` and `infrastructure.parametersRef` from `10-gateway.yml.j2`.
   - Delete legacy `EnvoyProxy/project-envoy-proxy-config` during project sync.
   - Enforce case-insensitive uniqueness of `ingress_domain` per `k8s_cluster_id` to satisfy Envoy Gateway `mergeGateways` listener uniqueness.
4. **HTTP/HTTPS-Only External Exposure; VPN-Only Direct TCP**:
   - Remove LoadBalancer Service provisioning and related configuration fields from `pgsql`, `doris`, `doris_disaggregated`, `trino`, `kafka`, and `custom_app`.
   - Direct TCP access (PostgreSQL `5432`, Doris MySQL `9030`, Kafka `9092`/`9093`) is restricted to cluster-internal traffic and WireGuard VPN clients (WireGuard deployment itself is managed separately).

## Consequences

- **Positive**: Single HTTP/HTTPS entry point per cluster ready for centralized WAF/rate-limiting/blocking; dramatically reduced external attack surface; lower cloud LoadBalancer cost; simpler DNS setup.
- **Negative / Migration**: Existing clusters must run Core Integrations Sync and Project Sync to migrate onto the merged Envoy Gateway and clean up legacy `argocd-server-lb` and `project-envoy-proxy-config` resources. Project DNS records must be updated to point to the single cluster LoadBalancer IP. Direct external TCP clients must connect via WireGuard VPN.

---

<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->
