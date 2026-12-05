#!/bin/bash
# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

set -euo pipefail

# Start Uvicorn on localhost; Nginx handles external traffic on port 8080
echo "Starting Uvicorn..."
uvicorn citadel.app:app --host 127.0.0.1 --port 8000 &
UVICORN_PID=$!

# Start Nginx (enable TLS on port 8443 when certificate files are mounted)
NGINX_CONF="/etc/nginx/nginx.conf"
if [[ -f /etc/nginx/tls/tls.crt && -f /etc/nginx/tls/tls.key ]]; then
    NGINX_CONF="/etc/nginx/nginx-tls.conf"
    echo "TLS certificates detected; starting Nginx with SSL on port 8443..."
else
    echo "Starting Nginx on port 8080..."
fi
nginx -c "$NGINX_CONF" -g "daemon off;" &
NGINX_PID=$!

cleanup() {
    kill -TERM "$UVICORN_PID" "$NGINX_PID" 2>/dev/null || true
}
trap cleanup SIGTERM SIGINT

# Exit if either process terminates so Kubernetes can restart the pod
wait -n "$UVICORN_PID" "$NGINX_PID"
EXIT_CODE=$?
cleanup
wait || true
exit "$EXIT_CODE"
