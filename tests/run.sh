#!/usr/bin/env bash
# Build the image, start mock upstream + mock OIDC + gateway, run the suite.
# Usage: tests/run.sh [image]   (KEEP=1 leaves the containers running)
set -euo pipefail

IMAGE="${1:-vindegis:test}"
PORT="${PORT:-8080}"
RATE_PORT="${RATE_PORT:-8081}"
JSON_PORT="${JSON_PORT:-8082}"
ACCOUNT_PORT="${ACCOUNT_PORT:-8083}"
IDLE_PORT="${IDLE_PORT:-8084}"
BASEPATH_PORT="${BASEPATH_PORT:-8085}"
WORKERS="${WORKERS:-auto}"
HARDENED="${HARDENED:-0}"
NETWORK=gwtest
NAMES="gw-gateway gw-ratelimit gw-json gw-account gw-idle gw-basepath gw-upstream gw-oidc gw-invalid gw-invalid-rate gw-json-invalid gw-json-missing gw-strict-secret gw-strict-noauth gw-tunnel-secret-required gw-strict-legacy-tunnel"
TESTS="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$TESTS")"
RUNTIME="$(mktemp -d "${TMPDIR:-/tmp}/vindegis-gw-json.XXXXXX")"
# The gateway runs as `nobody`; mktemp creates 0700, which the container cannot
# traverse when this directory is bind-mounted (CI runs on Linux).
chmod 0755 "$RUNTIME"

HARDENED_ARGS=()
if [ "$HARDENED" = "1" ]; then
    HARDENED_ARGS=(--read-only --cap-drop=ALL --security-opt no-new-privileges
                   --tmpfs /tmp:rw,noexec,nosuid,mode=1777)
fi

cleanup() {
    if [ "${KEEP:-0}" = "1" ]; then
        echo "keeping containers and network '$NETWORK'"
        echo "JSON route runtime directory: $RUNTIME"
        return
    fi
    for name in $NAMES; do docker rm -f "$name" >/dev/null 2>&1 || true; done
    docker network rm "$NETWORK" >/dev/null 2>&1 || true
    rm -rf "$RUNTIME"
}

