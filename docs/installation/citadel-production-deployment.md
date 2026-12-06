# Citadel Production Deployment (Kubernetes & Helm)

This guide covers deploying the **Citadel** control plane in production on Kubernetes using the official OCI Helm chart (`oci://ghcr.io/dataxera/citadel/charts/citadel`) or the one-line installer script.

---

## Option 1: One-Line Quick Install (Recommended)

Run the installer on **either an existing Kubernetes cluster or a fresh Linux VM** (with no Kubernetes installed yet):

```bash
curl -fsSL https://raw.githubusercontent.com/dataxera/citadel/main/scripts/install.sh | bash
```

The installer automatically:
1. **Bootstraps single-node K3s + Cilium CNI + Helm** on a fresh Linux VM if no Kubernetes cluster or kubeconfig is detected (or pass `--bootstrap-k3s` explicitly, or `--no-bootstrap-k3s` to require an existing cluster). It applies the OS `sysctl` and `k3s.service.d/limits.conf` tuning, disables Flannel, `kube-proxy`, Traefik, and ServiceLB so nothing conflicts with Citadel's Envoy Gateway and Cilium L2 LoadBalancer, and installs Cilium CNI. For multi-node production clusters with OpenEBS LVM storage, see [K3s Quickstart Setup](k3s-quickstart.md) first.
2. Installs the **CloudNativePG** operator if not already present (`--skip-cnpg` to skip).
3. Installs **cert-manager** if not already present (`--skip-cert-manager` to skip) and provisions a self-signed CA certificate for Citadel HTTPS (`--no-tls` to disable, `--tls-san <host-or-ip>` to add extra SANs). Node `ExternalIP` and `InternalIP` addresses are automatically added to the TLS SANs.
4. Generates `CITADEL_FERNET_KEY`, `CITADEL_JWT_SECRET`, and a random initial admin password in a persistent Kubernetes `Secret` (`citadel-secrets`) so future `helm upgrade` runs never overwrite your encryption key.
5. Deploys Citadel, CloudNativePG PostgreSQL, and Valkey via Helm with HTTPS enabled on port `443` (`NodePort` `31280` by default, or overridden by your `--values` file).

### Common Installer Flags

Pass flags after `bash -s --` (your `--values` file always overrides installer defaults):

```bash
curl -fsSL https://raw.githubusercontent.com/dataxera/citadel/main/scripts/install.sh | bash -s -- \
  --namespace citadel \
  --release citadel \
  --values values-prod.yaml \
  --verify
```

### Complete Installer Options & Environment Variables

