#!/bin/bash
# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

set -euo pipefail

# Start Uvicorn on localhost; Nginx handles external traffic on port 8080
echo "Starting Uvicorn..."
uvicorn citadel.app:app --host 127.0.0.1 --port 8000 &
UVICORN_PID=$!

# Start Nginx
echo "Starting Nginx..."
nginx -g "daemon off;" &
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
