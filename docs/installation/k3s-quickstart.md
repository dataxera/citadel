# K3s Quickstart Setup (Cilium + OpenEBS LVM)

This guide sets up a **K3s** Kubernetes cluster tailored for Citadel's data and AI workloads (PostgreSQL, Doris, Kafka, Trino, NiFi, Airflow, Elasticsearch/Solr). It replaces Flannel/ServiceLB with **Cilium CNI** and replaces `local-path-provisioner` with **OpenEBS `lvm-localpv`** for hard volume quotas and capacity visibility.

---

## 1. Minimum & Recommended Requirements

> [!TIP]
> For multi-node production cluster sizing (Standard vs. Separate Control Plane) and detailed disk partitioning layouts, see [Production Cluster Hardware Requirements](production-hardware-requirements.md).

### Minimum (Lab / Evaluation)
- **CPU**: 8 vCPU
- **RAM**: 32 GB
- **OS Disk**: 50 GB SSD/NVMe
- **Data Disk**: 100 GB+ raw unformatted block device (e.g., `/dev/sdb` or `/dev/nvme1n1`) for LVM
- **OS**: Ubuntu 22.04/24.04 LTS, Rocky Linux 9, or Debian 12 (Linux kernel **5.10+** for Cilium eBPF)

### Recommended (Single-Node Enterprise / Full Data Stack)
- **CPU**: 32 vCPU
- **RAM**: 128 GB
- **OS Disk**: 100 GB+ NVMe (`/`, `/var/lib/rancher/k3s`, `/var/lib/kubelet`)
- **Data Disk**: Dedicated NVMe/RAID volume (e.g., 1 TB+ on `/dev/nvme1n1`) dedicated to the LVM VolumeGroup so workload data never fills the root filesystem.

### Required Tools on the Node (or Admin Workstation)
- `curl`, `lvm2`, `helm` (v3.14+), `kubectl`, `cilium` CLI

```bash
# Ubuntu/Debian
sudo apt-get update && sudo apt-get install -y curl lvm2 jq open-iscsi

# RHEL/Rocky
sudo dnf install -y curl lvm2 jq iscsi-initiator-utils
```

---

## 2. OS Tuning & `ulimits` (32 vCPU / 128 GB RAM Node)

Data platform components (Elasticsearch/Solr `mmap`, Kafka open file descriptors, Apache Doris BE, NiFi, and PostgreSQL) quickly exhaust default Linux limits on a 32 vCPU / 128 GB RAM node. Apply these settings **before** installing K3s.

### Kernel `sysctl` Parameters

Create `/etc/sysctl.d/99-citadel-k8s.conf`:

```bash
sudo tee /etc/sysctl.d/99-citadel-k8s.conf <<'EOF'
# Required for Elasticsearch / OpenSearch / Doris BE mmap allocations
vm.max_map_count = 2621440

# Keep swap enabled for stability while minimizing unnecessary swapping
vm.swappiness = 1

# File descriptors & inotify watches for many containers/pods (32 vCPU / 128 GB)
fs.file-max = 2097152
fs.nr_open = 2097152
fs.inotify.max_user_watches = 1048576
fs.inotify.max_user_instances = 8192
fs.aio-max-nr = 1048576

# Network & connection tracking tuning for high-throughput Kafka/Trino/Cilium
net.core.somaxconn = 32768
net.core.netdev_max_backlog = 16384
net.ipv4.ip_local_port_range = 1024 65535
net.ipv4.tcp_max_syn_backlog = 8192
net.ipv4.ip_forward = 1
net.ipv6.conf.all.forwarding = 1
EOF

sudo sysctl --system
```

### PAM / Shell `ulimits`

Create `/etc/security/limits.d/99-citadel.conf`:

```bash
sudo tee /etc/security/limits.d/99-citadel.conf <<'EOF'
* soft nofile 1048576
* hard nofile 1048576
* soft nproc  65536
* hard nproc  65536
* soft memlock unlimited
* hard memlock unlimited
root soft nofile 1048576
root hard nofile 1048576
root soft nproc  65536
root hard nproc  65536
EOF
```

