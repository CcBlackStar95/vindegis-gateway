#!/usr/bin/env bash
# Build and run the real MongoDB + Motor end-to-end harness.
# Usage: tests/e2e/motor/run.sh   (KEEP=1 leaves the compose project running)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
COMPOSE="$HERE/docker-compose.yml"

cleanup() {
    local status=$?
    trap - EXIT
    if [ "$status" -ne 0 ]; then
        echo "--- compose logs (tail) ---" >&2
        docker compose -f "$COMPOSE" logs --tail=80 \
            gateway tunnel client mongodb mock-oidc >&2 || true
    fi
    if [ "${KEEP:-0}" = "1" ]; then
        echo "KEEP=1: leaving the compose project running"
    else
        docker compose -f "$COMPOSE" down -v --remove-orphans || true
    fi
    exit "$status"
}
trap cleanup EXIT

cd "$ROOT"

docker compose -f "$COMPOSE" up -d --build --wait

export MOTOR_URI="${MOTOR_URI:-mongodb://127.0.0.1:${MOTOR_PORT:-27018}/?directConnection=true}"
export MOTOR_GATEWAY_URL="${MOTOR_GATEWAY_URL:-ws://127.0.0.1:${GATEWAY_PORT:-18080}/tunnel/mongo}"

echo "running Motor end-to-end tests (MOTOR_URI=$MOTOR_URI)"
python -m unittest discover -s tests/e2e/motor -p "test_*.py" -v
