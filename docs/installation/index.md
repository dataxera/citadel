# Citadel Installation & Kubernetes Operations Guide

This section covers deploying **Citadel** and setting up a production-ready **K3s** Kubernetes cluster with **Cilium CNI**, **OpenEBS LocalPV-LVM**, OS tuning, DNS, and **Disaster Recovery**.

## Guides

1. **[Production Cluster Hardware Requirements](production-hardware-requirements.md)**
   - Recommended hardware, NVMe/SSD endurance, and LACP networking specs for **Standard (Converged)** and **Separate Control Plane** production clusters.
   - Disk partitioning layouts for OS/`etcd`, ephemeral & logs (`kubelet`/`containerd`/`/var/log`), and OpenEBS `lvm-localpv` PVCs.
2. **[Citadel Production Deployment (Kubernetes & Helm)](citadel-production-deployment.md)**
   - One-line `curl` installer (`scripts/install.sh`) and official OCI Helm chart (`oci://ghcr.io/dataxera/citadel/charts/citadel`) deployment with PostgreSQL, Valkey, and Gateway API (`HTTPRoute`).
3. **[Citadel Quickstart (Single-Node Docker)](citadel-quickstart.md)**
   - Run the Citadel control plane (PostgreSQL, Redis, API, Celery Worker/Scheduler, and UI) on a single host using Docker / Docker Compose for local evaluation.
4. **[K3s Quickstart Setup](k3s-quickstart.md)**
   - Hardware & disk requirements.
   - OS `ulimits` and `sysctl` tuning for a **32 vCPU / 128 GB RAM** node running data platform workloads.
   - K3s installation (with embedded `etcd`, Flannel/Traefik/ServiceLB disabled).
   - **Cilium CNI** installation (eBPF kube-proxy replacement + L2 LoadBalancer IPAM).
   - **OpenEBS `lvm-localpv`** standalone installation for hard volume quotas and capacity-aware scheduling.
   - Wildcard DNS configuration pointing to your cluster Ingress / Gateway.
   - IPv6 egress routing (dual-stack K3s + Cilium) and IPv4-only CoreDNS `AAAA` suppression for dual-stack S3 endpoints.
5. **[K3s Disaster Recovery Guide](k3s-disaster-recovery.md)**
   - Connecting two K3s clusters with **Cilium ClusterMesh**.
   - Automated & S3-backed **etcd snapshots** and full cluster restore procedures.