assert_startup_failure() {
    local container="$1" routes="$2" pattern="$3"
    docker rm -f "$container" >/dev/null 2>&1 || true
    docker run -d --name "$container" --network "$NETWORK" \
        "${HARDENED_ARGS[@]}" \
        -e NO_AUTH=true -e GATEWAY_ROUTES=/etc/gateway/routes.json \
        -v "$TESTS/$routes:/etc/gateway/routes.json:ro" \
        "$IMAGE" >/dev/null
    local running=true
    for _ in $(seq 1 20); do
        sleep 0.5
        running=$(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null || echo unknown)
        [ "$running" = "true" ] || break
    done
    local exit_code log
    exit_code=$(docker inspect -f '{{.State.ExitCode}}' "$container" 2>/dev/null || echo 1)
    log=$(docker logs "$container" 2>&1 || true)
    docker rm -f "$container" >/dev/null 2>&1 || true
    if [ "$running" = "true" ]; then
        echo "$container accepted invalid JSON routes (still running)" >&2
        exit 1
    fi
    if [ "$exit_code" = "0" ]; then
        echo "$container did not fail on invalid JSON routes (exit 0)" >&2
        exit 1
    fi
    if ! printf '%s' "$log" | grep -q "$pattern"; then
        printf '%s\n' "$log" >&2
        echo "$container failed without the expected message: $pattern" >&2
        exit 1
    fi
}
assert_lua_startup_failure() {
    local container="$1" routes="$2" pattern="$3"
    docker rm -f "$container" >/dev/null 2>&1 || true
    docker run -d --name "$container" --network "$NETWORK" \
        "${HARDENED_ARGS[@]}" \
        -e NO_AUTH=true -e GATEWAY_ROUTES=/etc/gateway/routes.lua \
        -v "$TESTS/$routes:/etc/gateway/routes.lua:ro" \
        "$IMAGE" >/dev/null
    local running=true
    for _ in $(seq 1 20); do
        sleep 0.5
        running=$(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null || echo unknown)
        [ "$running" = "true" ] || break
    done
    local exit_code log
    exit_code=$(docker inspect -f '{{.State.ExitCode}}' "$container" 2>/dev/null || echo 1)
    log=$(docker logs "$container" 2>&1 || true)
    docker rm -f "$container" >/dev/null 2>&1 || true
    if [ "$running" = "true" ]; then
        echo "$container accepted invalid Lua routes (still running)" >&2
        exit 1
    fi
    if [ "$exit_code" = "0" ]; then
        echo "$container did not fail on invalid Lua routes (exit 0)" >&2
        exit 1
    fi
    if ! printf '%s' "$log" | grep -q "$pattern"; then
        printf '%s\n' "$log" >&2
        echo "$container failed without the expected message: $pattern" >&2
        exit 1
    fi
}
assert_strict_startup_failure() {
    local container="$1" pattern="$2"
    shift 2
    docker rm -f "$container" >/dev/null 2>&1 || true
    docker run -d --name "$container" --network "$NETWORK" \
        "${HARDENED_ARGS[@]}" "$@" \
        -e GATEWAY_ROUTES=/etc/gateway/routes.lua \
        -v "$TESTS/routes.lua:/etc/gateway/routes.lua:ro" \
        "$IMAGE" >/dev/null
    local running=true
    for _ in $(seq 1 20); do
        sleep 0.5
        running=$(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null || echo unknown)
        [ "$running" = "true" ] || break
    done
    local exit_code log
    exit_code=$(docker inspect -f '{{.State.ExitCode}}' "$container" 2>/dev/null || echo 1)
    log=$(docker logs "$container" 2>&1 || true)
    docker rm -f "$container" >/dev/null 2>&1 || true
    if [ "$running" = "true" ]; then
        echo "$container accepted a strict-mode startup violation (still running)" >&2
        exit 1
    fi
    if [ "$exit_code" = "0" ]; then
        echo "$container did not fail strict startup (exit 0)" >&2
        exit 1
    fi
    if ! printf '%s' "$log" | grep -q "$pattern"; then
        printf '%s\n' "$log" >&2
        echo "$container failed without the expected strict-mode message: $pattern" >&2
        exit 1
    fi
}

trap 'cleanup' EXIT

for name in $NAMES; do docker rm -f "$name" >/dev/null 2>&1 || true; done
docker network rm "$NETWORK" >/dev/null 2>&1 || true

docker build -t "$IMAGE" "$ROOT"
docker network create "$NETWORK" >/dev/null

echo "checking fail-closed startup (signing s3 without roles)"
docker rm -f gw-invalid >/dev/null 2>&1 || true
docker run -d --name gw-invalid --network "$NETWORK" \
    -e NO_AUTH=true -e GATEWAY_ROUTES=/etc/gateway/routes.lua \
    -v "$TESTS/routes_invalid_signing.lua:/etc/gateway/routes.lua:ro" \
    "${HARDENED_ARGS[@]}" \
    "$IMAGE" >/dev/null
running=true
for _ in $(seq 1 20); do
    sleep 0.5
    running=$(docker inspect -f '{{.State.Running}}' gw-invalid 2>/dev/null || echo unknown)
    [ "$running" = "true" ] || break
done
exit_code=$(docker inspect -f '{{.State.ExitCode}}' gw-invalid 2>/dev/null || echo 1)
log=$(docker logs gw-invalid 2>&1 || true)
docker rm -f gw-invalid >/dev/null 2>&1 || true
if [ "$running" = "true" ]; then
    echo "gateway accepted a signing s3 route without roles (still running)" >&2
    exit 1