### Systemd Limits for `k3s`

Systemd services do **not** inherit `/etc/security/limits.d/`. Configure a systemd drop-in for `k3s` so containerd and all pods inherit elevated limits:

```bash
sudo mkdir -p /etc/systemd/system/k3s.service.d
sudo tee /etc/systemd/system/k3s.service.d/limits.conf <<'EOF'
[Service]
LimitNOFILE=1048576
LimitNPROC=65536
LimitMEMLOCK=infinity
TasksMax=infinity
EOF

sudo systemctl daemon-reload
```

---

## 3. Install K3s

Install K3s with:
- `--flannel-backend=none` and `--disable-network-policy` (so Cilium provides CNI and NetworkPolicy)
- `--disable=kube-proxy` (optional; recommended if using Cilium eBPF kube-proxy replacement)
- `--disable=traefik` and `--disable=servicelb` (Citadel uses Envoy Gateway and Cilium L2 LoadBalancer)
- `--disable=local-storage` (since we will use OpenEBS `lvm-localpv` instead of `local-path-provisioner`)
- `--cluster-init` (enables embedded `etcd` instead of SQLite, required for snapshots and DR)

```bash
curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="server \
  --cluster-init \
  --flannel-backend=none \
  --disable-network-policy \
  --disable-kube-proxy \
  --disable=traefik \
  --disable=servicelb \
  --disable=local-storage \
  --cluster-cidr=10.42.0.0/16 \
  --service-cidr=10.43.0.0/16 \
  --write-kubeconfig-mode=644" sh -
```

Configure `kubectl` for your user:

```bash
mkdir -p ~/.kube
sudo cp /etc/rancher/k3s/k3s.yaml ~/.kube/config
sudo chown "$(id -u):$(id -g)" ~/.kube/config
export KUBECONFIG=~/.kube/config
```

> [!NOTE]
> The node will show `NotReady` until **Cilium CNI** is installed in the next step.

---

## 4. Install Cilium CNI

### Install Cilium CLI & Helm Repo

```bash
CILIUM_CLI_VERSION=$(curl -s https://raw.githubusercontent.com/cilium/cilium-cli/main/stable.txt)
curl -L --fail --remote-name-all "https://github.com/cilium/cilium-cli/releases/download/${CILIUM_CLI_VERSION}/cilium-linux-amd64.tar.gz"
sudo tar xzvfC cilium-linux-amd64.tar.gz /usr/local/bin
rm -f cilium-linux-amd64.tar.gz

helm repo add cilium https://helm.cilium.io/
helm repo update
```

### Deploy Cilium with eBPF Kube-Proxy Replacement & L2 LoadBalancer

Replace `<NODE_IP>` with your node's primary IP (e.g., `10.210.14.10`):

```bash
NODE_IP="<NODE_IP>"

helm install cilium cilium/cilium \
  --namespace kube-system \
  --set kubeProxyReplacement=true \
  --set k8sServiceHost="${NODE_IP}" \
  --set k8sServicePort=6443 \
  --set l2announcements.enabled=true \
  --set externalIPs.enabled=true \
  --set ipam.operator.clusterPoolIPv4PodCIDRList="10.42.0.0/16" \
  --set hubble.relay.enabled=true \
  --set hubble.ui.enabled=true
```

Wait for Cilium and the node to become ready:

```bash
cilium status --wait
kubectl get nodes
```

### Configure Cilium L2 LoadBalancer IP Pool

Create an IP pool using an unused IP range on your node's L2 subnet (adjust `10.210.14.230-10.210.14.240` and `eth0` to match your network):

