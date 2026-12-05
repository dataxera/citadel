#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+
#
# Citadel Kubernetes Quick Installer
# Supports both existing Kubernetes clusters and fresh Linux VMs (auto-bootstraps K3s + Helm).
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/dataxera/citadel/v0.2.0/scripts/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/dataxera/citadel/v0.2.0/scripts/install.sh | bash -s -- --bootstrap-k3s

set -euo pipefail

CITADEL_VERSION="${CITADEL_VERSION:-}"
CITADEL_NAMESPACE="${CITADEL_NAMESPACE:-citadel}"
CITADEL_RELEASE="${CITADEL_RELEASE:-citadel}"
CITADEL_CHART_OCI="${CITADEL_CHART_OCI:-oci://ghcr.io/dataxera/citadel/charts/citadel}"
CITADEL_ADMIN_USER="${CITADEL_ADMIN_USER:-admin}"
CITADEL_ADMIN_PASSWORD="${CITADEL_ADMIN_PASSWORD:-}"
CITADEL_SKIP_CNPG="${CITADEL_SKIP_CNPG:-false}"
CITADEL_SKIP_CERT_MANAGER="${CITADEL_SKIP_CERT_MANAGER:-false}"
CITADEL_TLS_ENABLED="${CITADEL_TLS_ENABLED:-true}"
CITADEL_TLS_SANS="${CITADEL_TLS_SANS:-}"
CITADEL_BOOTSTRAP_K3S="${CITADEL_BOOTSTRAP_K3S:-auto}"
CITADEL_VALUES_FILE="${CITADEL_VALUES_FILE:-}"
CITADEL_CLUSTER="${CITADEL_CLUSTER:-false}"
CITADEL_ASSUME_YES="${CITADEL_ASSUME_YES:-false}"
CITADEL_BACKUP_DESTINATION="${CITADEL_BACKUP_DESTINATION:-}"
CITADEL_BACKUP_ENDPOINT="${CITADEL_BACKUP_ENDPOINT:-}"
CITADEL_BACKUP_ACCESS_KEY="${CITADEL_BACKUP_ACCESS_KEY:-}"
CITADEL_BACKUP_SECRET_KEY="${CITADEL_BACKUP_SECRET_KEY:-}"
CITADEL_BACKUP_SCHEDULE="${CITADEL_BACKUP_SCHEDULE:-0 0 0 * * *}"
CITADEL_BACKUP_RETENTION="${CITADEL_BACKUP_RETENTION:-30d}"

