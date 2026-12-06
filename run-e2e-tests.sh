#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

set -euo pipefail

MODE="tier2"
KEEP_STACK="false"

for arg in "$@"; do
  case "$arg" in
    --tier2) MODE="tier2" ;;
    --tier3) MODE="tier3" ;;
    --all) MODE="all" ;;
    --keep) KEEP_STACK="true" ;;
    *)
      echo "Unknown option: $arg"
      echo "Usage: $0 [--tier2 | --tier3 | --all] [--keep]"
      exit 1
      ;;
  esac
done

COMPOSE_FILE="docker-compose.e2e.yml"
E2E_BASE_URL="${E2E_BASE_URL:-http://localhost:18080}"
export E2E_BASE_URL

cleanup() {
  local exit_code=$?
  if [ "$exit_code" -ne 0 ]; then
    mkdir -p logs/e2e
    echo "E2E run failed (exit $exit_code). Dumping container logs to logs/e2e/..."
    docker compose -f "$COMPOSE_FILE" logs --no-color --tail=200 > logs/e2e/compose.log 2>&1 || true
  fi
  if [ "$KEEP_STACK" != "true" ]; then
    docker compose -f "$COMPOSE_FILE" down -v --remove-orphans || true
  else
    echo "Keeping E2E stack running (--keep specified)."
  fi
  exit "$exit_code"
}
trap cleanup EXIT

echo "Building and starting Tier 2 E2E stack ($COMPOSE_FILE)..."
docker compose -f "$COMPOSE_FILE" build
docker compose -f "$COMPOSE_FILE" up -d

echo "Waiting for Citadel backend and frontend readiness at $E2E_BASE_URL..."
for i in $(seq 1 60); do
  if curl -fsS "$E2E_BASE_URL/health" >/dev/null 2>&1 && curl -fsS "$E2E_BASE_URL/" >/dev/null 2>&1; then
    echo "Backend and frontend are healthy."
    break
  fi
  if [ "$i" -eq 60 ]; then
    echo "Timed out waiting for $E2E_BASE_URL"
    exit 1
  fi
  sleep 2
done

run_playwright() {
  local use_docker="${E2E_PLAYWRIGHT_DOCKER:-auto}"
  if [ "$use_docker" = "auto" ]; then
    local chrome_bin
    chrome_bin=$(find "${HOME}/.cache/ms-playwright" -name "chrome-headless-shell" -type f 2>/dev/null | head -n 1 || true)
    if [ -z "$chrome_bin" ] || ldd "$chrome_bin" 2>/dev/null | grep -q "not found"; then
      use_docker="true"
    else
      use_docker="false"
    fi
  fi

  if [ "$use_docker" = "true" ]; then
    local pw_version
    pw_version=$(node -p "require('./frontend/node_modules/@playwright/test/package.json').version")
    echo "Running Playwright inside mcr.microsoft.com/playwright:v${pw_version}-noble..."
    docker run --rm --network host \
      -e E2E_BASE_URL="$E2E_BASE_URL" \
      -v "$PWD/frontend:/work" \
      -w /work \
      "mcr.microsoft.com/playwright:v${pw_version}-noble" \
      npx playwright test
  else
    (cd frontend && npx playwright test)
  fi
}

if [ "$MODE" = "tier2" ] || [ "$MODE" = "all" ]; then
  echo "Running Playwright browser E2E suite..."
  run_playwright
fi

if [ "$MODE" = "tier3" ] || [ "$MODE" = "all" ]; then
  echo "Running Tier 3 real Kubernetes E2E suite..."
  uv run --package citadel --no-sync pytest backend/e2e_k8s -v
fi

echo "All requested E2E checks passed."
