#!/usr/bin/env bash
# Local/private topology matrix: gateway-only negative, gateway +
# tunnel with a generic WebSocket client, gateway + tunnel + client with a local
# TCP listener. No webapp container is started.
set -euo pipefail

IMAGE="${IMAGE:-vindegis:test}"
TUNNEL_IMAGE="${TUNNEL_IMAGE:-vindegis-tunnel:test}"
CLIENT_IMAGE="${CLIENT_IMAGE:-vindegis-client:test}"
PORT="${PORT:-18080}"
TUNNEL_PORT="${TUNNEL_PORT:-18090}"
GATEWAY_ONLY_PORT="${GATEWAY_ONLY_PORT:-18082}"
CLIENT_PORT="${CLIENT_PORT:-18091}"
STALL_TUNNEL_PORT="${STALL_TUNNEL_PORT:-18095}"
SKIP_BUILD="${SKIP_BUILD:-0}"
KEEP="${KEEP:-0}"
NETWORK=gwtopo
NAMES="topo-gateway topo-tunnel topo-gateway-only topo-client topo-oidc topo-echo topo-stall topo-stall-tunnel"

TOPOLOGY="$(cd "$(dirname "$0")" && pwd)"
TESTS="$(dirname "$TOPOLOGY")"
ROOT="$(dirname "$TESTS")"

cleanup() {
    if [ "$KEEP" = "1" ]; then
        echo "keeping topology containers and network '$NETWORK'"
        return
    fi
    for name in $NAMES; do docker rm -f "$name" >/dev/null 2>&1 || true; done
    docker network rm "$NETWORK" >/dev/null 2>&1 || true
}
trap 'cleanup' EXIT

for name in $NAMES; do docker rm -f "$name" >/dev/null 2>&1 || true; done
docker network rm "$NETWORK" >/dev/null 2>&1 || true

if [ "$SKIP_BUILD" != "1" ]; then
    echo "building gateway, tunnel and client images"
    docker build -t "$IMAGE" "$ROOT"
    docker build -t "$TUNNEL_IMAGE" "$ROOT/tunnel"
    docker build -t "$CLIENT_IMAGE" "$ROOT/client"
fi

docker network create "$NETWORK" >/dev/null

echo "starting mock OIDC and TCP echo"
docker run -d --name topo-oidc --network "$NETWORK" --network-alias mock-oidc \
    -v "$TESTS:/tests:ro" python:3.13-alpine python /tests/mock_oidc.py >/dev/null
docker run -d --name topo-echo --network "$NETWORK" --network-alias tcp-echo \
    -e PORT=9000 -v "$TESTS:/tests:ro" python:3.13-alpine \
    python /tests/topology/tcp_echo.py >/dev/null
docker run -d --name topo-stall --network "$NETWORK" --network-alias tcp-stall \
    -v "$TESTS:/tests:ro" python:3.13-alpine \
    python /tests/topology/stall_server.py >/dev/null

echo "starting tunnel on port $TUNNEL_PORT"
docker run -d --name topo-tunnel --network "$NETWORK" --network-alias tunnel \
    -p "127.0.0.1:${TUNNEL_PORT}:8080" \
    -e GATEWAY_TUNNEL_SECRET=topology-tunnel-secret \
    -e TUNNEL_SERVICES=mongo=tcp-echo:9000 \
    -e TUNNEL_PATH_PREFIX=/tunnel \
    "$TUNNEL_IMAGE" >/dev/null
docker run -d --name topo-stall-tunnel --network "$NETWORK" --network-alias tunnel-stall \
    -p "127.0.0.1:${STALL_TUNNEL_PORT}:8080" \
    -e GATEWAY_TUNNEL_SECRET=topology-tunnel-secret \
    -e TUNNEL_SERVICES=stall=tcp-stall:9000 \
    -e TUNNEL_PATH_PREFIX=/tunnel \
    -e TUNNEL_MAX_AGE=2 -e TUNNEL_MAX_PER_IDENTITY=1 \
    "$TUNNEL_IMAGE" >/dev/null

echo "starting gateway on port $PORT"
docker run -d --name topo-gateway --network "$NETWORK" --network-alias gateway \
    -p "127.0.0.1:${PORT}:8080" \
    -e KEYCLOAK_ISSUER=http://mock-oidc:8080 \
    -e KEYCLOAK_CLIENT_ID=gateway \
    -e SESSION_SECRET=topology-session-secret \
    -e GATEWAY_UPSTREAM_SECRET=topology-upstream-secret \
    -e GATEWAY_TUNNEL_SECRET=topology-tunnel-secret \
    -e COOKIE_SECURE=false \
    -e RATE_LIMIT_RPS=1000 -e RATE_LIMIT_BURST=1000 \
    -e ACCOUNT_RATE_LIMIT_RPS=1000 \
    -e GATEWAY_ROUTES=/etc/gateway/routes.lua \
    -v "$TOPOLOGY/routes.lua:/etc/gateway/routes.lua:ro" \
    "$IMAGE" >/dev/null

echo "starting gateway-only instance on port $GATEWAY_ONLY_PORT"
docker run -d --name topo-gateway-only --network "$NETWORK" \
    -p "127.0.0.1:${GATEWAY_ONLY_PORT}:8080" \
    -e NO_AUTH=true -e RATE_LIMIT_RPS=1000 -e RATE_LIMIT_BURST=1000 \
    -e GATEWAY_ROUTES=/etc/gateway/routes_empty.lua \
    -v "$TOPOLOGY/routes_gateway_only.lua:/etc/gateway/routes_empty.lua:ro" \
    "$IMAGE" >/dev/null

echo "starting client bridge on local port $CLIENT_PORT"
docker run -d --name topo-client --network "$NETWORK" \
    -p "127.0.0.1:${CLIENT_PORT}:27018" \
    -e GATEWAY_WS_URL=ws://gateway:8080/tunnel \
    -e KEYCLOAK_TOKEN_URL=http://mock-oidc:8080/token \
    -e KEYCLOAK_CLIENT_ID=gateway \
    -e USERNAME=topology -e PASSWORD=topology -e ALLOW_PASSWORD_GRANT=1 \
    -e ALLOW_INSECURE_TRANSPORT=1 \
    -e TUNNEL_SERVICES=mongo=27018 \
    -e LOCAL_BIND=0.0.0.0 -e ALLOW_NON_LOOPBACK_BIND=1 \
    "$CLIENT_IMAGE" >/dev/null

export GW_TOPOLOGY_BASE="http://127.0.0.1:$PORT"
export GW_TOPOLOGY_TUNNEL="http://127.0.0.1:$TUNNEL_PORT"
export GW_TOPOLOGY_GATEWAY_ONLY="http://127.0.0.1:$GATEWAY_ONLY_PORT"
export GW_TOPOLOGY_CLIENT="http://127.0.0.1:$CLIENT_PORT"
export GW_TOPOLOGY_STALL_TUNNEL="http://127.0.0.1:$STALL_TUNNEL_PORT"
export GW_TOPOLOGY_SECRET="topology-tunnel-secret"

echo "running topology matrix"
python -m unittest discover -s "$TESTS/topology" -p "topology_*.py" -v