usage() {
  cat <<EOF
Citadel Kubernetes Installer

Options:
  -n, --namespace <ns>             Kubernetes namespace (default: citadel)
  -r, --release <name>             Helm release name (default: citadel)
  -v, --version <ver>              Citadel Helm chart version (default: latest release)
      --admin-user <user>          Initial superadmin username (default: admin)
      --admin-password <pass>      Initial superadmin password (auto-generated if omitted)
      --bootstrap-k3s              Install single-node K3s + Helm if not already present
      --no-bootstrap-k3s           Never install K3s; require an existing Kubernetes cluster
      --skip-cnpg                  Skip installing CloudNativePG operator
      --skip-cert-manager          Skip installing cert-manager
      --no-tls                     Disable SSL/TLS and expose Citadel over plain HTTP
      --tls-san <host-or-ip>       Additional DNS/IP SAN for the TLS certificate (repeatable or comma-separated)
      --cluster                    Deploy 3-node HA setup for PostgreSQL and Valkey
      --backup-destination <uri>   Enable CNPG Barman backup to S3 URI (e.g. s3://bucket/path)
      --backup-endpoint <url>      Optional S3-compatible endpoint URL for Barman backups
      --backup-access-key <key>    S3 access key ID for Barman backups
      --backup-secret-key <sec>    S3 secret access key for Barman backups
      --backup-schedule <cron>     CNPG ScheduledBackup cron (default: "0 0 0 * * *")
      --backup-retention <policy>  Barman backup retention policy (default: 30d)
  -f, --values <file>              Additional Helm values YAML file
  -y, --yes                        Skip confirmation prompt when using latest detected version
  -h, --help                       Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -n|--namespace)
      CITADEL_NAMESPACE="$2"; shift 2 ;;
    -r|--release)
      CITADEL_RELEASE="$2"; shift 2 ;;
    -v|--version)
      CITADEL_VERSION="$2"; shift 2 ;;
    --admin-user)
      CITADEL_ADMIN_USER="$2"; shift 2 ;;
    --admin-password)
      CITADEL_ADMIN_PASSWORD="$2"; shift 2 ;;
    --bootstrap-k3s)
      CITADEL_BOOTSTRAP_K3S="true"; shift ;;
    --no-bootstrap-k3s)
      CITADEL_BOOTSTRAP_K3S="false"; shift ;;
    --skip-cnpg)
      CITADEL_SKIP_CNPG="true"; shift ;;
    --skip-cert-manager)
      CITADEL_SKIP_CERT_MANAGER="true"; shift ;;
    --no-tls)
      CITADEL_TLS_ENABLED="false"; shift ;;
    --tls-san)
      if [[ -n "$CITADEL_TLS_SANS" ]]; then
        CITADEL_TLS_SANS="${CITADEL_TLS_SANS},$2"
      else
        CITADEL_TLS_SANS="$2"
      fi
      shift 2 ;;
    --cluster)
      CITADEL_CLUSTER="true"; shift ;;
    --backup-destination)
      CITADEL_BACKUP_DESTINATION="$2"; shift 2 ;;
    --backup-endpoint)
      CITADEL_BACKUP_ENDPOINT="$2"; shift 2 ;;
    --backup-access-key)
      CITADEL_BACKUP_ACCESS_KEY="$2"; shift 2 ;;
    --backup-secret-key)
      CITADEL_BACKUP_SECRET_KEY="$2"; shift 2 ;;
    --backup-schedule)
      CITADEL_BACKUP_SCHEDULE="$2"; shift 2 ;;
    --backup-retention)
      CITADEL_BACKUP_RETENTION="$2"; shift 2 ;;
    -f|--values)
      CITADEL_VALUES_FILE="$2"; shift 2 ;;
    -y|--yes)
      CITADEL_ASSUME_YES="true"; shift ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      echo "Unknown option: $1" >&2
      usage
      exit 1 ;;
  esac
done

log() { echo "[citadel-install] $*"; }
err() { echo "[citadel-install] ERROR: $*" >&2; exit 1; }

resolve_latest_version() {
  local latest=""
  latest=$(helm show chart "$CITADEL_CHART_OCI" 2>/dev/null \
    | grep -m1 '^version:' \
    | sed -E "s/^version:[[:space:]]*[\"']?([^\"'[:space:]]+)[\"']?/\1/" || true)

  [[ -n "$latest" ]] || err "Unable to determine the latest Citadel chart version from ${CITADEL_CHART_OCI}. Set CITADEL_VERSION or pass --version <ver>."
  echo "$latest"
}

SUDO=""
if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  if command -v sudo >/dev/null 2>&1; then
    SUDO="sudo"
  fi
fi

bootstrap_k3s_and_helm() {
  [[ "$(uname -s)" == "Linux" ]] || err "Automatic K3s bootstrap is only supported on Linux. Please install Kubernetes/Helm manually."
  command -v curl >/dev/null 2>&1 || err "curl is required to bootstrap K3s and Helm."

  if [[ ! -f /etc/rancher/k3s/k3s.yaml ]] && ! command -v k3s >/dev/null 2>&1; then
    log "Installing single-node K3s..."
    curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="server --cluster-init --disable=traefik --disable=servicelb --write-kubeconfig-mode=644" $SUDO sh -
  else
    log "K3s is already installed."
  fi

  if [[ -f /etc/rancher/k3s/k3s.yaml ]]; then
    mkdir -p "${HOME}/.kube"
    $SUDO cp /etc/rancher/k3s/k3s.yaml "${HOME}/.kube/config"
    $SUDO chown "$(id -u):$(id -g)" "${HOME}/.kube/config"
    export KUBECONFIG="${HOME}/.kube/config"
  fi

  if ! command -v helm >/dev/null 2>&1; then
    log "Installing Helm..."
    curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | $SUDO bash
  fi

  log "Waiting for K3s node to become Ready..."
  kubectl wait --for=condition=Ready node --all --timeout=120s
}

# 0. Bootstrap K3s + Helm on fresh Linux VMs if requested or if no Kubernetes tools/config exist
if [[ "$CITADEL_BOOTSTRAP_K3S" == "true" ]]; then
  bootstrap_k3s_and_helm
