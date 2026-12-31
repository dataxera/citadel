# Frontend Builder
FROM node:20-slim AS frontend-builder
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
ENV VITE_API_URL=/api/v1
RUN npm run build

# Citadel VPN Client Builder (cross-compiled single binaries served via nginx)
FROM golang:1.24-alpine AS citadel-vpn-builder
WORKDIR /src
COPY tools/citadel-vpn/go.mod ./
RUN go mod download || true
COPY tools/citadel-vpn/ ./
RUN mkdir -p /out && \
    for target in linux/amd64 linux/arm64 darwin/amd64 darwin/arm64 windows/amd64; do \
      GOOS=$(echo "$target" | cut -d/ -f1); \
      GOARCH=$(echo "$target" | cut -d/ -f2); \
      EXT=""; \
      if [ "$GOOS" = "windows" ]; then EXT=".exe"; fi; \
      CGO_ENABLED=0 GOOS="$GOOS" GOARCH="$GOARCH" \
        go build -trimpath -ldflags="-s -w" \
        -o "/out/citadel-vpn-${GOOS}-${GOARCH}${EXT}" ./cmd/citadel-vpn; \
    done && \
    cd /out && sha256sum citadel-vpn-* > SHA256SUMS

# Backend Base & Final Image
FROM python:3.13-slim AS backend-base
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv
COPY --from=alpine/helm:3.16.1 /usr/bin/helm /usr/local/bin/helm
COPY --from=alpine/kubectl:1.36.3 /usr/local/bin/kubectl /usr/local/bin/kubectl

WORKDIR /app
ENV PYTHONUNBUFFERED=1
ENV PATH="/app/.venv/bin:$PATH"

# Install system dependencies
RUN apt-get update && apt-get install -y \
    libpq-dev \
    postgresql \
    nginx \
    && rm -rf /var/lib/apt/lists/*

# Copy backend configuration
COPY backend/pyproject.toml uv.lock ./

# Install production dependencies
RUN uv sync --frozen --no-dev --no-install-project

# Copy application code
COPY backend/src ./src
COPY backend/migration ./migration
COPY backend/alembic.ini ./
COPY backend/README.md ./
COPY VERSION.txt ./VERSION.txt

# Install the local package without re-resolving workspace lock paths
RUN uv pip install --no-deps -e .
ENV UV_NO_SYNC=1

# Set up user and permissions
RUN groupadd -r app && useradd -m -g app -s /sbin/nologin app && \
    mkdir -p /var/lib/nginx /var/log/nginx && \
    chown -R app:app /app /var/lib/nginx /var/log/nginx

# Test Stage
FROM backend-base AS test
COPY backend/tests ./tests
USER app
RUN uv sync --frozen --no-install-project && \
    uv pip install --no-deps -e .
CMD ["uv", "run", "--no-sync", "pytest", "tests"]

# Final Image
FROM backend-base
ENV UV_OFFLINE=1
# Copy assets from frontend-builder
COPY --from=frontend-builder /app/dist /usr/share/nginx/html
# Copy prebuilt citadel-vpn client binaries
COPY --from=citadel-vpn-builder /out /usr/share/nginx/html/downloads

# Copy configurations
COPY container/nginx.conf /etc/nginx/nginx.conf
COPY container/nginx-tls.conf /etc/nginx/nginx-tls.conf
COPY container/start.sh /app/start.sh
RUN chmod +x /app/start.sh && \
    chown app:app /app/start.sh /usr/share/nginx/html

USER app
EXPOSE 8080 8443
CMD ["/app/start.sh"]