```bash
kubectl apply -f - <<EOF
apiVersion: cilium.io/v2alpha1
kind: CiliumLoadBalancerIPPool
metadata:
  name: citadel-pool
spec:
  blocks:
    - start: 10.210.14.230
      stop: 10.210.14.240
---
apiVersion: cilium.io/v2alpha1
kind: CiliumL2AnnouncementPolicy
metadata:
  name: citadel-l2-policy
spec:
  externalIPs: true
  loadBalancerIPs: true
  interfaces:
    - ^eth0$
EOF
```

---

## 5. Install OpenEBS `lvm-localpv` (Standalone)

Using `openebs/lvm-localpv` standalone avoids installing the full OpenEBS umbrella while giving you **hard LVM volume size enforcement** and **capacity-aware scheduling**.

### 5.1 Prepare the LVM VolumeGroup on Your Data Disk

Identify your dedicated data disk (e.g., `/dev/nvme1n1` or `/dev/sdb`) and create a VolumeGroup named `vg_citadel`:

```bash
# WARNING: Ensure /dev/nvme1n1 has no existing data you need!
sudo pvcreate /dev/nvme1n1
sudo vgcreate vg_citadel /dev/nvme1n1

# Verify the VolumeGroup
sudo vgs
```

### 5.2 Install `openebs/lvm-localpv` via Helm

```bash
helm repo add openebs-lvm https://openebs.github.io/lvm-localpv
helm repo update

helm install openebs-lvm openebs-lvm/lvm-localpv \
  --namespace openebs \
  --create-namespace \
  --set lvmNode.kubeletDir="/var/lib/kubelet"
```

Verify the CSI pods are running:

```bash
kubectl get pods -n openebs
```

### 5.3 Create the Default `StorageClass`

Create a `StorageClass` pointing to `vg_citadel` with `WaitForFirstConsumer` (ensures pods are scheduled to a node with enough free LVM space) and `allowVolumeExpansion: true`:

```bash
kubectl apply -f - <<EOF
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: openebs-lvm
  annotations:
    storageclass.kubernetes.io/is-default-class: "true"
provisioner: local.csi.openebs.io
volumeBindingMode: WaitForFirstConsumer
reclaimPolicy: Delete
allowVolumeExpansion: true
parameters:
  storage: "lvm"
  volgroup: "vg_citadel"
  fsType: "ext4"
EOF
```

Verify `CSIStorageCapacity` and default StorageClass:

```bash
kubectl get sc
kubectl get csistoragecapacities -A
```

---

## 6. DNS Configuration (Pointing to Ingress / Gateway)

Citadel exposes deployed services (Airflow, Superset, Trino, Ranger, etc.) via Kubernetes Ingress / Envoy Gateway using subdomains under your project's `ingress_domain` (for example, `*.apps.citadel.example.com`).

### 6.1 Find Your Ingress / Gateway External IP

After installing your Ingress / Envoy Gateway controller, check its `LoadBalancer` IP assigned by Cilium:

```bash
kubectl get svc -A --field-selector spec.type=LoadBalancer
```

Assume the assigned `EXTERNAL-IP` is `10.210.14.230`.

### 6.2 Production DNS (Corporate DNS / Route53 / CoreDNS)

Create a wildcard `A` record in your DNS provider:

```text
*.apps.citadel.example.com.   IN A   10.210.14.230
```

### 6.3 Lab / On-Premise Quick DNS (`dnsmasq`)

If you do not have a corporate DNS server for a lab environment, you can run `dnsmasq` on your jumpbox/router or configure `/etc/NetworkManager/dnsmasq.d/citadel.conf`:

```text
address=/.apps.citadel.local/10.210.14.230
```

Verify resolution from a client machine:

```bash
dig +short test.apps.citadel.example.com
# Expected output: 10.210.14.230
```

---

## 7. IPv6 Egress Routing (Dual-Stack S3 Endpoints & FoundationDB Backups)

Some data-platform clients—most notably **FoundationDB `fdbbackup` / `backup_agent`**—attempt to connect using IPv6 (`AAAA`) records whenever a remote S3 endpoint returns both IPv4 and IPv6 DNS records (for example, S3 endpoints behind Cloudflare or dual-stack cloud endpoints). On an IPv4-only cluster without IPv6 egress, these connections fail with `N2_ConnectError` (`Network is unreachable`).

