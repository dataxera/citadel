#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+
#
# Citadel Kubernetes Quick Installer
# Supports both existing Kubernetes clusters and fresh Linux VMs (auto-bootstraps K3s + Cilium CNI + Helm).
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/dataxera/citadel/main/scripts/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/dataxera/citadel/main/scripts/install.sh | bash -s -- --bootstrap-k3s

set -euo pipefail

export PATH="/usr/local/bin:${PATH}"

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
CITADEL_K3S_VERSION="${CITADEL_K3S_VERSION:-${INSTALL_K3S_VERSION:-v1.31.2+k3s1}}"
CITADEL_K3S_NODE_IP="${CITADEL_K3S_NODE_IP:-}"
CITADEL_LB_IP_RANGE="${CITADEL_LB_IP_RANGE:-}"
CITADEL_LB_INTERFACE="${CITADEL_LB_INTERFACE:-}"
CITADEL_OPENEBS_LVM_VG="${CITADEL_OPENEBS_LVM_VG:-}"
CITADEL_VALUES_FILE="${CITADEL_VALUES_FILE:-}"
CITADEL_CLUSTER="${CITADEL_CLUSTER:-false}"
CITADEL_ASSUME_YES="${CITADEL_ASSUME_YES:-false}"
CITADEL_DRY_RUN="${CITADEL_DRY_RUN:-false}"
CITADEL_VERIFY="${CITADEL_VERIFY:-false}"
CITADEL_BACKUP_DESTINATION="${CITADEL_BACKUP_DESTINATION:-}"
CITADEL_BACKUP_ENDPOINT="${CITADEL_BACKUP_ENDPOINT:-}"
CITADEL_BACKUP_ACCESS_KEY="${CITADEL_BACKUP_ACCESS_KEY:-}"
CITADEL_BACKUP_SECRET_KEY="${CITADEL_BACKUP_SECRET_KEY:-}"
CITADEL_BACKUP_SCHEDULE="${CITADEL_BACKUP_SCHEDULE:-0 0 0 * * *}"
CITADEL_BACKUP_RETENTION="${CITADEL_BACKUP_RETENTION:-30d}"

GENERATED_VALUES_FILE=""
PORT_FORWARD_PID=""
LB_POOL_CHECKED="false"
FIREWALL_CONFIGURED="false"

cleanup() {
  if [[ -n "${PORT_FORWARD_PID:-}" ]]; then
    kill "$PORT_FORWARD_PID" >/dev/null 2>&1 || true
  fi
  if [[ -n "${GENERATED_VALUES_FILE:-}" && -f "$GENERATED_VALUES_FILE" ]]; then
    rm -f "$GENERATED_VALUES_FILE"
  fi
}
trap cleanup EXIT

log()  { echo "[citadel-install] $*"; }
warn() { echo "[citadel-install] WARNING: $*" >&2; }
err()  { echo "[citadel-install] ERROR: $*" >&2; exit 1; }

require_arg() {
  [[ $# -ge 2 && -n "${2:-}" ]] || err "Option '$1' requires a value."
}

yaml_quote() {
  local val="$1"
  val="${val//\'/\'\'}"
  printf "'%s'" "$val"
}

usage() {
  cat <<EOF
Citadel Kubernetes Installer

Options:
  -n, --namespace <ns>             Kubernetes namespace (default: citadel)
  -r, --release <name>             Helm release name (default: citadel)
  -v, --version <ver>              Citadel Helm chart version (default: latest release)
      --admin-user <user>          Initial superadmin username (default: admin)
      --admin-password <pass>      Initial superadmin password (auto-generated if omitted)
      --bootstrap-k3s              Install single-node K3s (with Cilium CNI & OS tuning) + Helm
      --no-bootstrap-k3s           Never install K3s; require an existing Kubernetes cluster
      --k3s-node-ip <ip>           Primary node IPv4 for K3s + Cilium API endpoint (auto-detected if omitted)
      --lb-ip-range <range>        LoadBalancer IP range for Cilium L2 (e.g. 10.0.0.230-10.0.0.240 or 10.0.0.224/28)
      --lb-interface <iface>       Network interface for Cilium L2 announcements (auto-detected if omitted)
      --openebs-lvm-vg <vg>        Install OpenEBS lvm-localpv during K3s bootstrap using existing LVM VG <vg>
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
  -f, --values <file>              Additional Helm values YAML file (overrides installer defaults)
      --dry-run                    Print generated Helm values and commands without modifying the cluster
      --verify                     Run 'helm test' and '/health' check after deployment
  -y, --yes                        Skip confirmation prompt when using latest detected version
  -h, --help                       Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -n|--namespace)
      require_arg "$1" "${2:-}"
      CITADEL_NAMESPACE="$2"; shift 2 ;;
    -r|--release)
      require_arg "$1" "${2:-}"
      CITADEL_RELEASE="$2"; shift 2 ;;
    -v|--version)
      require_arg "$1" "${2:-}"
      CITADEL_VERSION="$2"; shift 2 ;;
    --admin-user)
      require_arg "$1" "${2:-}"
      CITADEL_ADMIN_USER="$2"; shift 2 ;;
    --admin-password)
      require_arg "$1" "${2:-}"
      CITADEL_ADMIN_PASSWORD="$2"; shift 2 ;;
    --bootstrap-k3s)
      CITADEL_BOOTSTRAP_K3S="true"; shift ;;
    --no-bootstrap-k3s)
      CITADEL_BOOTSTRAP_K3S="false"; shift ;;
    --k3s-node-ip)
      require_arg "$1" "${2:-}"
      CITADEL_K3S_NODE_IP="$2"; shift 2 ;;
    --lb-ip-range)
      require_arg "$1" "${2:-}"
      CITADEL_LB_IP_RANGE="$2"; shift 2 ;;
    --lb-interface)
      require_arg "$1" "${2:-}"
      CITADEL_LB_INTERFACE="$2"; shift 2 ;;
    --openebs-lvm-vg)
      require_arg "$1" "${2:-}"
      CITADEL_OPENEBS_LVM_VG="$2"; shift 2 ;;
    --skip-cnpg)
      CITADEL_SKIP_CNPG="true"; shift ;;
    --skip-cert-manager)
      CITADEL_SKIP_CERT_MANAGER="true"; shift ;;
    --no-tls)
      CITADEL_TLS_ENABLED="false"; shift ;;
    --tls-san)
      require_arg "$1" "${2:-}"
      if [[ -n "$CITADEL_TLS_SANS" ]]; then
        CITADEL_TLS_SANS="${CITADEL_TLS_SANS},$2"
      else
        CITADEL_TLS_SANS="$2"
      fi
      shift 2 ;;
    --cluster)
      CITADEL_CLUSTER="true"; shift ;;
    --backup-destination)
      require_arg "$1" "${2:-}"
      CITADEL_BACKUP_DESTINATION="$2"; shift 2 ;;
    --backup-endpoint)
      require_arg "$1" "${2:-}"
      CITADEL_BACKUP_ENDPOINT="$2"; shift 2 ;;
    --backup-access-key)
      require_arg "$1" "${2:-}"
      CITADEL_BACKUP_ACCESS_KEY="$2"; shift 2 ;;
    --backup-secret-key)
      require_arg "$1" "${2:-}"
      CITADEL_BACKUP_SECRET_KEY="$2"; shift 2 ;;
    --backup-schedule)
      require_arg "$1" "${2:-}"
      CITADEL_BACKUP_SCHEDULE="$2"; shift 2 ;;
    --backup-retention)
      require_arg "$1" "${2:-}"
      CITADEL_BACKUP_RETENTION="$2"; shift 2 ;;
    -f|--values)
      require_arg "$1" "${2:-}"
      CITADEL_VALUES_FILE="$2"; shift 2 ;;
    --dry-run)
      CITADEL_DRY_RUN="true"; shift ;;
    --verify)
      CITADEL_VERIFY="true"; shift ;;
    -y|--yes)
      CITADEL_ASSUME_YES="true"; shift ;;
    -h|--help)
      usage; exit 0 ;;
    --)
      shift; break ;;
    *)
      echo "Unknown option: $1" >&2
      usage
      exit 1 ;;
  esac