fi
if [ "$exit_code" = "0" ]; then
    echo "invalid routes did not fail the container (exit 0)" >&2
    exit 1
fi
if ! printf '%s' "$log" | grep -q "signing s3 route must declare"; then
    printf '%s\n' "$log" >&2
    echo "startup failed without the expected fail-closed message" >&2
    exit 1
fi

echo "checking JSON route startup failures"
assert_startup_failure gw-json-invalid routes_invalid.json "must contain a JSON array"
assert_startup_failure gw-json-missing routes_missing_env.json \
    "environment variable JSON_MISSING_VAR is not set"
assert_startup_failure gw-json-invalid routes_invalid_app_subpath.json \
    "'app_subpath' is not valid on an s3 route"

echo "checking rate-limit route startup failures"
assert_lua_startup_failure gw-invalid-rate routes_invalid_rate_limit.lua \
    "rate_limit_burst requires rate_limit_rps"
assert_lua_startup_failure gw-invalid-signing-write routes_invalid_signing_write.lua \
    "must declare 'write_roles'"
assert_lua_startup_failure gw-invalid-s3-vhost routes_invalid_s3_virtual_host.lua \
    "DNS-compatible bucket name"

echo "checking strict standalone startup failures"
assert_strict_startup_failure gw-strict-secret "requires SESSION_SECRET" \
    -e GATEWAY_STRICT_STARTUP=True \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway
assert_strict_startup_failure gw-strict-noauth "forbids NO_AUTH" \
    -e GATEWAY_STRICT_STARTUP=true \
    -e NO_AUTH=true \
    -e SESSION_SECRET=test-session-secret \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway
assert_strict_startup_failure gw-strict-placeholder "rejects the placeholder SESSION_SECRET" \
    -e GATEWAY_STRICT_STARTUP=true \
    -e SESSION_SECRET=generate-a-32-byte-hex-secret-with-openssl-rand-hex-32 \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway
assert_strict_startup_failure gw-strict-cors "forbids CORS_ALLOWED_ORIGINS=*" \
    -e GATEWAY_STRICT_STARTUP=true \
    -e SESSION_SECRET=test-session-secret \
    -e CORS_ALLOWED_ORIGINS='*' \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway
assert_strict_startup_failure gw-strict-proxy "forbids TRUSTED_PROXIES=0.0.0.0/0" \
    -e GATEWAY_STRICT_STARTUP=true \
    -e SESSION_SECRET=test-session-secret \
    -e TRUSTED_PROXIES=0.0.0.0/0 \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway
assert_strict_startup_failure gw-strict-service-role-off "forbids TUNNEL_SERVICE_ROLE=off" \
    -e GATEWAY_STRICT_STARTUP=true \
    -e SESSION_SECRET=test-session-secret \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway \
    -e GATEWAY_UPSTREAM_SECRET=test-upstream-secret \
    -e GATEWAY_TUNNEL_SECRET=test-tunnel-secret \
    -e TUNNEL_SERVICE_ROLE=off \
    -e DB_TUNNEL_UPSTREAM=http://mock-upstream:9000
assert_strict_startup_failure gw-strict-tunnel "requires GATEWAY_TUNNEL_SECRET" \
    -e GATEWAY_STRICT_STARTUP=true \
    -e SESSION_SECRET=test-session-secret \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway \
    -e GATEWAY_UPSTREAM_SECRET=test-upstream-secret \
    -e DB_TUNNEL_UPSTREAM=http://mock-upstream:9000
assert_strict_startup_failure gw-strict-tunnel-same "GATEWAY_TUNNEL_SECRET to differ" \
    -e GATEWAY_STRICT_STARTUP=true \
    -e SESSION_SECRET=test-session-secret \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway \
    -e GATEWAY_UPSTREAM_SECRET=test-upstream-secret \
    -e GATEWAY_TUNNEL_SECRET=test-upstream-secret \
    -e DB_TUNNEL_UPSTREAM=http://mock-upstream:9000
