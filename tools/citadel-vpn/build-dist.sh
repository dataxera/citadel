#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIST_DIR="${SCRIPT_DIR}/dist"
STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "${STAGE_DIR}"' EXIT

WINTUN_VERSION="${WINTUN_VERSION:-0.14.1}"
WINTUN_URL="https://www.wintun.net/builds/wintun-${WINTUN_VERSION}.zip"
WINTUN_ZIP="${STAGE_DIR}/wintun.zip"

mkdir -p "${DIST_DIR}"
rm -f "${DIST_DIR}"/citadel-vpn-* "${DIST_DIR}"/SHA256SUMS

cd "${SCRIPT_DIR}"

# Download official signed Wintun DLL for Windows TUN mode.
echo "Downloading Wintun ${WINTUN_VERSION}..."
curl -fsSL "${WINTUN_URL}" -o "${WINTUN_ZIP}"
unzip -q -j "${WINTUN_ZIP}" "wintun/bin/amd64/wintun.dll" -d "${STAGE_DIR}/wintun"

for target in linux/amd64 linux/arm64 darwin/amd64 darwin/arm64 windows/amd64; do
    GOOS="${target%/*}"
    GOARCH="${target#*/}"
    PKG_DIR="${STAGE_DIR}/${GOOS}-${GOARCH}"
    mkdir -p "${PKG_DIR}"

    if [ "${GOOS}" = "windows" ]; then
        echo "Building citadel-vpn-windows-${GOARCH}.zip..."
        CGO_ENABLED=0 GOOS="${GOOS}" GOARCH="${GOARCH}" \
            go build -trimpath -ldflags="-s -w" \
            -o "${PKG_DIR}/citadel-vpn.exe" ./cmd/citadel-vpn
        cp "${STAGE_DIR}/wintun/wintun.dll" "${PKG_DIR}/wintun.dll"
        (cd "${PKG_DIR}" && zip -q -9 "${DIST_DIR}/citadel-vpn-windows-${GOARCH}.zip" citadel-vpn.exe wintun.dll)
    else
        echo "Building citadel-vpn-${GOOS}-${GOARCH}.tar.gz..."
        CGO_ENABLED=0 GOOS="${GOOS}" GOARCH="${GOARCH}" \
            go build -trimpath -ldflags="-s -w" \
            -o "${PKG_DIR}/citadel-vpn" ./cmd/citadel-vpn
        chmod 0755 "${PKG_DIR}/citadel-vpn"
        tar -C "${PKG_DIR}" -czf "${DIST_DIR}/citadel-vpn-${GOOS}-${GOARCH}.tar.gz" citadel-vpn
    fi
done

(cd "${DIST_DIR}" && sha256sum citadel-vpn-* > SHA256SUMS)
ls -lh "${DIST_DIR}"
