#!/usr/bin/env bash
# Build and run the real MinIO signed S3 smoke test.
# Usage: tests/e2e/s3/run.sh   (SKIP_BUILD=1 reuses vindegis:test, KEEP=1 leaves it up)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
IMAGE="${IMAGE:-vindegis:test}"
# Archived Bitnami MinIO image: its entrypoint starts the server (no `server` command).
MINIO_IMAGE="${MINIO_IMAGE:-bitnamilegacy/minio:latest}"
RUN_ID="vindegis-s3-$$"
NETWORK="$RUN_ID"
MINIO="$RUN_ID-minio"
SEED="$RUN_ID-seed"
GATEWAY="$RUN_ID-gateway"
GW_PORT="${GW_PORT:-18090}"
MINIO_PORT="${MINIO_PORT:-19000}"

cleanup() {
    local status=$?
    trap - EXIT
    if [ "$status" -ne 0 ]; then
        echo "--- gateway log (tail) ---" >&2
        docker logs --tail=100 "$GATEWAY" >&2 || true
        echo "--- MinIO log (tail) ---" >&2
        docker logs --tail=100 "$MINIO" >&2 || true
    fi
    if [ "${KEEP:-0}" = "1" ]; then
        echo "KEEP=1: leaving $GATEWAY, $MINIO and network $NETWORK running"
    else
        docker rm -f "$GATEWAY" "$SEED" "$MINIO" >/dev/null 2>&1 || true
        docker network rm "$NETWORK" >/dev/null 2>&1 || true
    fi
    exit "$status"
}
trap cleanup EXIT

cd "$ROOT"

if [ "${SKIP_BUILD:-0}" = "1" ]; then
    docker image inspect "$IMAGE" >/dev/null 2>&1 || {
        echo "image $IMAGE not found; build it or omit SKIP_BUILD=1" >&2
        exit 1
    }
else
    docker build -t "$IMAGE" .
fi

docker network create "$NETWORK" >/dev/null

docker run -d --name "$MINIO" --network "$NETWORK" --network-alias minio \
    -p "127.0.0.1:${MINIO_PORT}:9000" \
    -e MINIO_ROOT_USER=minioadmin \
    -e MINIO_ROOT_PASSWORD=minioadmin \
    "$MINIO_IMAGE" >/dev/null

ready=0
for _ in $(seq 1 60); do
    if docker exec "$MINIO" curl -fsS http://127.0.0.1:9000/minio/health/live >/dev/null 2>&1; then
        ready=1
        break
    fi
    sleep 1
done
if [ "$ready" != "1" ]; then
    echo "MinIO did not become ready" >&2
    exit 1
fi

docker run --rm --name "$SEED" --network "$NETWORK" --entrypoint /bin/sh \
    -e MINIO_ROOT_USER=minioadmin \
    -e MINIO_ROOT_PASSWORD=minioadmin \
    -v "$HERE/seed.sh:/seed.sh:ro" \
    "$MINIO_IMAGE" /seed.sh

docker run -d --name "$GATEWAY" --network "$NETWORK" \
    -p "127.0.0.1:${GW_PORT}:8080" \
    -e NO_AUTH=true \
    -e GATEWAY_ROUTES=/etc/gateway/routes.json \
    -v "$HERE/routes.json:/etc/gateway/routes.json:ro" \
    -e BACKEND_ENDPOINT=http://minio:9000 \
    -e BACKEND_BUCKET=s3private \
    -e BACKEND_ACCESS_KEY=minioadmin \
    -e BACKEND_SECRET_KEY=minioadmin \
    -e AWS_REGION=us-east-1 \
    -e RATE_LIMIT_RPS=1000 \
    -e RATE_LIMIT_BURST=1000 \
    "$IMAGE" >/dev/null

ready=0
for _ in $(seq 1 120); do
    if docker exec "$GATEWAY" wget -q -O /dev/null http://127.0.0.1:8080/healthz >/dev/null 2>&1; then
        ready=1
        break
    fi
    if [ "$(docker inspect -f '{{.State.Running}}' "$GATEWAY" 2>/dev/null || echo false)" != "true" ]; then
        break
    fi
    sleep 0.5
done
if [ "$ready" != "1" ]; then
    echo "gateway did not become healthy" >&2
    exit 1
fi

export GW_S3_BASE="http://127.0.0.1:${GW_PORT}"
export MINIO_DIRECT_BASE="http://127.0.0.1:${MINIO_PORT}"

echo "running signed S3 smoke tests (GW_S3_BASE=$GW_S3_BASE, MINIO_DIRECT_BASE=$MINIO_DIRECT_BASE)"
python -m unittest discover -s tests/e2e/s3 -p "smoke_*.py" -v