elif [[ "$CITADEL_BOOTSTRAP_K3S" == "auto" ]]; then
  if ! command -v kubectl >/dev/null 2>&1 && [[ ! -f "${HOME}/.kube/config" ]] && [[ ! -f /etc/rancher/k3s/k3s.yaml ]]; then
    if [[ "$(uname -s)" == "Linux" ]]; then
      log "No Kubernetes cluster detected on this Linux host. Bootstrapping single-node K3s + Helm..."
      bootstrap_k3s_and_helm
    fi
  fi
fi

command -v kubectl >/dev/null 2>&1 || err "kubectl is required. Pass --bootstrap-k3s on Linux or install kubectl from https://kubernetes.io/docs/tasks/tools/"
command -v helm >/dev/null 2>&1 || err "helm (v3.14+) is required. Install it from https://helm.sh/docs/intro/install/"

if [[ -z "$CITADEL_VERSION" ]]; then
  log "CITADEL_VERSION is not set. Checking latest chart version from ${CITADEL_CHART_OCI}..."
  CITADEL_VERSION="$(resolve_latest_version)"
  log "Latest Citadel chart version: ${CITADEL_VERSION}"
  if [[ "$CITADEL_ASSUME_YES" != "true" ]]; then
    if [[ -r /dev/tty ]]; then
      read -r -p "[citadel-install] Proceed with installing Citadel ${CITADEL_VERSION}? [y/N] " REPLY </dev/tty
    elif [[ -t 0 ]]; then
      read -r -p "[citadel-install] Proceed with installing Citadel ${CITADEL_VERSION}? [y/N] " REPLY
    else
      err "Non-interactive shell detected and CITADEL_VERSION is not set. Set CITADEL_VERSION, pass --version <ver>, or pass --yes."
    fi
    case "${REPLY:-}" in
      [yY]|[yY][eE][sS]) ;;
      *)
        log "Installation cancelled."
        exit 0 ;;
    esac
  fi
fi

if ! kubectl cluster-info >/dev/null 2>&1; then
  err "Cannot connect to a Kubernetes cluster. Configure KUBECONFIG or re-run with --bootstrap-k3s on a Linux VM."
fi

# 1. Install CloudNativePG operator if needed
if [[ "$CITADEL_SKIP_CNPG" != "true" ]]; then
  if ! kubectl get crd clusters.postgresql.cnpg.io >/dev/null 2>&1; then
    log "CloudNativePG CRD not found. Installing CloudNativePG operator..."
    helm repo add cnpg https://cloudnative-pg.github.io/charts >/dev/null 2>&1 || true
    helm repo update cnpg >/dev/null
    helm upgrade --install cnpg cnpg/cloudnative-pg \
      --namespace cnpg-system \
      --create-namespace \
      --wait --timeout 5m
    log "CloudNativePG operator installed."
  else
    log "CloudNativePG operator already present."
  fi
fi

# 1b. Install cert-manager if TLS is enabled and CRDs are not present
if [[ "$CITADEL_TLS_ENABLED" == "true" && "$CITADEL_SKIP_CERT_MANAGER" != "true" ]]; then
  if ! kubectl get crd certificates.cert-manager.io >/dev/null 2>&1; then
    log "cert-manager CRD not found. Installing cert-manager..."
    helm repo add jetstack https://charts.jetstack.io >/dev/null 2>&1 || true
    helm repo update jetstack >/dev/null
    helm upgrade --install cert-manager jetstack/cert-manager \
      --namespace cert-manager \
      --create-namespace \
      --set crds.enabled=true \
      --wait --timeout 5m
    log "cert-manager installed."
  else
    log "cert-manager already present."
  fi
fi

# 2. Ensure namespace exists
kubectl get namespace "$CITADEL_NAMESPACE" >/dev/null 2>&1 || kubectl create namespace "$CITADEL_NAMESPACE"

# 3. Create persistent secret if it does not already exist
SECRET_NAME="${CITADEL_RELEASE}-secrets"
GENERATED_PASSWORD=""

generate_fernet_key() {
  if command -v python3 >/dev/null 2>&1; then
    python3 -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
  elif command -v openssl >/dev/null 2>&1; then
    openssl rand -base64 32 | tr '+/' '-_'
  else
    err "Either python3 or openssl is required to generate CITADEL_FERNET_KEY."
  fi
}