| Flag | Environment Variable | Default | Description |
| :--- | :--- | :--- | :--- |
| `-n, --namespace <ns>` | `CITADEL_NAMESPACE` | `citadel` | Target Kubernetes namespace |
| `-r, --release <name>` | `CITADEL_RELEASE` | `citadel` | Helm release name |
| `-v, --version <ver>` | `CITADEL_VERSION` | *(latest)* | Citadel Helm chart version |
| `--admin-user <user>` | `CITADEL_ADMIN_USER` | `admin` | Initial superadmin username |
| `--admin-password <pass>` | `CITADEL_ADMIN_PASSWORD` | *(random)* | Initial superadmin password |
| `--bootstrap-k3s` | `CITADEL_BOOTSTRAP_K3S=true` | `auto` | Install single-node K3s (with Cilium CNI & OS tuning) + Helm |
| `--no-bootstrap-k3s` | `CITADEL_BOOTSTRAP_K3S=false` | `auto` | Require an existing Kubernetes cluster |
| `--k3s-node-ip <ip>` | `CITADEL_K3S_NODE_IP` | *(auto)* | Primary node IPv4 for K3s + Cilium API endpoint |
| `--openebs-lvm-vg <vg>` | `CITADEL_OPENEBS_LVM_VG` | *(empty)* | Install OpenEBS `lvm-localpv` during K3s bootstrap using existing LVM VG `<vg>` |
| `--skip-cnpg` | `CITADEL_SKIP_CNPG` | `false` | Skip installing CloudNativePG operator |
| `--skip-cert-manager` | `CITADEL_SKIP_CERT_MANAGER` | `false` | Skip installing cert-manager |
| `--no-tls` | `CITADEL_TLS_ENABLED=false` | `true` | Disable TLS and expose Citadel over HTTP (port `80`) |
| `--tls-san <host-or-ip>` | `CITADEL_TLS_SANS` | *(empty)* | Extra DNS/IP SANs for TLS cert (repeatable or comma-separated) |
| `--cluster` | `CITADEL_CLUSTER` | `false` | Deploy 3-node HA PostgreSQL and Valkey |
| `--backup-destination <uri>` | `CITADEL_BACKUP_DESTINATION` | *(empty)* | Enable CNPG Barman S3 backup (e.g. `s3://bucket/path`) |
| `--backup-endpoint <url>` | `CITADEL_BACKUP_ENDPOINT` | *(empty)* | Optional S3-compatible endpoint URL for Barman |
| `--backup-access-key <key>` | `CITADEL_BACKUP_ACCESS_KEY` | *(empty)* | S3 access key ID for Barman backups |
| `--backup-secret-key <sec>` | `CITADEL_BACKUP_SECRET_KEY` | *(empty)* | S3 secret access key for Barman backups |
| `--backup-schedule <cron>` | `CITADEL_BACKUP_SCHEDULE` | `0 0 0 * * *` | CNPG `ScheduledBackup` cron |
| `--backup-retention <policy>` | `CITADEL_BACKUP_RETENTION` | `30d` | Barman backup retention policy |
| `-f, --values <file>` | `CITADEL_VALUES_FILE` | *(empty)* | Custom Helm values YAML (overrides installer defaults) |
| `--dry-run` | `CITADEL_DRY_RUN` | `false` | Print generated values & Helm command without applying |
| `--verify` | `CITADEL_VERIFY` | `false` | Run `helm test` and `/health` check after deployment |
| `-y, --yes` | `CITADEL_ASSUME_YES` | `false` | Skip confirmation prompt (required for non-interactive runs without `--version`) |

> [!IMPORTANT]
> Back up `CITADEL_FERNET_KEY` from the `citadel-secrets` Secret immediately after installation:
> ```bash
> kubectl -n citadel get secret citadel-secrets -o jsonpath='{.data.CITADEL_FERNET_KEY}' | base64 -d && echo
> ```
> If you lose this key, previously encrypted credentials (cluster kubeconfigs, S3 secrets, database passwords) cannot be decrypted.

---

## Option 2: Manual Helm Deployment

### Prerequisites

- **Kubernetes** 1.28+ (see [K3s Quickstart Setup](k3s-quickstart.md) and [Hardware Requirements](production-hardware-requirements.md))
- **Helm** `v3.14+`
- **CloudNativePG Operator** (required when `postgresql.enabled: true`, the default)
- **cert-manager** (required when `tls.enabled: true`, the default; install via `helm upgrade --install cert-manager jetstack/cert-manager --namespace cert-manager --create-namespace --set crds.enabled=true --wait`)
- **Gateway API CRDs & Envoy Gateway** (optional, required when exposing Citadel via `gateway.enabled: true` or `httpRoute.enabled: true`)

Install the CloudNativePG operator if not already present:

```bash
helm repo add cnpg https://cloudnative-pg.github.io/charts
helm repo update
helm upgrade --install cnpg cnpg/cloudnative-pg \
  --namespace cnpg-system \
  --create-namespace \
  --wait
```

### 1. Create the Secrets

Create a dedicated `Secret` before installing so Helm upgrades never rotate or overwrite your encryption key:

