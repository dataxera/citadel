# 0022. Project-Scoped WireGuard VPN over HTTPS/WSS Tunneling

**Date**: 2026-12-31

**Status**: Accepted

## Context

[ADR 0021](0021-single-cluster-load-balancer-and-vpn-tcp-access.md) consolidated external cluster ingress onto a single merged Envoy Gateway (`mergeGateways: true`) and restricted direct TCP access (PostgreSQL `5432`, Apache Doris `9030`, Kafka `9092`/`9093`, Trino, Custom Apps) to cluster-internal traffic and VPN clients.

Because WireGuard natively speaks UDP only, exposing a per-project UDP `LoadBalancer` or `NodePort` would reintroduce extra firewall ports and cloud load balancers. At the same time, developers need strict per-project isolation, easy access behind corporate TCP-443-only firewalls, and a single self-contained client binary.

## Decision

1. **Phased Hybrid Architecture (WSS First)**:
   - Phase 1 deploys a single-container `citadel-wireguard` Deployment inside each enabled project namespace, exposed strictly via an internal `ClusterIP` Service and an Envoy Gateway `HTTPRoute` (`wss://vpn.<effective_ingress_domain>/<ws_path_prefix>/ws`) on port `443/tcp`.
   - Zero extra UDP ports, NodePorts, or LoadBalancers are required.
   - Database schema stores `transport_mode` (`"wss"` default) so a cluster-scoped single-UDP hub can be added later without schema churn.
2. **Shared Go Codebase (`tools/citadel-vpn`)**:
   - A single Go module builds both the server image (`images/citadel-wireguard`, running `citadel-vpn server`) and cross-platform developer client binaries (`citadel-vpn up` for full TUN mode and `citadel-vpn proxy` for rootless SOCKS5 / `-L` port-forwarding using `wireguard-go` + `gVisor netstack`).
   - Prebuilt client binaries are served directly from the Citadel container/nginx under `/downloads/`.
3. **Minimal Binary WebSocket Framing & Pre-WireGuard Auth**:
   - Each WebSocket binary message carries exactly one raw WireGuard UDP packet.
   - Connections must match a secret project path prefix and present a valid, non-expired peer-specific `Authorization: Bearer <token>` header validated via constant-time SHA-256 hash comparison before any packet reaches WireGuard.
4. **Zero-Downtime Hot Reload**:
   - Dynamic server configuration and peer token hashes live in a Citadel-managed Kubernetes Secret (`citadel-wireguard-config`).
   - `citadel-vpn server` watches the Secret file, runs `wg syncconf wg0` for WireGuard peers, updates active token hashes in memory, and immediately closes WebSocket sessions for revoked or expired peers.
5. **Namespace Isolation & Non-Overlapping Subnets**:
   - Default Kubernetes `NetworkPolicy` restricts `citadel-wireguard` egress to its own project namespace and CoreDNS (`kube-system:53`).
   - Each project on a cluster is auto-allocated a non-overlapping `/24` VPN subnet (`10.250.<slot>.0/24`) so developers can connect to multiple projects simultaneously.
6. **Self-Contained Profiles & Permissions**:
   - On peer creation, Citadel returns a one-time self-contained YAML profile (`<project>-<peer>.citadel-vpn.yaml`) embedding the WireGuard private key (never stored server-side), `wss://` endpoint, peer bearer token (only SHA-256 hash stored), DNS/CIDRs, and the project CA certificate.
   - Any member with `project:view` can self-service their own peers (default TTL `30d`, presets `24h`/`7d`/`30d`/`90d`/`Never`); `project:vpn_manage` grants admin configuration and full peer visibility/revocation.

## Consequences

- **Positive**: Zero additional exposed cluster ports; works through corporate firewalls; strict per-project pod & `NetworkPolicy` isolation; rootless developer access via `citadel-vpn proxy`; zero-downtime peer revocation; air-gapped binary distribution via Citadel nginx.
- **Negative / Trade-offs**: Developers use `citadel-vpn` instead of stock WireGuard apps for WSS tunneling. Full TUN mode (`citadel-vpn up`) still requires OS elevation (`sudo`/admin).

---

<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->