generate_random_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 24
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c "import secrets; print(secrets.token_hex(24))"
  else
    err "Either python3 or openssl is required to generate random secrets."
  fi
}

if ! kubectl -n "$CITADEL_NAMESPACE" get secret "$SECRET_NAME" >/dev/null 2>&1; then
  log "Generating encryption and authentication secrets in Secret '${SECRET_NAME}'..."
  FERNET_KEY="$(generate_fernet_key)"
  JWT_SECRET="$(generate_random_secret)"
  if [[ -z "$CITADEL_ADMIN_PASSWORD" ]]; then
    CITADEL_ADMIN_PASSWORD="$(generate_random_secret)"
    GENERATED_PASSWORD="$CITADEL_ADMIN_PASSWORD"
  fi

  kubectl -n "$CITADEL_NAMESPACE" create secret generic "$SECRET_NAME" \
    --from-literal=CITADEL_FERNET_KEY="$FERNET_KEY" \
    --from-literal=CITADEL_JWT_SECRET="$JWT_SECRET" \
    --from-literal=CITADEL_DEFAULT_ADMIN_USERNAME="$CITADEL_ADMIN_USER" \
    --from-literal=CITADEL_DEFAULT_ADMIN_PASSWORD="$CITADEL_ADMIN_PASSWORD"

  log "IMPORTANT: Back up CITADEL_FERNET_KEY from secret '${SECRET_NAME}' in namespace '${CITADEL_NAMESPACE}'."
else
  log "Using existing Secret '${SECRET_NAME}' in namespace '${CITADEL_NAMESPACE}'."
fi