```bash
kubectl create namespace citadel

FERNET_KEY=$(python3 -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())")
JWT_SECRET=$(openssl rand -hex 24)

kubectl -n citadel create secret generic citadel-secrets \
  --from-literal=CITADEL_FERNET_KEY="$FERNET_KEY" \
  --from-literal=CITADEL_JWT_SECRET="$JWT_SECRET" \
  --from-literal=CITADEL_DEFAULT_ADMIN_USERNAME="admin" \
  --from-literal=CITADEL_DEFAULT_ADMIN_PASSWORD="<strong-admin-password>"
```

### 2. Configure `values-prod.yaml`

Create a `values-prod.yaml` tailored to your environment:

```yaml
replicaCount: 2

service:
  type: ClusterIP
  port: 80

# Expose Citadel via Kubernetes Gateway API (Envoy Gateway)
gateway:
  enabled: true
  gatewayClassName: envoy-gateway
  listeners:
    - name: http
      protocol: HTTP
      port: 80
      allowedRoutes:
        namespaces:
          from: Same

httpRoute:
  enabled: true
  hostnames:
    - citadel.example.com

secret:
  existingSecret: citadel-secrets

resources:
  requests:
    cpu: 250m
    memory: 512Mi
  limits:
    cpu: 1000m
    memory: 1Gi

worker:
  replicaCount: 2
  resources:
    requests:
      cpu: 250m
      memory: 512Mi
    limits:
      cpu: 1000m
      memory: 1Gi

postgresql:
  enabled: true
  instances: 3
  storage:
    size: 20Gi

valkey:
  enabled: true
  replica:
    enabled: true
    replicas: 2
    persistence:
      enabled: true
      size: 5Gi
```

> [!TIP]
> **Using an Existing Gateway, Custom TLS Issuer, or OIDC/SSO**:
> - To terminate TLS at an existing shared `Gateway` or `Ingress` instead of the Citadel pod, set `tls.enabled: false` and `service.port: 80` in `values-prod.yaml` (and set `gateway.enabled: false` / `httpRoute.parentRefs` as needed).
> - To use an existing `cert-manager` `Issuer` or `ClusterIssuer` (such as Let's Encrypt or a corporate CA), set `tls.certManager.existingIssuer` and `tls.certManager.existingIssuerKind` (and add your domain to `tls.dnsNames`).
> - To enable OIDC/SSO, add `CITADEL_OIDC_ISSUER`, `CITADEL_OIDC_CLIENT_ID`, and `CITADEL_OIDC_CLIENT_SECRET` to `citadel-secrets` (see [Configuration, Authentication & Security](../admin/configuration-and-security.md)).
> - To use an external PostgreSQL or Redis instance, set `postgresql.enabled: false` / `valkey.enabled: false` and provide `CITADEL_DB_*` / `CITADEL_CELERY_*` keys in `citadel-secrets`.

### 3. Install Citadel

```bash
helm upgrade --install citadel oci://ghcr.io/dataxera/citadel/charts/citadel \
  --version 0.2.0 \
  --namespace citadel \
  --create-namespace \
  -f values-prod.yaml \
  --wait --timeout 10m
```

---

## Verification

Check that all pods (`api`, `worker`, `beat`, `db`, and `valkey`) are running:

```bash
kubectl -n citadel get pods
```

Run the Helm connection test:

```bash
helm -n citadel test citadel
```

Check the `/health` endpoint via port-forward or your Gateway hostname:

```bash
kubectl -n citadel port-forward svc/citadel 8443:443
curl -kfsS https://localhost:8443/health
```

---

## Upgrading

To upgrade to a new chart version:

```bash
helm upgrade citadel oci://ghcr.io/dataxera/citadel/charts/citadel \
  --version <new-version> \
  --namespace citadel \
  -f values-prod.yaml \
  --wait
```

The `init-db-migration` initContainer automatically runs `dxc db migrate && dxc stack import` before the new API pods start.

<!--
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
-->