assert_strict_startup_failure gw-tunnel-secret-required "GATEWAY_TUNNEL_SECRET is required" \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway \
    -e GATEWAY_UPSTREAM_SECRET=test-upstream-secret
assert_strict_startup_failure gw-strict-legacy-tunnel "forbids ALLOW_UPSTREAM_SECRET_FOR_TUNNEL" \
    -e GATEWAY_STRICT_STARTUP=true \
    -e SESSION_SECRET=test-session-secret \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway \
    -e GATEWAY_UPSTREAM_SECRET=test-upstream-secret \
    -e GATEWAY_TUNNEL_SECRET=test-tunnel-secret \
    -e ALLOW_UPSTREAM_SECRET_FOR_TUNNEL=true

docker run -d --name gw-upstream --network "$NETWORK" --network-alias mock-upstream \
    -e PORT=9000 -v "$TESTS:/tests:ro" python:3.13-alpine python /tests/mock_upstream.py >/dev/null
docker run -d --name gw-oidc --network "$NETWORK" --network-alias mock-oidc \
    -e MOCK_OIDC_TOKEN_USER_AGENT=vindegis-test-ua \
    -v "$TESTS:/tests:ro" python:3.13-alpine python /tests/mock_oidc.py >/dev/null

cp "$TESTS/routes.json" "$RUNTIME/routes.json"
chmod 0644 "$RUNTIME/routes.json"
docker run -d --name gw-json --network "$NETWORK" -p "$JSON_PORT:8080" \
    "${HARDENED_ARGS[@]}" \
    -e NO_AUTH=true \
    -e GATEWAY_ROUTES=/etc/gateway/routes.json \
    -e JSON_UPSTREAM=http://mock-upstream:9000 \
    -e JSON_S3_ENDPOINT=http://minio:9000 \
    -e JSON_S3_BUCKET=test-bucket \
    -e JSON_S3_ACCESS_KEY=test-access \
    -e JSON_S3_SECRET_KEY=test-secret \
    -v "$RUNTIME:/etc/gateway:ro" \
    "$IMAGE" >/dev/null

docker run -d --name gw-gateway --network "$NETWORK" -p "$PORT:8080" \
    "${HARDENED_ARGS[@]}" \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway \
    -e SESSION_SECRET=test-session-secret \
    -e GATEWAY_UPSTREAM_SECRET=test-upstream-secret \
    -e GATEWAY_TUNNEL_SECRET=test-tunnel-secret \
    -e KEYCLOAK_PUBLIC_END_SESSION_ENDPOINT=http://mock-oidc:8080/logout \
    -e COOKIE_SECURE=false \
    -e AUTH_DEBUG=true \
    -e TOKEN_INTROSPECTION=true \
    -e KEYCLOAK_INTROSPECTION_ENDPOINT=http://mock-oidc:8080/introspect \
    -e KEYCLOAK_INTROSPECTION_CLIENT_ID=gateway \
    -e KEYCLOAK_INTROSPECTION_CLIENT_SECRET=test-introspection-secret \
    -e TOKEN_INTROSPECTION_TTL=10 \
    -e NGINX_WORKERS="$WORKERS" \
    -e CORS_ALLOWED_ORIGINS=https://app.example.com \
    -e STREAM_MAX_PER_IDENTITY=2 \
    -e RATE_LIMIT_RPS=1000 \
    -e RATE_LIMIT_BURST=1000 \
    -e ACCOUNT_RATE_LIMIT_RPS=1000 \
    -e GATEWAY_ROUTES=/etc/gateway/routes.lua \
    -v "$TESTS/routes.lua:/etc/gateway/routes.lua:ro" \
    "$IMAGE" >/dev/null

