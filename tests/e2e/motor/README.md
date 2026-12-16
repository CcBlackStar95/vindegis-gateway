# Motor / MongoDB end-to-end harness

This suite proves that an **unmodified MongoDB driver** (Motor)
works through the complete deployment chain:

    Motor -> client bridge -> gateway -> tunnel -> mongod

Unlike `tests/`, this tree is intentionally outside the gateway discovery suite,
so the normal `python -m unittest discover -s tests` run does not import Motor,
connect to MongoDB, or require Docker Compose.

## Topology

| Service | Role | Host port |
|---|---|---|
| `mongodb` | real `mongo:7.0`, no authentication | none |
| `mock-oidc` | discovery, JWKS, password/refresh token endpoint | none |
| `tunnel` | WebSocket <-> TCP server bridge, `TUNNEL_MAX_AGE=3` | none |
| `gateway` | root image + `routes.lua`, JWT/role check for `/tunnel` | `127.0.0.1:18080` |
| `client` | local TCP -> WebSocket bridge (opt-in password grant) | `127.0.0.1:27018` |

All services share the compose default network. Only the gateway (for the
negative WebSocket handshake test) and the client's local MongoDB listener are
published, and both binds are loopback-only.

`mock-oidc` serves the `tests/fixtures/tokens.json` fixtures. That means **no
real Keycloak is started or needed**. `alice` / `test` is accepted by the mock
password grant (the fixture sets `ALLOW_PASSWORD_GRANT=1`) and receives the
`db-tunnel` role; the `no_role` fixture is used
for the 403 check.

## Prerequisites

* Docker with the Compose plugin (v2 syntax)
* Python 3.13
* Motor and websockets installed by the caller (the runners do **not** install
  Python packages):

      python -m pip install -r tests/e2e/motor/requirements.txt

Network access is needed on the first run to pull `mongo:7.0` and
`python:3.13-alpine` and to build the gateway/tunnel/client images.

## Run

    # Linux / CI
    bash tests/e2e/motor/run.sh

    # Windows
    .\tests\e2e\motor\run.ps1

    # leave the compose project running for inspection
    KEEP=1 bash tests/e2e/motor/run.sh
    .\tests\e2e\motor\run.ps1 -Keep

The runners execute:

    docker compose -f tests/e2e/motor/docker-compose.yml up -d --build --wait
    python -m unittest discover -s tests/e2e/motor -p "test_*.py" -v

On failure they print logs for `gateway`, `tunnel`, `client`, `mongodb` and
`mock-oidc`, then remove the project with `down -v` (unless `KEEP=1`/`-Keep`).

Environment overrides:

| Variable | Default | Meaning |
|---|---|---|
| `GATEWAY_PORT` | `18080` | host port for the gateway |
| `MOTOR_PORT` | `27018` | host port for the client's MongoDB listener |
| `MOTOR_URI` | `mongodb://127.0.0.1:27018/?directConnection=true` | URI used by the test |
| `MOTOR_GATEWAY_URL` | `ws://127.0.0.1:18080/tunnel/mongo` | URL for the 403 check |

Motor uses `directConnection=true` because the client bridge exposes a single
local endpoint, not a replica-set topology.

## What is tested

1. **Insert / find / aggregate.** Drops the collection, inserts three documents,
   reads them back in order, and runs a `$match` + `$group` aggregation with
   asserted counts and sums.
2. **Wrong role is refused at the gateway.** Opens a raw WebSocket handshake to
   the gateway with the valid `no_role` token and expects
   `websockets.exceptions.InvalidStatus` with HTTP **403**.
3. **Reconnect after a forced close.** Inserts and reads through a pooled
   connection, sleeps 5 s (the tunnel closes connections after
   `TUNNEL_MAX_AGE`, jittered to 2.7-3.3 s), then performs another find, insert
   and find on the **same** Motor client. Success proves the driver replaces
   the dead tunnel connection instead of failing permanently.

### Why `TUNNEL_MAX_AGE=3`

Production uses 1800 s (30 min). Waiting 30 minutes in CI is not practical,
so this harness deliberately overrides the max age to 3 s and waits 5 s. The
mechanism is identical: the server bridge closes the WebSocket with code 1001,
the client bridge closes the local TCP socket, and Motor has to reconnect.

## CI

`.github/workflows/ci.yml` has a separate `motor-e2e` job (ubuntu-latest,
30 minute timeout): it installs `tests/e2e/motor/requirements.txt` and runs
`bash tests/e2e/motor/run.sh`. The existing gateway, webapp and standalone jobs are
unchanged.

## Caveats

* This is a test-only stack: `mongod` has no auth and the session/upstream
  secrets are literals. Do not deploy it.
* The client listener is published only on `127.0.0.1`.
* The suite relies on pymongo's reconnect behaviour. If a target environment
  cannot demonstrate reconnect after the forced close, the failure is reported
  as a test failure rather than retried or masked.