You can resolve this either by **enabling IPv6 egress routing on your cluster nodes** (Option A, recommended if your network has IPv6 internet access) or by **suppressing `AAAA` records in CoreDNS** on strictly IPv4-only networks (Option B).

### Option A: Enable IPv6 Egress Routing on K3s + Cilium Nodes

#### 7.1 Verify Host IPv6 Connectivity & Enable IPv6 Forwarding

On **every cluster node**, confirm the host has a working IPv6 default route and enable IPv6 packet forwarding:

```bash
# 1. Verify the node has a global IPv6 address and default route
ip -6 route show default
curl -6 -I https://cloudflare.com

# 2. Enable IPv6 forwarding persistently
cat <<EOF | sudo tee /etc/sysctl.d/99-citadel-ipv6.conf
net.ipv6.conf.all.disable_ipv6 = 0
net.ipv6.conf.default.disable_ipv6 = 0
net.ipv6.conf.all.forwarding = 1
EOF

sudo sysctl --system
```

> **Note:** Ensure your host firewall (`ufw`, `firewalld`, or `nftables`) and upstream router allow outbound IPv6 TCP port `443` traffic from the cluster nodes.

#### 7.2 Configure Dual-Stack CIDRs in K3s

Add IPv6 pod and service CIDRs (using a Unique Local Address prefix such as `fd00:10:42::/56` and `fd00:10:43::/112`) to `/etc/rancher/k3s/config.yaml` on your server nodes:

```yaml
cluster-cidr: "10.42.0.0/16,fd00:10:42::/56"
service-cidr: "10.43.0.0/16,fd00:10:43::/112"
```

Restart K3s on server nodes (`sudo systemctl restart k3s`) and agent nodes (`sudo systemctl restart k3s-agent`).

#### 7.3 Enable IPv6 & IPv6 Masquerading in Cilium

Upgrade your Cilium Helm release to allocate IPv6 pod addresses and masquerade (NAT66) outbound IPv6 traffic from ULA pod addresses to each node's routable IPv6 address:

```bash
NODE_IP="<NODE_IP>"

helm upgrade cilium cilium/cilium \
  --namespace kube-system \
  --reuse-values \
  --set ipv6.enabled=true \
  --set ipam.operator.clusterPoolIPv6PodCIDRList="fd00:10:42::/56" \
  --set enableIPv6Masquerade=true \
  --set bpf.masquerade=true

kubectl -n kube-system rollout restart ds/cilium
cilium status --wait
```

#### 7.4 Verify Pod IPv6 Egress

Run a quick test pod to confirm outbound IPv6 HTTPS connectivity works from inside the cluster:

```bash
kubectl run ipv6-egress-test --rm -it --restart=Never \
  --image=curlimages/curl -- \
  curl -6 -I https://cloudflare.com
```

You should receive an `HTTP/2 200` or `HTTP/2 301` response over IPv6.

---

### Option B: IPv4-Only Networks (Suppress `AAAA` Records in K3s CoreDNS)

If your datacenter or ISP does not provide IPv6 egress routing, you can instruct K3s CoreDNS to return an empty `NOERROR` response for `AAAA` queries targeting your dual-stack S3 domain (replace `s3.example.com` with your S3 endpoint hostname) using K3s's built-in `coredns-custom` ConfigMap:

```bash
kubectl apply -f - <<EOF
apiVersion: v1
kind: ConfigMap
metadata:
  name: coredns-custom
  namespace: kube-system
data:
  s3-ipv4-only.override: |
    template IN AAAA s3.example.com {
      rcode NOERROR
    }
EOF

kubectl -n kube-system rollout restart deployment/coredns
```

Pods (including `fdb-operator` and FoundationDB `backup_agent` pods) will then receive only the IPv4 `A` records for `s3.example.com`.
