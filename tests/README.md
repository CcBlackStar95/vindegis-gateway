# Gateway integration tests

Python standard-library harness. The gateway runs as the built image with a mock
upstream and a mock OIDC/JWKS server on a private Docker network.

Status: **109 tests, all passing** on the built image with `NGINX_WORKERS=auto`.
CI also runs the suite hardened (`--read-only --cap-drop=ALL`, tmpfs `/tmp`) with
`NGINX_WORKERS=4`. The gateway listens on 8080 inside the container; the JSON
instance uses `JSON_PORT` (default 8082), and the account-limit instance uses
`ACCOUNT_PORT` (default 8083).

`test_versions.py` checks the root `VERSION` file, the three Dockerfile
`ARG VERSION` defaults and `vindegis_client.__version__`. It runs before the
containers start and needs no Docker.

## Run

    # Windows
    .\tests\run.ps1                 # build image, start containers, run, clean up
    .\tests\run.ps1 -SkipBuild      # reuse vindegis:test
    .\tests\run.ps1 -Hardened       # read-only rootfs, no capabilities, tmpfs
    .\tests\run.ps1 -Workers 4      # exercise several nginx workers
    .\tests\run.ps1 -Keep           # leave containers up for inspection

    # Linux / CI
    tests/run.sh
    HARDENED=1 WORKERS=4 KEEP=1 tests/run.sh

Requires Docker, Python 3 and network access for the first image build (`apk`
and `opm`). The suite starts:

| container | role |
|---|---|
| `gw-oidc` (`mock-oidc:8080`) | discovery + JWKS; tokens are signed fixtures |
| `gw-upstream` (`mock-upstream:9000`) | HTTP echo and WebSocket echo |
| `gw-gateway` (`127.0.0.1:8080`) | the image under test |
| `gw-account` (`127.0.0.1:8083`) | authenticated gateway with `ACCOUNT_RATE_LIMIT_RPS=2` |

Override the host port with `-Port` / `PORT`; the account port with
`-AccountPort` / `ACCOUNT_PORT`.

## What is covered

* routing, unknown routes, `..;` path rejection and JSON `${NAME}` interpolation
* bearer, cookie and session credentials; identity-header spoofing; CORS
  preflight; CSRF fail-closed on cookie state changes
* expired, wrong-audience, refresh-type, bad-signature and unknown-`kid` tokens
* WebSocket handshakes: 401 without credentials, 403 without a role, 101 byte
  echo, 426 on a ws-only route, cookie-Origin checks and `STREAM_MAX_PER_IDENTITY`
* per-service tunnel authorization: `db-tunnel` + `svc-mongo-tunnel` opens
  `/tunnel/mongo`; another service's role is 403; a missing segment is 400
* proxy profiles, inbound framing, slowloris header timeout and the stream idle
  timeout with slot release
* per-account/per-route rate limits, `Retry-After`, `rate_limit_rps=0`, and
  startup rejection of burst-without-rps
* S3 path mapping, signed-body hashing with client `x-amz-*` stripping, the
  16 MiB early 413, presigned bypass and unsigned-header 403, and
  `virtual_host` Host/path mapping
* `app_subpath` (`X-Forwarded-Prefix` and `Location` rewriting) and
  `strip_prefix`
* `X-Gateway-Secret` split between HTTP/WS upstreams and tunnel routes; trusted
  forwarded headers with and without `TRUSTED_PROXIES`
* fail-closed startup: strict mode refusing `NO_AUTH`, short/placeholder secrets,
  a signing S3 route without roles, `app_subpath` on S3, and a tunnel route
  without a distinct secret
* `/metrics` counters and the JSON access log fields, with no query strings,
  cookies, `Authorization` or tokens
* version consistency across `VERSION`, Dockerfiles and the client package

## Separate suites

The webapp backend suite (from `webapp/backend`, `python -m pytest`) has **395
collected tests** (393 passed, 2 skipped on Windows for a symlink case). It covers
the managed/unmanaged service model, stack-backed overrides, multi-endpoint
routing and compose port union, presets, route ownership, the panel tunnel map,
the token edge-case matrix, security guards, advanced-YAML validation and
route/render parity. It is not part of the gateway discovery run.

The frontend log-XSS regression is
[`../webapp/frontend/tests/log-xss.mjs`](../webapp/frontend/tests/log-xss.mjs)
(`npm run test:unit`); CI runs it after `npm run build`. The client package has
its own standard-library suite in [`../client/tests/`](../client/tests/)
(`python -m unittest discover -s client/tests`).

Real-service harnesses:

* [`e2e/s3/`](e2e/s3/README.md): signed S3 against real MinIO (13 checks).
* [`e2e/motor/`](e2e/motor/README.md): client -> gateway -> tunnel -> `mongod`
  with Motor.
* [`topology/`](topology/README.md): gateway-only raw-TCP refusal, a generic
  WebSocket bridge, the local client listener and negative role/secret cases.

## CI

`.github/workflows/ci.yml` runs ten jobs on push to `master`/`main`, pull
requests and manual dispatch: the gateway suite in default and hardened modes,
Motor e2e, client tests/build, backend pytest, frontend build plus unit check,
webapp image builds with prefixed-nginx smoke, the topology matrix, standalone
compose validation, the real-MinIO S3 smoke, and dependency audits. The security
job runs `pip-audit` for backend, tunnel, client and e2e plus
`npm audit --audit-level=high`; pins are updated manually.

## Not covered

* `NO_AUTH` mode, real Keycloak login/session cookies, and multiple workers
  beyond the hardened run.
* Virtual-hosted S3 buckets against real MinIO (`MINIO_DOMAIN`) and regions other
  than `us-east-1`; the real-MinIO harness covers the signed path and presigned
  modes.
* Motor/Mongo end-to-end: the gateway suite stops at the gateway and never
  imports Motor.

## Fixtures

`gen_fixtures.py` regenerates `fixtures/jwks.json` and `fixtures/tokens.json`
with openssl; the RSA key is temporary and never stored. Tokens are test-only
and expire in 2039. The set includes `valid` (with `svc-mongo-tunnel`),
`tunnel_only` (no per-service role) and `service_redis`, so tunnel allow/deny
paths are exercised. Only the public JWKS and signed tokens are used at run time.