docker run -d --name gw-ratelimit --network "$NETWORK" -p "$RATE_PORT:8080" \
    "${HARDENED_ARGS[@]}" \
    -e NO_AUTH=true \
    -e RATE_LIMIT_RPS=5 \
    -e RATE_LIMIT_BURST=2 \
    -e TRUSTED_PROXIES=0.0.0.0/0 \
    -e GATEWAY_TUNNEL_SECRET=test-tunnel-secret \
    -e GATEWAY_ROUTES=/etc/gateway/routes.lua \
    -v "$TESTS/routes.lua:/etc/gateway/routes.lua:ro" \
    "$IMAGE" >/dev/null

docker run -d --name gw-account --network "$NETWORK" -p "$ACCOUNT_PORT:8080" \
    "${HARDENED_ARGS[@]}" \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway \
    -e SESSION_SECRET=test-session-secret \
    -e COOKIE_SECURE=false \
    -e AUTH_DEBUG=true \
    -e ACCOUNT_RATE_LIMIT_RPS=2 \
    -e GATEWAY_TUNNEL_SECRET=test-tunnel-secret \
    -e GATEWAY_ROUTES=/etc/gateway/routes.lua \
    -v "$TESTS/routes.lua:/etc/gateway/routes.lua:ro" \
    "$IMAGE" >/dev/null

docker run -d --name gw-idle --network "$NETWORK" -p "127.0.0.1:$IDLE_PORT:8080" \
    "${HARDENED_ARGS[@]}" \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway \
    -e SESSION_SECRET=test-session-secret \
    -e COOKIE_SECURE=false \
    -e AUTH_DEBUG=true \
    -e STREAM_MAX_PER_IDENTITY=1 \
    -e STREAM_IDLE_TIMEOUT=2s \
    -e RATE_LIMIT_RPS=1000 \
    -e RATE_LIMIT_BURST=1000 \
    -e ACCOUNT_RATE_LIMIT_RPS=1000 \
    -e GATEWAY_TUNNEL_SECRET=test-tunnel-secret \
    -e GATEWAY_ROUTES=/etc/gateway/routes.lua \
    -v "$TESTS/routes.lua:/etc/gateway/routes.lua:ro" \
    "$IMAGE" >/dev/null

docker run -d --name gw-basepath --network "$NETWORK" -p "$BASEPATH_PORT:8080" \
    "${HARDENED_ARGS[@]}" \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway \
    -e KEYCLOAK_USER_AGENT=vindegis-test-ua \
    -e SESSION_SECRET=test-session-secret \
    -e GATEWAY_UPSTREAM_SECRET=test-upstream-secret \
    -e GATEWAY_TUNNEL_SECRET=test-tunnel-secret \
    -e GATEWAY_PUBLIC_HOST=gateway.test \
    -e GATEWAY_BASE_PATH=/proxy-gateway \
    -e COOKIE_SECURE=false \
    -e AUTH_DEBUG=true \
    -e GATEWAY_ROUTES=/etc/gateway/routes.lua \
    -v "$TESTS/routes.lua:/etc/gateway/routes.lua:ro" \
    "$IMAGE" >/dev/null

echo "running tests against http://127.0.0.1:$PORT (rate-limit :$RATE_PORT, json :$JSON_PORT, account :$ACCOUNT_PORT, idle :$IDLE_PORT, base-path :$BASEPATH_PORT)"
GW_BASE="http://127.0.0.1:$PORT" GW_RATE_BASE="http://127.0.0.1:$RATE_PORT" \
    GW_JSON_BASE="http://127.0.0.1:$JSON_PORT" GW_ACCOUNT_BASE="http://127.0.0.1:$ACCOUNT_PORT" \
    GW_IDLE_BASE="http://127.0.0.1:$IDLE_PORT" GW_IDLE_TIMEOUT_SECONDS=2 \
    GW_BASEPATH="http://127.0.0.1:$BASEPATH_PORT" \
    GW_JSON_RUNTIME="$RUNTIME" \
    GW_JSON_CONTAINER=gw-json \
    python -m unittest discover -s "$TESTS" -v