# 4. Install or upgrade Citadel Helm chart
NODE_IPS=$(kubectl get nodes -o jsonpath='{.items[*].status.addresses[?(@.type=="InternalIP")].address}' 2>/dev/null || true)
NODE_IP=""
for ip in $NODE_IPS; do
  if [[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    NODE_IP="$ip"
    break
  fi
done
if [[ -z "$NODE_IP" ]]; then
  for ip in $NODE_IPS; do
    NODE_IP="[$ip]"
    break
  done
fi

HELM_ARGS=(
  upgrade --install "$CITADEL_RELEASE" "$CITADEL_CHART_OCI"
  --version "$CITADEL_VERSION"
  --namespace "$CITADEL_NAMESPACE"
  --create-namespace
  --set "secret.existingSecret=${SECRET_NAME}"
  --set "service.type=NodePort"
  --wait --timeout 10m
)

if [[ "$CITADEL_TLS_ENABLED" == "true" ]]; then
  TLS_DNS_IDX=0
  TLS_IP_IDX=0
  ADDED_IPS=""
  for ip in $NODE_IPS; do
    [[ -z "$ip" ]] && continue
    case " $ADDED_IPS " in
      *" $ip "*) continue ;;
    esac
    ADDED_IPS="$ADDED_IPS $ip"
    HELM_ARGS+=(--set-string "tls.ipAddresses[${TLS_IP_IDX}]=${ip}")
    TLS_IP_IDX=$((TLS_IP_IDX + 1))
  done
  if [[ -n "$CITADEL_TLS_SANS" ]]; then
    IFS=',' read -ra SAN_LIST <<< "$CITADEL_TLS_SANS"
    for san in "${SAN_LIST[@]}"; do
      san="${san//[[:space:]]/}"
      [[ -z "$san" ]] && continue
      if [[ "$san" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ || "$san" == *:* ]]; then
        HELM_ARGS+=(--set-string "tls.ipAddresses[${TLS_IP_IDX}]=${san}")
        TLS_IP_IDX=$((TLS_IP_IDX + 1))
      else
        HELM_ARGS+=(--set-string "tls.dnsNames[${TLS_DNS_IDX}]=${san}")
        TLS_DNS_IDX=$((TLS_DNS_IDX + 1))
      fi
    done
  fi
else
  HELM_ARGS+=(
    --set "tls.enabled=false"
    --set "service.port=80"
  )
fi

if [[ "$CITADEL_CLUSTER" == "true" ]]; then
  HELM_ARGS+=(
    --set "postgresql.instances=3"
    --set "valkey.replica.enabled=true"
    --set "valkey.replica.replicas=2"
  )
fi

if [[ -n "$CITADEL_BACKUP_DESTINATION" ]]; then
  HELM_ARGS+=(
    --set "postgresql.backup.enabled=true"
    --set-string "postgresql.backup.destinationPath=${CITADEL_BACKUP_DESTINATION}"
    --set-string "postgresql.backup.retentionPolicy=${CITADEL_BACKUP_RETENTION}"
    --set-string "postgresql.backup.schedule=${CITADEL_BACKUP_SCHEDULE}"
  )
  if [[ -n "$CITADEL_BACKUP_ENDPOINT" ]]; then
    HELM_ARGS+=(--set-string "postgresql.backup.endpointURL=${CITADEL_BACKUP_ENDPOINT}")
  fi
  if [[ -n "$CITADEL_BACKUP_ACCESS_KEY" && -n "$CITADEL_BACKUP_SECRET_KEY" ]]; then
    BACKUP_SECRET_NAME="${CITADEL_RELEASE}-db-backup-s3"
    log "Configuring Barman S3 credentials in Secret '${BACKUP_SECRET_NAME}'..."
    kubectl -n "$CITADEL_NAMESPACE" create secret generic "$BACKUP_SECRET_NAME" \
      --from-literal=ACCESS_KEY_ID="$CITADEL_BACKUP_ACCESS_KEY" \
      --from-literal=SECRET_ACCESS_KEY="$CITADEL_BACKUP_SECRET_KEY" \
      --dry-run=client -o yaml | kubectl apply -f -
    HELM_ARGS+=(--set "postgresql.backup.s3Credentials.existingSecret=${BACKUP_SECRET_NAME}")
  fi
fi

if [[ -n "$CITADEL_VALUES_FILE" ]]; then
  HELM_ARGS+=(-f "$CITADEL_VALUES_FILE")
fi

log "Deploying Citadel ${CITADEL_VERSION} into namespace '${CITADEL_NAMESPACE}'..."
helm "${HELM_ARGS[@]}"

# 5. Print access instructions
SERVICE_NAME=$(kubectl -n "$CITADEL_NAMESPACE" get svc -l "app.kubernetes.io/instance=${CITADEL_RELEASE},app.kubernetes.io/name=citadel,app.kubernetes.io/component=api" -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || echo "${CITADEL_RELEASE}")
NODE_PORT=$(kubectl -n "$CITADEL_NAMESPACE" get svc "$SERVICE_NAME" -o jsonpath='{.spec.ports[0].nodePort}' 2>/dev/null || true)
NODE_IP="${NODE_IP:-<node-ip>}"
SCHEME="https"
LOCAL_PORT="8443"
SVC_PORT="443"
if [[ "$CITADEL_TLS_ENABLED" != "true" ]]; then
  SCHEME="http"
  LOCAL_PORT="8080"
  SVC_PORT="80"
fi

echo ""
echo "============================================================"
echo "  Citadel ${CITADEL_VERSION} deployed successfully!"
echo "============================================================"
echo "Namespace : ${CITADEL_NAMESPACE}"
echo "Release   : ${CITADEL_RELEASE}"
if [[ -n "$NODE_PORT" ]]; then
  echo "Access    : ${SCHEME}://${NODE_IP}:${NODE_PORT}"
fi
echo "Port-Fwd  : kubectl -n ${CITADEL_NAMESPACE} port-forward svc/${SERVICE_NAME} ${LOCAL_PORT}:${SVC_PORT}"
if [[ "$CITADEL_TLS_ENABLED" == "true" ]]; then
  echo "TLS CA    : kubectl -n ${CITADEL_NAMESPACE} get secret ${SERVICE_NAME}-tls -o jsonpath='{.data.ca\.crt}' | base64 -d > citadel-ca.crt"
fi
if [[ -n "$GENERATED_PASSWORD" ]]; then
  echo "Admin User: ${CITADEL_ADMIN_USER}"
  echo "Admin Pass: ${GENERATED_PASSWORD}"
  echo "            (Change this password after first login)"
fi
echo ""
echo "Docs      : https://github.com/dataxera/citadel/blob/v${CITADEL_VERSION}/docs/installation/citadel-production-deployment.md"
echo "============================================================"