done

# Fail-fast input validations
CITADEL_VERSION="${CITADEL_VERSION#v}"

if [[ -n "$CITADEL_VALUES_FILE" ]]; then
  [[ -f "$CITADEL_VALUES_FILE" && -r "$CITADEL_VALUES_FILE" ]] || err "Values file not found or not readable: ${CITADEL_VALUES_FILE}"
fi

if [[ -n "$CITADEL_BACKUP_ENDPOINT" || -n "$CITADEL_BACKUP_ACCESS_KEY" || -n "$CITADEL_BACKUP_SECRET_KEY" ]]; then
  [[ -n "$CITADEL_BACKUP_DESTINATION" ]] || err "--backup-destination is required when configuring Barman S3 backups."
fi

if [[ -n "$CITADEL_BACKUP_ACCESS_KEY" && -z "$CITADEL_BACKUP_SECRET_KEY" ]] || [[ -z "$CITADEL_BACKUP_ACCESS_KEY" && -n "$CITADEL_BACKUP_SECRET_KEY" ]]; then
  err "Both --backup-access-key and --backup-secret-key must be provided together."
fi

SUDO=""
if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  if command -v sudo >/dev/null 2>&1; then
    SUDO="sudo"
  fi
fi

detect_primary_ipv4() {
  if [[ -n "$CITADEL_K3S_NODE_IP" ]]; then
    echo "$CITADEL_K3S_NODE_IP"
    return 0
  fi
  local ip=""
  if command -v ip >/dev/null 2>&1; then
    ip=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") {print $(i+1); exit}}' || true)
  fi
  if [[ -z "$ip" ]] && command -v hostname >/dev/null 2>&1; then
    ip=$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$' | head -n1 || true)
  fi
  echo "$ip"
}

# Detect the primary network interface used for the default IPv4 route.
detect_primary_iface() {
  if [[ -n "$CITADEL_LB_INTERFACE" ]]; then
    echo "$CITADEL_LB_INTERFACE"
    return 0
  fi
  local iface=""
  if command -v ip >/dev/null 2>&1; then
    iface=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="dev") {print $(i+1); exit}}' || true)
  fi
  echo "$iface"
}

