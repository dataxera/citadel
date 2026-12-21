# Citadel `doris-disaggregated` Helm Chart

Citadel-maintained Helm chart for deploying Apache Doris compute-storage decoupled (`DorisDisaggregatedCluster`) clusters managed by `doris-operator`.

## Why Citadel Maintains This Chart

The upstream `https://charts.selectdb.com` `doris-disaggregated` chart (`25.8.0`) hardcodes ConfigMap names (`fe-configmap`, `ms-configmap`, `be-configmap`) without a cluster-name prefix. Deploying more than one decoupled Doris cluster in the same namespace causes ConfigMap collisions, overwrites FE JVM heap settings, and blocks clean decommissioning.

This chart solves that and adds fields needed for FoundationDB failover and full disaster recovery:

- Cluster-prefixed ConfigMaps: `<clusterName>-fe-config`, `<clusterName>-ms-config`, `<clusterName>-be-config`.
- Cross-cluster FoundationDB connectivity via `msSpec.fdb.address` (mutually exclusive with `configMapNamespaceName`).
- Optional FE `cloudUniqueId` pinning in `fe.conf` (`feSpec.cloudUniqueId`).
- FE recovery and bootstrap hooks: `feSpec.annotations`, `feSpec.envVars`, `feSpec.systemInitialization`.
- Per-component scheduling affinity (`msSpec.affinity`, `feSpec.affinity`, `computeSpec.affinity`).
- Configurable FE JVM heap (`feSpec.jvmXmsMb`, `feSpec.jvmXmxMb`, `feSpec.jvmExtraOpts`) and BE tunables (`computeSpec.memLimitPct`, `computeSpec.maxCompactionThreads`).

## Upstream Maintenance & Upgrade Checklist

Whenever bumping `doris` (`fe`/`be`/`ms` images) or `doris-operator` versions in a Citadel stack YAML (`backend/src/citadel/resources/stacks/*.yml`), perform the following review:

1. **Diff the `DorisDisaggregatedCluster` CRD schema** installed by the target `doris-operator` version against `templates/dorisdisaggregatedcluster.yaml` (verify `requests`/`limits` placement, `metaService.fdb`, `feSpec.service`, `feSpec.annotations`, `feSpec.envVars`, `feSpec.systemInitialization`, and `computeGroups[]`).
2. **Diff upstream chart defaults** from `apache/doris-operator` (`helm-charts/doris-disaggregated`) against `values.yaml` and `templates/{fe,ms,be}-configmap.yaml`:
   - Check new required `fe.conf`, `be.conf`, or `doris_cloud.conf` flags (e.g., `enable_fqdn_mode`, `file_cache_path`, `brpc_listen_port`, JVM flags for newer JDKs).
   - Confirm cluster-prefixed ConfigMap helper names (`fe.configmap.name`, `ms.configmap.name`, `be.configmap.name`) are preserved and never revert to hardcoded names.
3. **Update `Chart.yaml` `appVersion`** to match the target Doris version and bump the chart version.
4. **Verify locally** with `helm lint charts/doris-disaggregated` and `helm template` checks for both same-cluster FDB (`configMapNamespaceName`) and cross-cluster FDB (`address`) plus `feSpec.cloudUniqueId`.
5. **Release & sync stacks**: Release the chart via `dxc-release doris-disaggregated full`, update the stack YAML entry under `configuration.components.doris.charts.disaggregated`, and run `dxc stack import`.

<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->