# Validate an IPv4 address (4 octets 0..255).
is_valid_ipv4() {
  local ip="$1"
  [[ "$ip" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
  local o1="${BASH_REMATCH[1]}" o2="${BASH_REMATCH[2]}" o3="${BASH_REMATCH[3]}" o4="${BASH_REMATCH[4]}"
  (( 10#$o1 <= 255 && 10#$o2 <= 255 && 10#$o3 <= 255 && 10#$o4 <= 255 ))
}

# Validate a Cilium LoadBalancer IP range (start-stop, CIDR, or single IP).
validate_lb_ip_range() {
  local range="$1"
  if [[ "$range" == *:* ]]; then
    return 0
  elif [[ "$range" == */* ]]; then
    local ip="${range%%/*}"
    local prefix="${range#*/}"
    is_valid_ipv4 "$ip" || return 1
    [[ "$prefix" =~ ^[0-9]+$ ]] && (( 10#$prefix >= 0 && 10#$prefix <= 32 ))
  elif [[ "$range" == *-* ]]; then
    local start="${range%%-*}"
    local stop="${range#*-}"
    is_valid_ipv4 "$start" && is_valid_ipv4 "$stop"
  else
    is_valid_ipv4 "$range"
  fi
}

# Return the preferred (storage) version for a Kubernetes CRD, or a fallback version.
get_crd_api_version() {
  local crd="$1"
  local fallback="$2"
  local ver=""
  ver=$(kubectl get crd "$crd" -o jsonpath='{range .spec.versions[?(@.storage==true)]}{.name}{end}' 2>/dev/null || true)
  if [[ -z "$ver" ]]; then
    ver=$(kubectl get crd "$crd" -o jsonpath='{.spec.versions[0].name}' 2>/dev/null || true)
  fi
  echo "${ver:-$fallback}"
}

# Apply CiliumL2AnnouncementPolicy if the CRD is present and no policy exists (or when creating pool).
apply_cilium_l2_policy() {
  if ! kubectl get crd ciliuml2announcementpolicies.cilium.io >/dev/null 2>&1; then
    warn "CRD 'ciliuml2announcementpolicies.cilium.io' not found; skipping CiliumL2AnnouncementPolicy. Ensure Cilium is installed with l2announcements.enabled=true."
    return 0
  fi

  local l2_ver=""
  l2_ver="$(get_crd_api_version ciliuml2announcementpolicies.cilium.io v2alpha1)"
  local lb_iface=""
  lb_iface="$(detect_primary_iface)"

  {
    cat <<EOF
apiVersion: cilium.io/${l2_ver}
kind: CiliumL2AnnouncementPolicy
metadata:
  name: citadel-l2-policy
spec:
  externalIPs: true
  loadBalancerIPs: true
EOF
    if [[ -n "$lb_iface" ]]; then
      echo "  interfaces:"
      echo "    - $(yaml_quote "^${lb_iface}\$")"
    fi
  } | kubectl apply -f -
}

# Prompt for (if needed) and configure CiliumLoadBalancerIPPool and CiliumL2AnnouncementPolicy.
configure_cilium_lb_pool() {
  local k3s_node_ip="${1:-}"
  LB_POOL_CHECKED="true"

  if [[ -z "$CITADEL_LB_IP_RANGE" ]] && kubectl get ciliumloadbalancerippool -o name 2>/dev/null | grep -q .; then
    log "Cilium LoadBalancer IP pool already configured."
    if kubectl get crd ciliuml2announcementpolicies.cilium.io >/dev/null 2>&1 && ! kubectl get ciliuml2announcementpolicy -o name 2>/dev/null | grep -q .; then
      log "Configuring missing CiliumL2AnnouncementPolicy 'citadel-l2-policy'..."
      apply_cilium_l2_policy
    fi
    return 0
  fi

  if [[ -z "$CITADEL_LB_IP_RANGE" ]]; then
    if [[ "$CITADEL_ASSUME_YES" != "true" ]] && [[ -r /dev/tty || -t 0 ]]; then
      if [[ -n "$k3s_node_ip" ]]; then
        log "Node primary IPv4 is ${k3s_node_ip}. Choose an unused IP range on the same L2 subnet for LoadBalancer services."
      else
        log "No Cilium LoadBalancer IP pool found. Choose an unused IP range on your cluster's L2 subnet for LoadBalancer services."
      fi
      while true; do
        local input_range=""
        if [[ -r /dev/tty ]]; then
          read -r -p "[citadel-install] Enter LoadBalancer IP range (e.g. 10.210.14.230-10.210.14.240 or 10.210.14.224/28, leave blank to skip): " input_range </dev/tty
        else
          read -r -p "[citadel-install] Enter LoadBalancer IP range (e.g. 10.210.14.230-10.210.14.240 or 10.210.14.224/28, leave blank to skip): " input_range
        fi
        input_range="${input_range//[[:space:]]/}"
        if [[ -z "$input_range" ]]; then
          break
        fi
        if validate_lb_ip_range "$input_range"; then
          CITADEL_LB_IP_RANGE="$input_range"
          break
        fi
        warn "Invalid IP range '${input_range}'. Expected 'start-stop' (e.g. 10.0.0.230-10.0.0.240) or CIDR (e.g. 10.0.0.224/28)."
      done
    fi
  else
    CITADEL_LB_IP_RANGE="${CITADEL_LB_IP_RANGE//[[:space:]]/}"
    validate_lb_ip_range "$CITADEL_LB_IP_RANGE" || err "Invalid --lb-ip-range '${CITADEL_LB_IP_RANGE}'. Expected 'start-stop' (e.g. 10.0.0.230-10.0.0.240) or CIDR (e.g. 10.0.0.224/28)."
  fi

  if [[ -z "$CITADEL_LB_IP_RANGE" ]]; then
    log "Skipping Cilium LoadBalancer IP pool configuration (no IP range provided)."
    return 0
  fi

  local block_yaml=""
  if [[ "$CITADEL_LB_IP_RANGE" == */* ]]; then
    block_yaml="    - cidr: $(yaml_quote "$CITADEL_LB_IP_RANGE")"
  elif [[ "$CITADEL_LB_IP_RANGE" == *-* ]]; then
    local lb_start="${CITADEL_LB_IP_RANGE%%-*}"
    local lb_stop="${CITADEL_LB_IP_RANGE#*-}"
    block_yaml=$(printf '    - start: %s\n      stop: %s' "$(yaml_quote "$lb_start")" "$(yaml_quote "$lb_stop")")
  else
    block_yaml=$(printf '    - start: %s\n      stop: %s' "$(yaml_quote "$CITADEL_LB_IP_RANGE")" "$(yaml_quote "$CITADEL_LB_IP_RANGE")")
  fi

  # Wait briefly for Cilium LB CRDs to register after Cilium Helm install
  local attempt=0
  while (( attempt < 15 )); do
    if kubectl get crd ciliumloadbalancerippools.cilium.io >/dev/null 2>&1 && kubectl get crd ciliuml2announcementpolicies.cilium.io >/dev/null 2>&1; then
      break
    fi
    sleep 2
    attempt=$((attempt + 1))
  done

  local pool_ver=""
  pool_ver="$(get_crd_api_version ciliumloadbalancerippools.cilium.io v2)"

  log "Configuring Cilium L2 LoadBalancer IP pool 'citadel-pool' (${CITADEL_LB_IP_RANGE})..."
  cat <<EOF | kubectl apply -f -
apiVersion: cilium.io/${pool_ver}
kind: CiliumLoadBalancerIPPool
metadata:
  name: citadel-pool
spec:
  blocks:
${block_yaml}
EOF

  apply_cilium_l2_policy
}

apply_k3s_os_tuning() {
  log "Applying OS sysctl tuning (/etc/sysctl.d/99-citadel-k8s.conf)..."
  $SUDO tee /etc/sysctl.d/99-citadel-k8s.conf >/dev/null <<'EOF'
# Required for Elasticsearch / OpenSearch / Doris BE mmap allocations
vm.max_map_count = 2621440

# Keep swap enabled for stability while minimizing unnecessary swapping
vm.swappiness = 1

# File descriptors & inotify watches for many containers/pods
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
  $SUDO sysctl --system >/dev/null

  log "Applying systemd limits for K3s (/etc/systemd/system/k3s.service.d/limits.conf)..."
  $SUDO mkdir -p /etc/systemd/system/k3s.service.d
  $SUDO tee /etc/systemd/system/k3s.service.d/limits.conf >/dev/null <<'EOF'
[Service]
LimitNOFILE=1048576
LimitNPROC=65536
LimitMEMLOCK=infinity
TasksMax=infinity
EOF
  if command -v systemctl >/dev/null 2>&1; then
    $SUDO systemctl daemon-reload
  fi
}

# Configure host firewall (firewalld / ufw) for K3s and Cilium pod/service CIDRs and ports.
configure_k3s_firewall() {
  FIREWALL_CONFIGURED="true"

  if command -v firewall-cmd >/dev/null 2>&1 && command -v systemctl >/dev/null 2>&1 && $SUDO systemctl is-active --quiet firewalld 2>/dev/null; then
    local changed=0
    local src=""
    for src in 10.42.0.0/16 10.43.0.0/16; do
      if ! $SUDO firewall-cmd --permanent --zone=trusted --query-source="$src" >/dev/null 2>&1; then
        $SUDO firewall-cmd --permanent --zone=trusted --add-source="$src" >/dev/null
        changed=1
      fi
    done
    local iface=""
    for iface in cilium_host cilium_net cilium_vxlan lxc+; do
      if ! $SUDO firewall-cmd --permanent --zone=trusted --query-interface="$iface" >/dev/null 2>&1; then
        $SUDO firewall-cmd --permanent --zone=trusted --add-interface="$iface" >/dev/null
        changed=1
      fi
    done
    local port=""
    for port in 6443/tcp 10250/tcp 8472/udp 4240/tcp 30000-32767/tcp; do
      if ! $SUDO firewall-cmd --permanent --query-port="$port" >/dev/null 2>&1; then
        $SUDO firewall-cmd --permanent --add-port="$port" >/dev/null
        changed=1
      fi
    done
    if $SUDO firewall-cmd --get-policies >/dev/null 2>&1; then
      if ! $SUDO firewall-cmd --permanent --get-policies 2>/dev/null | tr ' ' '\n' | grep -qx "citadel-cilium-in"; then
        $SUDO firewall-cmd --permanent --new-policy=citadel-cilium-in >/dev/null
        $SUDO firewall-cmd --permanent --policy=citadel-cilium-in --add-ingress-zone=ANY >/dev/null
        $SUDO firewall-cmd --permanent --policy=citadel-cilium-in --add-egress-zone=trusted >/dev/null
        $SUDO firewall-cmd --permanent --policy=citadel-cilium-in --set-target=ACCEPT >/dev/null
        changed=1
      fi
      if ! $SUDO firewall-cmd --permanent --get-policies 2>/dev/null | tr ' ' '\n' | grep -qx "citadel-cilium-out"; then
        $SUDO firewall-cmd --permanent --new-policy=citadel-cilium-out >/dev/null
        $SUDO firewall-cmd --permanent --policy=citadel-cilium-out --add-ingress-zone=trusted >/dev/null
        $SUDO firewall-cmd --permanent --policy=citadel-cilium-out --add-egress-zone=ANY >/dev/null
        $SUDO firewall-cmd --permanent --policy=citadel-cilium-out --set-target=ACCEPT >/dev/null
        changed=1
      fi
    fi
    if [[ "$changed" -eq 1 ]]; then
      log "Updating firewalld rules for K3s + Cilium..."
      $SUDO firewall-cmd --reload >/dev/null
    fi
  fi

  if command -v ufw >/dev/null 2>&1 && $SUDO ufw status 2>/dev/null | grep -q "Status: active"; then
    log "Ensuring ufw rules for K3s + Cilium..."
    $SUDO ufw allow from 10.42.0.0/16 >/dev/null 2>&1 || true
    $SUDO ufw allow from 10.43.0.0/16 >/dev/null 2>&1 || true
    $SUDO ufw allow 6443/tcp >/dev/null 2>&1 || true
    $SUDO ufw allow 10250/tcp >/dev/null 2>&1 || true
    $SUDO ufw allow 8472/udp >/dev/null 2>&1 || true
    $SUDO ufw allow 4240/tcp >/dev/null 2>&1 || true
    $SUDO ufw allow 30000:32767/tcp >/dev/null 2>&1 || true
  fi
}

# Recover a Helm release stuck in a pending-* state from an interrupted previous run.
cleanup_pending_helm_release() {
  local ns="$1"
  local release="$2"
  if ! helm -n "$ns" list --pending -q 2>/dev/null | grep -qx "$release"; then
    return 0
  fi
  local status=""
  status=$(helm -n "$ns" status "$release" 2>/dev/null | awk -F': ' '/^STATUS:/{print $2; exit}' || true)
  if [[ "$status" == "pending-install" ]]; then
    warn "Found interrupted Helm release '${release}' (${status}) in '${ns}'. Cleaning up before retrying..."
    helm -n "$ns" uninstall "$release" >/dev/null 2>&1 || true
  elif [[ "$status" == "pending-upgrade" || "$status" == "pending-rollback" ]]; then
    warn "Found interrupted Helm release '${release}' (${status}) in '${ns}'. Rolling back before retrying..."
    helm -n "$ns" rollback "$release" >/dev/null 2>&1 || true
  fi
}

check_helm_version() {
  local raw ver major minor
  raw=$(helm version --short 2>/dev/null || true)
  ver="${raw#v}"
  ver="${ver%%+*}"
  ver="${ver%%-*}"
  major="${ver%%.*}"
  minor="${ver#*.}"
  minor="${minor%%.*}"
  if [[ -z "$major" || -z "$minor" ]] || ! [[ "$major" =~ ^[0-9]+$ && "$minor" =~ ^[0-9]+$ ]]; then
    warn "Unable to parse Helm version '${raw}'. Helm v3.14+ is recommended."
    return 0
  fi
  if (( major < 3 || (major == 3 && minor < 14) )); then
    err "Helm v3.14+ is required (found ${raw}). Upgrade Helm from https://helm.sh/docs/intro/install/"
  fi
}

resolve_latest_version() {
  local chart_info="" latest="" err_msg=""
  if ! chart_info=$(helm show chart "$CITADEL_CHART_OCI" 2>&1); then
    err_msg="$chart_info"
    err "Unable to fetch Citadel chart metadata from ${CITADEL_CHART_OCI}: ${err_msg}. Set CITADEL_VERSION or pass --version <ver>."
  fi
  latest=$(printf '%s\n' "$chart_info" \
    | grep -m1 '^version:' \
    | sed -E "s/^version:[[:space:]]*[\"']?([^\"'[:space:]]+)[\"']?/\1/" || true)
  latest="${latest#v}"

  [[ -n "$latest" ]] || err "Unable to determine the latest Citadel chart version from ${CITADEL_CHART_OCI}. Set CITADEL_VERSION or pass --version <ver>."
  echo "$latest"
}

# Ensure openssl is installed on Linux (required by get-helm-3 checksum verification).
ensure_openssl() {
  if command -v openssl >/dev/null 2>&1; then
    return 0
  fi

  log "openssl not found; installing openssl..."
  if command -v apt-get >/dev/null 2>&1; then
    $SUDO apt-get update -qq
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssl
  elif command -v dnf >/dev/null 2>&1; then
    $SUDO dnf install -y -q openssl
  elif command -v microdnf >/dev/null 2>&1; then
    $SUDO microdnf install -y openssl
  elif command -v yum >/dev/null 2>&1; then
    $SUDO yum install -y -q openssl
  elif command -v zypper >/dev/null 2>&1; then
    $SUDO zypper --non-interactive install -y openssl
  elif command -v apk >/dev/null 2>&1; then
    $SUDO apk add --no-cache openssl
  elif command -v pacman >/dev/null 2>&1; then
    $SUDO pacman -Sy --noconfirm openssl
  else
    err "openssl is required to install Helm, and no supported package manager (apt-get, dnf, microdnf, yum, zypper, apk, pacman) was found. Please install openssl manually."
  fi

  command -v openssl >/dev/null 2>&1 || err "Failed to install openssl."
}

bootstrap_k3s_and_helm() {
  [[ "$(uname -s)" == "Linux" ]] || err "Automatic K3s bootstrap is only supported on Linux. Please install Kubernetes/Helm manually."
  if [[ "${EUID:-$(id -u)}" -ne 0 && -z "$SUDO" ]]; then
    err "Root privileges or 'sudo' are required to bootstrap K3s, OS tuning, and Helm."
  fi
  command -v curl >/dev/null 2>&1 || err "curl is required to bootstrap K3s and Helm."

  local k3s_node_ip
  k3s_node_ip="$(detect_primary_ipv4)"
  [[ -n "$k3s_node_ip" ]] || err "Unable to detect primary node IPv4 address for K3s + Cilium. Pass --k3s-node-ip <ip>."

  if [[ -n "$CITADEL_OPENEBS_LVM_VG" ]]; then
    command -v vgs >/dev/null 2>&1 || err "lvm2 ('vgs') is required when --openebs-lvm-vg is specified. Install lvm2 first."
    $SUDO vgs "$CITADEL_OPENEBS_LVM_VG" >/dev/null 2>&1 || err "LVM VolumeGroup '${CITADEL_OPENEBS_LVM_VG}' not found. Create it first (e.g. 'pvcreate <disk> && vgcreate ${CITADEL_OPENEBS_LVM_VG} <disk>')."
  fi

  apply_k3s_os_tuning
  configure_k3s_firewall

  if [[ ! -f /etc/rancher/k3s/k3s.yaml ]] && ! command -v k3s >/dev/null 2>&1; then
    local k3s_exec="server --cluster-init --flannel-backend=none --disable-network-policy --disable-kube-proxy --disable=traefik --disable=servicelb --cluster-cidr=10.42.0.0/16 --service-cidr=10.43.0.0/16 --write-kubeconfig-mode=600"
    if [[ -n "$CITADEL_OPENEBS_LVM_VG" ]]; then
      k3s_exec="${k3s_exec} --disable=local-storage"
    fi
    log "Installing single-node K3s (${CITADEL_K3S_VERSION}, Flannel/Traefik/ServiceLB/kube-proxy disabled for Cilium + Citadel)..."
    curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION="$CITADEL_K3S_VERSION" INSTALL_K3S_EXEC="$k3s_exec" $SUDO sh -
  else
    log "K3s is already installed."
    if command -v systemctl >/dev/null 2>&1 && $SUDO systemctl list-unit-files k3s.service >/dev/null 2>&1; then
      if ! $SUDO systemctl is-active --quiet k3s 2>/dev/null; then
        log "Starting k3s service..."
        $SUDO systemctl start k3s
      fi
    fi
  fi

  if [[ -f /etc/rancher/k3s/k3s.yaml ]]; then
    mkdir -p "${HOME}/.kube"
    if [[ -f "${HOME}/.kube/config" ]] && ! $SUDO cmp -s /etc/rancher/k3s/k3s.yaml "${HOME}/.kube/config" 2>/dev/null; then
      local backup_path="${HOME}/.kube/config.bak.$(date +%Y%m%d%H%M%S)"
      warn "Backing up existing ${HOME}/.kube/config to ${backup_path}"
      cp "${HOME}/.kube/config" "$backup_path"
    fi
    $SUDO cp /etc/rancher/k3s/k3s.yaml "${HOME}/.kube/config"
    $SUDO chown "$(id -u):$(id -g)" "${HOME}/.kube/config"
    chmod 600 "${HOME}/.kube/config"
    export KUBECONFIG="${HOME}/.kube/config"
  fi

  if ! command -v helm >/dev/null 2>&1; then
    ensure_openssl
    log "Installing Helm..."
    curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | $SUDO bash
  fi
  check_helm_version

  if ! kubectl -n kube-system get daemonset cilium >/dev/null 2>&1; then
    log "Installing Cilium CNI (kube-proxy replacement + L2 LoadBalancer) with API host ${k3s_node_ip}:6443..."
    helm repo add cilium https://helm.cilium.io/ --force-update >/dev/null
    helm repo update cilium >/dev/null
    cleanup_pending_helm_release kube-system cilium
    helm upgrade --install cilium cilium/cilium \
      --namespace kube-system \
      --set kubeProxyReplacement=true \
      --set "k8sServiceHost=${k3s_node_ip}" \
      --set k8sServicePort=6443 \
      --set l2announcements.enabled=true \
      --set externalIPs.enabled=true \
      --set operator.replicas=1 \
      --set "ipam.operator.clusterPoolIPv4PodCIDRList=10.42.0.0/16" \
      --wait --timeout 5m
    log "Cilium CNI installed."
  else
    log "Cilium CNI already present."
  fi

  log "Waiting for K3s node to become Ready..."
  kubectl wait --for=condition=Ready node --all --timeout=120s

  configure_cilium_lb_pool "$k3s_node_ip"

  if [[ -n "$CITADEL_OPENEBS_LVM_VG" ]]; then
    if ! kubectl -n openebs get daemonset openebs-lvm-node >/dev/null 2>&1; then
      log "Installing OpenEBS lvm-localpv (VolumeGroup: ${CITADEL_OPENEBS_LVM_VG})..."
      helm repo add openebs-lvm https://openebs.github.io/lvm-localpv --force-update >/dev/null
      helm repo update openebs-lvm >/dev/null
      cleanup_pending_helm_release openebs openebs-lvm
      helm upgrade --install openebs-lvm openebs-lvm/lvm-localpv \
        --namespace openebs \
        --create-namespace \
        --set lvmNode.kubeletDir="/var/lib/kubelet" \
        --wait --timeout 5m
      log "OpenEBS lvm-localpv installed."
    else
      log "OpenEBS lvm-localpv already present."
    fi

    if kubectl get storageclass local-path >/dev/null 2>&1; then
      kubectl annotate storageclass local-path storageclass.kubernetes.io/is-default-class- >/dev/null 2>&1 || true
    fi

    log "Configuring default StorageClass 'openebs-lvm' (volgroup: ${CITADEL_OPENEBS_LVM_VG})..."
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
  volgroup: "${CITADEL_OPENEBS_LVM_VG}"
  fsType: "ext4"
EOF
  fi
}

has_kubeconfig_or_cluster() {
  if [[ -n "${KUBECONFIG:-}" && -f "${KUBECONFIG}" ]]; then
    return 0
  fi
  if [[ -f "${HOME}/.kube/config" || -f /etc/rancher/k3s/k3s.yaml ]]; then
    return 0
  fi
  if command -v kubectl >/dev/null 2>&1 && kubectl cluster-info >/dev/null 2>&1; then
    return 0
  fi
  return 1
}

# Return 0 if a previous Citadel K3s bootstrap on this host was interrupted and needs resuming.
needs_k3s_bootstrap_resume() {
  [[ -f /etc/sysctl.d/99-citadel-k8s.conf ]] || return 1
  if ! command -v k3s >/dev/null 2>&1 || [[ ! -f /etc/rancher/k3s/k3s.yaml ]]; then
    return 0
  fi
  if ! command -v helm >/dev/null 2>&1; then
    return 0
  fi
  if [[ -z "${KUBECONFIG:-}" && ! -f "${HOME}/.kube/config" ]]; then
    return 0
  fi
  local kubeconfig_arg=""
  if [[ -n "${KUBECONFIG:-}" && -r "${KUBECONFIG}" ]]; then
    kubeconfig_arg="$KUBECONFIG"
  elif [[ -r "${HOME}/.kube/config" ]]; then
    kubeconfig_arg="${HOME}/.kube/config"
  fi
  if [[ -z "$kubeconfig_arg" ]] || ! KUBECONFIG="$kubeconfig_arg" kubectl -n kube-system get daemonset cilium >/dev/null 2>&1; then
    return 0
  fi
  if [[ -n "$CITADEL_OPENEBS_LVM_VG" ]] && ! KUBECONFIG="$kubeconfig_arg" kubectl -n openebs get daemonset openebs-lvm-node >/dev/null 2>&1; then
    return 0
  fi
  if [[ -n "$CITADEL_LB_IP_RANGE" ]] && ! KUBECONFIG="$kubeconfig_arg" kubectl get ciliumloadbalancerippool citadel-pool >/dev/null 2>&1; then
    return 0
  fi
  return 1
}

# 0. Bootstrap K3s + Cilium + Helm on fresh Linux VMs if requested or if no cluster/kubeconfig exists
if [[ "$CITADEL_BOOTSTRAP_K3S" == "true" ]]; then
  if [[ "$CITADEL_DRY_RUN" == "true" ]]; then
    log "[dry-run] Would apply OS sysctl & systemd limits, install K3s (without Flannel/kube-proxy/Traefik/ServiceLB), install Helm, and deploy Cilium CNI."
    if ! has_kubeconfig_or_cluster; then
      log "[dry-run] No existing cluster detected; stopping dry-run before cluster queries."
      exit 0
    fi
  else
    bootstrap_k3s_and_helm
  fi
elif [[ "$CITADEL_BOOTSTRAP_K3S" == "auto" ]]; then
  if [[ "$(uname -s)" == "Linux" ]]; then
    if ! has_kubeconfig_or_cluster; then
      if [[ "$CITADEL_DRY_RUN" == "true" ]]; then
        log "[dry-run] No Kubernetes cluster detected on this Linux host. Would bootstrap K3s + Cilium CNI + Helm."
        exit 0
      fi
      log "No Kubernetes cluster detected on this Linux host. Bootstrapping single-node K3s + Cilium CNI + Helm..."
      bootstrap_k3s_and_helm
    elif needs_k3s_bootstrap_resume; then
      if [[ "$CITADEL_DRY_RUN" == "true" ]]; then
        log "[dry-run] Incomplete K3s bootstrap detected on this Linux host. Would resume K3s + Cilium CNI + Helm setup."
        exit 0
      fi
      log "Incomplete K3s bootstrap detected on this Linux host. Resuming K3s + Cilium CNI + Helm setup..."
      bootstrap_k3s_and_helm
    fi
  fi
fi

command -v kubectl >/dev/null 2>&1 || err "kubectl is required. Pass --bootstrap-k3s on Linux or install kubectl from https://kubernetes.io/docs/tasks/tools/"
command -v helm >/dev/null 2>&1 || err "helm (v3.14+) is required. Install it from https://helm.sh/docs/intro/install/"
check_helm_version

if [[ "$(uname -s)" == "Linux" && "$CITADEL_DRY_RUN" != "true" && "$FIREWALL_CONFIGURED" != "true" && -f /etc/sysctl.d/99-citadel-k8s.conf ]]; then
  configure_k3s_firewall
fi

if ! kubectl cluster-info >/dev/null 2>&1; then
  err "Cannot connect to a Kubernetes cluster. Configure KUBECONFIG or re-run with --bootstrap-k3s on a Linux VM."
fi

# Ensure Cilium LoadBalancer IP pool is configured if Cilium LB CRDs are present
if [[ "$LB_POOL_CHECKED" != "true" ]] && kubectl get crd ciliumloadbalancerippools.cilium.io >/dev/null 2>&1; then
  if [[ "$CITADEL_DRY_RUN" == "true" ]]; then
    if [[ -n "$CITADEL_LB_IP_RANGE" ]] || ! kubectl get ciliumloadbalancerippool -o name 2>/dev/null | grep -q .; then
      log "[dry-run] Would configure Cilium LoadBalancer IP pool."
    fi
  else
    configure_cilium_lb_pool "$(detect_primary_ipv4)"
  fi
fi

if [[ -z "$CITADEL_VERSION" ]]; then
  log "CITADEL_VERSION is not set. Checking latest chart version from ${CITADEL_CHART_OCI}..."
  CITADEL_VERSION="$(resolve_latest_version)"
  log "Latest Citadel chart version: ${CITADEL_VERSION}"
  if [[ "$CITADEL_ASSUME_YES" != "true" && "$CITADEL_DRY_RUN" != "true" ]]; then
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

# Preflight checks
DEFAULT_SC=$(kubectl get storageclass -o jsonpath='{.items[?(@.metadata.annotations.storageclass\.kubernetes\.io/is-default-class=="true")].metadata.name}' 2>/dev/null || true)
if [[ -z "$DEFAULT_SC" ]]; then
  if [[ -n "$CITADEL_VALUES_FILE" ]]; then
    warn "No default StorageClass detected. Ensure '${CITADEL_VALUES_FILE}' specifies a storageClass or disables PostgreSQL/Valkey persistence."
  else
    warn "No default StorageClass detected. PostgreSQL/Valkey PVCs may stay Pending unless a default StorageClass is configured."
  fi
fi

if [[ "$CITADEL_CLUSTER" == "true" ]]; then
  NODE_COUNT=$(kubectl get nodes --no-headers 2>/dev/null | wc -l | tr -d '[:space:]' || echo "0")
  if [[ "$NODE_COUNT" =~ ^[0-9]+$ ]] && (( NODE_COUNT < 3 )); then
    warn "--cluster deploys 3 PostgreSQL instances and 3 Valkey pods, but only ${NODE_COUNT} node(s) were detected. Ensure your cluster has sufficient resources and scheduling rules."
  fi
fi

if [[ "$CITADEL_TLS_ENABLED" == "true" && "$CITADEL_SKIP_CERT_MANAGER" == "true" ]]; then
  if ! kubectl get crd certificates.cert-manager.io >/dev/null 2>&1 && [[ -z "$CITADEL_VALUES_FILE" ]]; then
    warn "--skip-cert-manager was passed, TLS is enabled, and cert-manager CRDs were not found. Helm install will fail unless cert-manager is installed or tls.certManager.enabled is false."
  fi
fi

# 1. Install CloudNativePG operator if needed
if [[ "$CITADEL_SKIP_CNPG" != "true" ]]; then
  if ! kubectl get crd clusters.postgresql.cnpg.io >/dev/null 2>&1; then
    if [[ "$CITADEL_DRY_RUN" == "true" ]]; then
      log "[dry-run] Would install CloudNativePG operator into namespace 'cnpg-system'."
    else
      log "CloudNativePG CRD not found. Installing CloudNativePG operator..."
      helm repo add cnpg https://cloudnative-pg.github.io/charts --force-update >/dev/null
      helm repo update cnpg >/dev/null
      cleanup_pending_helm_release cnpg-system cnpg
      helm upgrade --install cnpg cnpg/cloudnative-pg \
        --namespace cnpg-system \
        --create-namespace \
        --wait --timeout 5m
      log "CloudNativePG operator installed."
    fi
  else
    log "CloudNativePG operator already present."
    if [[ "$CITADEL_DRY_RUN" != "true" ]] && kubectl -n cnpg-system get deployment cnpg-cloudnative-pg >/dev/null 2>&1; then
      kubectl -n cnpg-system rollout status deployment/cnpg-cloudnative-pg --timeout=120s
    fi
  fi
fi

# 1b. Install cert-manager if TLS is enabled and CRDs are not present
if [[ "$CITADEL_TLS_ENABLED" == "true" && "$CITADEL_SKIP_CERT_MANAGER" != "true" ]]; then
  if ! kubectl get crd certificates.cert-manager.io >/dev/null 2>&1; then
    if [[ "$CITADEL_DRY_RUN" == "true" ]]; then
      log "[dry-run] Would install cert-manager (with CRDs) into namespace 'cert-manager'."
    else
      log "cert-manager CRD not found. Installing cert-manager..."
      helm repo add jetstack https://charts.jetstack.io --force-update >/dev/null
      helm repo update jetstack >/dev/null
      cleanup_pending_helm_release cert-manager cert-manager
      helm upgrade --install cert-manager jetstack/cert-manager \
        --namespace cert-manager \
        --create-namespace \
        --set crds.enabled=true \
        --wait --timeout 5m
      log "cert-manager installed."
    fi
  else
    log "cert-manager already present."
    if [[ "$CITADEL_DRY_RUN" != "true" ]] && kubectl -n cert-manager get deployment cert-manager-webhook >/dev/null 2>&1; then
      kubectl -n cert-manager rollout status deployment/cert-manager-webhook --timeout=120s
    fi
  fi
fi

# 2. Ensure namespace exists
if [[ "$CITADEL_DRY_RUN" != "true" ]]; then
  kubectl get namespace "$CITADEL_NAMESPACE" >/dev/null 2>&1 || kubectl create namespace "$CITADEL_NAMESPACE"
fi

# 3. Create persistent secret if it does not already exist
SECRET_NAME="${CITADEL_RELEASE}-secrets"
GENERATED_PASSWORD=""

generate_fernet_key() {
  if command -v python3 >/dev/null 2>&1; then
    python3 -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
  elif command -v openssl >/dev/null 2>&1; then
    openssl rand -base64 32 | tr '+/' '-_' | tr -d '\n'
    echo ""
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
  if [[ "$CITADEL_DRY_RUN" == "true" ]]; then
    log "[dry-run] Would create Secret '${SECRET_NAME}' in namespace '${CITADEL_NAMESPACE}' with CITADEL_FERNET_KEY, CITADEL_JWT_SECRET, and admin credentials."
  else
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
  fi
else
  log "Using existing Secret '${SECRET_NAME}' in namespace '${CITADEL_NAMESPACE}'."
  if [[ -n "$CITADEL_ADMIN_PASSWORD" ]]; then
    warn "Secret '${SECRET_NAME}' already exists; --admin-password was ignored."
  fi
  HAS_FERNET=$(kubectl -n "$CITADEL_NAMESPACE" get secret "$SECRET_NAME" -o jsonpath='{.data.CITADEL_FERNET_KEY}' 2>/dev/null || true)
  HAS_JWT=$(kubectl -n "$CITADEL_NAMESPACE" get secret "$SECRET_NAME" -o jsonpath='{.data.CITADEL_JWT_SECRET}' 2>/dev/null || true)
  [[ -n "$HAS_FERNET" ]] || err "Existing secret '${SECRET_NAME}' is missing required key 'CITADEL_FERNET_KEY'."
  [[ -n "$HAS_JWT" ]] || err "Existing secret '${SECRET_NAME}' is missing required key 'CITADEL_JWT_SECRET'."
fi

# 4. Build generated Helm values file (layered BEFORE -f CITADEL_VALUES_FILE so user values win)
EXTERNAL_IPS=$(kubectl get nodes -o jsonpath='{.items[*].status.addresses[?(@.type=="ExternalIP")].address}' 2>/dev/null || true)
INTERNAL_IPS=$(kubectl get nodes -o jsonpath='{.items[*].status.addresses[?(@.type=="InternalIP")].address}' 2>/dev/null || true)
ALL_NODE_IPS="${EXTERNAL_IPS} ${INTERNAL_IPS}"

NODE_IP=""
for ip in $EXTERNAL_IPS $INTERNAL_IPS; do
  if [[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    NODE_IP="$ip"
    break
  fi
done
if [[ -z "$NODE_IP" ]]; then
  for ip in $EXTERNAL_IPS $INTERNAL_IPS; do
    [[ -n "$ip" ]] || continue
    NODE_IP="[$ip]"
    break
  done
fi

GENERATED_VALUES_FILE="$(mktemp /tmp/citadel-install-values.XXXXXX.yaml)"

{
  echo "service:"
  echo "  type: NodePort"
  if [[ "$CITADEL_TLS_ENABLED" != "true" ]]; then
    echo "  port: 80"
  fi
  echo "secret:"
  echo "  existingSecret: $(yaml_quote "$SECRET_NAME")"

  if [[ "$CITADEL_TLS_ENABLED" == "true" ]]; then
    TLS_IPS=()
    TLS_DNS=()
    ADDED_IPS=""

    for ip in $ALL_NODE_IPS; do
      [[ -z "$ip" ]] && continue
      case " $ADDED_IPS " in
        *" $ip "*) continue ;;
      esac
      ADDED_IPS="$ADDED_IPS $ip"
      TLS_IPS+=("$ip")
    done

    if [[ -n "$CITADEL_TLS_SANS" ]]; then
      IFS=',' read -ra SAN_LIST <<< "$CITADEL_TLS_SANS"
      for san in "${SAN_LIST[@]}"; do
        san="${san//[[:space:]]/}"
        [[ -z "$san" ]] && continue
        if [[ "$san" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ || "$san" == *:* ]]; then
          case " $ADDED_IPS " in
            *" $san "*) continue ;;
          esac
          ADDED_IPS="$ADDED_IPS $san"
          TLS_IPS+=("$san")
        else
          TLS_DNS+=("$san")
        fi
      done
    fi

    if [[ ${#TLS_IPS[@]} -gt 0 || ${#TLS_DNS[@]} -gt 0 ]]; then
      echo "tls:"
      if [[ ${#TLS_IPS[@]} -gt 0 ]]; then
        echo "  ipAddresses:"
        for ip in "${TLS_IPS[@]}"; do
          echo "    - $(yaml_quote "$ip")"
        done
      fi
      if [[ ${#TLS_DNS[@]} -gt 0 ]]; then
        echo "  dnsNames:"
        for dns in "${TLS_DNS[@]}"; do
          echo "    - $(yaml_quote "$dns")"
        done
      fi
    fi
  else
    echo "tls:"
    echo "  enabled: false"
  fi

  if [[ "$CITADEL_CLUSTER" == "true" ]]; then
    echo "postgresql:"
    echo "  instances: 3"
    if [[ -n "$CITADEL_BACKUP_DESTINATION" ]]; then
      echo "  backup:"
      echo "    enabled: true"
      echo "    destinationPath: $(yaml_quote "$CITADEL_BACKUP_DESTINATION")"
      echo "    retentionPolicy: $(yaml_quote "$CITADEL_BACKUP_RETENTION")"
      echo "    schedule: $(yaml_quote "$CITADEL_BACKUP_SCHEDULE")"
      if [[ -n "$CITADEL_BACKUP_ENDPOINT" ]]; then
        echo "    endpointURL: $(yaml_quote "$CITADEL_BACKUP_ENDPOINT")"
      fi
      if [[ -n "$CITADEL_BACKUP_ACCESS_KEY" && -n "$CITADEL_BACKUP_SECRET_KEY" ]]; then
        BACKUP_SECRET_NAME="${CITADEL_RELEASE}-db-backup-s3"
        echo "    s3Credentials:"
        echo "      existingSecret: $(yaml_quote "$BACKUP_SECRET_NAME")"
      fi
    fi
    echo "valkey:"
    echo "  replica:"
    echo "    enabled: true"
    echo "    replicas: 2"
  elif [[ -n "$CITADEL_BACKUP_DESTINATION" ]]; then
    echo "postgresql:"
    echo "  backup:"
    echo "    enabled: true"
    echo "    destinationPath: $(yaml_quote "$CITADEL_BACKUP_DESTINATION")"
    echo "    retentionPolicy: $(yaml_quote "$CITADEL_BACKUP_RETENTION")"
    echo "    schedule: $(yaml_quote "$CITADEL_BACKUP_SCHEDULE")"
    if [[ -n "$CITADEL_BACKUP_ENDPOINT" ]]; then
      echo "    endpointURL: $(yaml_quote "$CITADEL_BACKUP_ENDPOINT")"
    fi
    if [[ -n "$CITADEL_BACKUP_ACCESS_KEY" && -n "$CITADEL_BACKUP_SECRET_KEY" ]]; then
      BACKUP_SECRET_NAME="${CITADEL_RELEASE}-db-backup-s3"
      echo "    s3Credentials:"
      echo "      existingSecret: $(yaml_quote "$BACKUP_SECRET_NAME")"
    fi
  fi
} > "$GENERATED_VALUES_FILE"

if [[ -n "$CITADEL_BACKUP_DESTINATION" && -n "$CITADEL_BACKUP_ACCESS_KEY" && -n "$CITADEL_BACKUP_SECRET_KEY" ]]; then
  BACKUP_SECRET_NAME="${CITADEL_RELEASE}-db-backup-s3"
  if [[ "$CITADEL_DRY_RUN" == "true" ]]; then
    log "[dry-run] Would configure Barman S3 credentials in Secret '${BACKUP_SECRET_NAME}'."
  else
    log "Configuring Barman S3 credentials in Secret '${BACKUP_SECRET_NAME}'..."
    kubectl -n "$CITADEL_NAMESPACE" create secret generic "$BACKUP_SECRET_NAME" \
      --from-literal=ACCESS_KEY_ID="$CITADEL_BACKUP_ACCESS_KEY" \
      --from-literal=SECRET_ACCESS_KEY="$CITADEL_BACKUP_SECRET_KEY" \
      --dry-run=client -o yaml | kubectl apply -f -
  fi
fi

HELM_ARGS=(
  upgrade --install "$CITADEL_RELEASE" "$CITADEL_CHART_OCI"
  --version "$CITADEL_VERSION"
  --namespace "$CITADEL_NAMESPACE"
  --create-namespace
  -f "$GENERATED_VALUES_FILE"
)

if [[ -n "$CITADEL_VALUES_FILE" ]]; then
  HELM_ARGS+=(-f "$CITADEL_VALUES_FILE")
fi

HELM_ARGS+=(--wait --timeout 10m)

if [[ "$CITADEL_DRY_RUN" == "true" ]]; then
  log "[dry-run] Generated Helm values:"
  cat "$GENERATED_VALUES_FILE"
  log "[dry-run] Helm command:"
  echo "helm ${HELM_ARGS[*]}"
  exit 0
fi

log "Deploying Citadel ${CITADEL_VERSION} into namespace '${CITADEL_NAMESPACE}'..."
cleanup_pending_helm_release "$CITADEL_NAMESPACE" "$CITADEL_RELEASE"
helm "${HELM_ARGS[@]}"

# 5. Optional post-install verification
SERVICE_NAME=$(kubectl -n "$CITADEL_NAMESPACE" get svc -l "app.kubernetes.io/instance=${CITADEL_RELEASE},app.kubernetes.io/name=citadel,app.kubernetes.io/component=api" -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || echo "${CITADEL_RELEASE}")
SVC_TYPE=$(kubectl -n "$CITADEL_NAMESPACE" get svc "$SERVICE_NAME" -o jsonpath='{.spec.type}' 2>/dev/null || echo "NodePort")
SVC_PORT=$(kubectl -n "$CITADEL_NAMESPACE" get svc "$SERVICE_NAME" -o jsonpath='{.spec.ports[0].port}' 2>/dev/null || echo "443")
NODE_PORT=$(kubectl -n "$CITADEL_NAMESPACE" get svc "$SERVICE_NAME" -o jsonpath='{.spec.ports[0].nodePort}' 2>/dev/null || true)
LB_IP=$(kubectl -n "$CITADEL_NAMESPACE" get svc "$SERVICE_NAME" -o jsonpath='{.status.loadBalancer.ingress[0].ip}{.status.loadBalancer.ingress[0].hostname}' 2>/dev/null || true)

SCHEME="https"
LOCAL_PORT="8443"
if [[ "$SVC_PORT" == "80" || "$CITADEL_TLS_ENABLED" != "true" ]]; then
  SCHEME="http"
  LOCAL_PORT="8080"
fi

if [[ "$CITADEL_VERIFY" == "true" ]]; then
  log "Running Helm test for release '${CITADEL_RELEASE}'..."
  helm -n "$CITADEL_NAMESPACE" test "$CITADEL_RELEASE"

  if command -v curl >/dev/null 2>&1; then
    log "Verifying /health endpoint via port-forward..."
    kubectl -n "$CITADEL_NAMESPACE" port-forward "svc/${SERVICE_NAME}" "${LOCAL_PORT}:${SVC_PORT}" >/dev/null 2>&1 &
    PORT_FORWARD_PID=$!
    sleep 2
    curl -kfsS "${SCHEME}://127.0.0.1:${LOCAL_PORT}/health" >/dev/null
    kill "$PORT_FORWARD_PID" >/dev/null 2>&1 || true
    PORT_FORWARD_PID=""
    log "/health check passed."
  fi
fi

# 6. Print access instructions
NODE_IP="${NODE_IP:-<node-ip>}"
HAS_TLS_SECRET="false"
if kubectl -n "$CITADEL_NAMESPACE" get secret "${SERVICE_NAME}-tls" >/dev/null 2>&1; then
  HAS_TLS_SECRET="true"
fi

echo ""
echo "============================================================"
echo "  Citadel ${CITADEL_VERSION} deployed successfully!"
echo "============================================================"
echo "Namespace : ${CITADEL_NAMESPACE}"
echo "Release   : ${CITADEL_RELEASE}"
echo "Service   : ${SERVICE_NAME} (${SVC_TYPE}, port ${SVC_PORT})"
if [[ "$SVC_TYPE" == "NodePort" && -n "$NODE_PORT" ]]; then
  echo "Access    : ${SCHEME}://${NODE_IP}:${NODE_PORT}"
elif [[ "$SVC_TYPE" == "LoadBalancer" && -n "$LB_IP" ]]; then
  echo "Access    : ${SCHEME}://${LB_IP}:${SVC_PORT}"
fi
echo "Port-Fwd  : kubectl -n ${CITADEL_NAMESPACE} port-forward svc/${SERVICE_NAME} ${LOCAL_PORT}:${SVC_PORT}"
if [[ "$HAS_TLS_SECRET" == "true" ]]; then
  echo "TLS CA    : kubectl -n ${CITADEL_NAMESPACE} get secret ${SERVICE_NAME}-tls -o jsonpath='{.data.ca\.crt}' | base64 -d > citadel-ca.crt"
fi
if [[ -n "$GENERATED_PASSWORD" ]]; then
  echo "Admin User: ${CITADEL_ADMIN_USER}"
  echo "Admin Pass: ${GENERATED_PASSWORD}"
  echo "            (Change this password after first login)"
fi
echo ""
echo "Backup Key: kubectl -n ${CITADEL_NAMESPACE} get secret ${SECRET_NAME} -o jsonpath='{.data.CITADEL_FERNET_KEY}' | base64 -d && echo"
echo "            (Store CITADEL_FERNET_KEY safely! Loss of this key makes stored secrets unreadable.)"
echo ""
echo "Docs      : https://github.com/dataxera/citadel/blob/v${CITADEL_VERSION}/docs/installation/citadel-production-deployment.md"
echo "============================================================"
