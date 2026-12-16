# AGENTS.md

Instructions for AI coding agents working on **Vindegis**. Read this before
changing code.

## 1. What this software is

Vindegis is a self-hosted zero-trust service gateway. One OpenResty/Lua gateway
puts JWT/OIDC authentication, identity headers, CORS and rate limits in front of:

- HTTP upstreams,
- S3-compatible buckets (optional SigV4 signing),
- WebSocket/streaming HTTP,
- raw TCP services, relayed over a WebSocket tunnel,
- unmodified local TCP clients through a client bridge.

The admin panel in `webapp/` is optional and **root-equivalent** on the host
because it mounts the Docker socket.

The **gateway is the only public component**. The tunnel must have no host port.
The client publishes loopback ports only. Application services get no direct
host ports.

## 2. Repository layout

| Path | Purpose |
|---|---|
| `lua/gateway/`, `nginx.conf`, `routes.lua`, `aws_signer.lua`, `entrypoint.sh`, `Dockerfile` | Gateway |
| `tunnel/` | WebSocket-to-TCP server bridge |
| `client/` | Local TCP-to-WebSocket bridge and CLI (`vindegis_client`) |
| `webapp/backend/` | FastAPI panel backend |
| `webapp/frontend/` | Vue 3 + Vite panel |
| `deploy/standalone/` | Gateway-only, gateway+tunnel, client, Keycloak templates |
| `dev/` | Development stack (Keycloak, MinIO, Elasticsearch, MongoDB, tunnel, panel) |
| `tests/` (including `tests/e2e/`) | Gateway suite, topology matrix, signed S3 and Motor harnesses |
| `docs/` | User and operator documentation (start at `docs/README.md`) |
| `internal/` | Private planning notes; gitignored, never publish |

## 3. Golden rules

- **Never commit secrets.** Only `.env.example` templates belong in the repo.
  `.env`, private keys, tokens and `secrets/` are ignored. Do not print tokens
  or credentials in logs, errors, tests or commit messages.
- **Never weaken authentication.** Do not remove role checks, CSRF origin
  checks, token `typ`/`aud`/`iss` validation, per-service tunnel roles, stream
  caps or rate limits.
- **Never use these outside local development:** `NO_AUTH=true`,
  `CORS_ALLOWED_ORIGINS=*`, `TRUSTED_PROXIES=0.0.0.0/0` or `::/0`,
  `TUNNEL_SERVICE_ROLE=off`, `ALLOW_UPSTREAM_SECRET_FOR_TUNNEL`.
  `GATEWAY_STRICT_STARTUP=true` rejects them.
- **Do not expose** the dev stack, panel, tunnel, Docker socket, `/metrics` or
  service containers publicly.
- **Do not edit generated/runtime state:** `dev/runtime/*`,
  `dev/keycloak/data/`, `webapp/data/`, `webapp/services/`, `webapp/runtime/`,
  `webapp/frontend/dist/`, `.venv/`, `node_modules/`, caches, and
  `/tmp/gateway-*.conf` inside the gateway (edit `entrypoint.sh` instead).
- **Keep route and environment contracts stable.** They are cross-component API.

## 4. Build and run

Run from the repo root. On Windows PowerShell use `npm.cmd` (the `.ps1` shim is
blocked by execution policy).

```powershell
# Gateway image
docker build -t gateway .
docker build -t vindegis:test .

# Tunnel / client / panel images
docker build -t vindegis-tunnel tunnel/
docker build -t vindegis-client client/
docker build -t vindegis-webapp-backend:ci webapp/backend
docker build -f webapp/docker/frontend.Dockerfile --build-arg VITE_BASE=/vindegis/ -t vindegis-webapp-frontend:ci webapp

# Development stack
docker compose -f dev/docker-compose.yml up -d --build
```

Dev endpoints: panel `http://127.0.0.1:8090/vindegis/`, API docs
`http://127.0.0.1:8000/api/docs`, Keycloak `http://127.0.0.1:8081`, gateway
`http://127.0.0.1:8080`. The base stack runs the gateway with `NO_AUTH=true`
(local only). Seeded dev users are `admin/admin`, `operator/operator`,
`viewer/viewer`, `dev/dev`; never reuse them.

The dev route file is gitignored. If missing:

```powershell
Copy-Item dev/runtime/gateway/routes.example.json dev/runtime/gateway/routes.json
```

## 5. Tests

Use the smallest suite that covers the change; match CI for security-sensitive
changes.

```powershell
# Gateway integration suite (builds the image, starts mocks, runs, cleans up)
.\tests\run.ps1
.\tests\run.ps1 -SkipBuild
.\tests\run.ps1 -Hardened -Workers 4

# Client and tunnel use unittest (not pytest)
python -m unittest discover -s client/tests -v
python -m unittest discover -s tunnel/tests -v

# Backend uses pytest
cd webapp/backend
python -m pytest

# Frontend
cd webapp/frontend
npm.cmd run build
npm.cmd run test:unit
# Playwright needs the dev stack running
npm.cmd run test:e2e
$env:E2E_DEPLOY="1"; npm.cmd run test:e2e   # opt-in managed deploy

# Signed S3 and Motor e2e
.\tests\e2e\s3\run.ps1
.\tests\e2e\motor\run.ps1
.\tests\topology\run.ps1

# Compose templates (parse only)
docker compose --env-file deploy/standalone/gateway-only/.env.example -f deploy/standalone/gateway-only/compose.yaml config --quiet
docker compose --env-file deploy/standalone/server/.env.example -f deploy/standalone/server/compose.yaml config --quiet
docker compose --env-file deploy/standalone/client/.env.example -f deploy/standalone/client/compose.yaml config --quiet
```

On Linux/CI use `tests/run.sh`, `tests/e2e/s3/run.sh`, `tests/e2e/motor/run.sh`,
`tests/topology/run.sh`. `tests/run.sh` always builds; only the PowerShell
runner has `-SkipBuild`.

There is **no committed ESLint/Prettier/Ruff/Black/mypy/typecheck config**. Do
not claim a lint pass; run builds/tests/audits instead.

## 6. Conventions

- **Lua:** 2-space indent; `local _M = {}` modules; `snake_case`; fail startup
  with `error()`/`assert()` and a clear message; use `lua/gateway/util.lua`
  helpers (`truthy`, `split_csv`, `fail`); auth failures return JSON. Declare new
  environment variables in `nginx.conf` with `env NAME;`. Route validation lives
  in `lua/gateway/router.lua`; keep Lua and JSON schemas identical.
- **Python:** 4-space indent; type hints on new code; `unittest` for
  client/tunnel/e2e, pytest for the backend; never log secrets.
- **Vue/JS:** Vue 3 `<script setup>`; every user-facing string is an i18n key in
  `webapp/frontend/src/locales/en.json`; API calls go through `src/api/*`; `@`
  aliases `src/`.
- **Shell/YAML:** keep `.sh` LF (`.gitattributes` enforces it); 2-space YAML.
- **Versioning:** `VERSION`, root `Dockerfile`, `tunnel/Dockerfile`,
  `client/Dockerfile` and `client/vindegis_client/__init__.py` must agree;
  `tests/test_versions.py` enforces it.

## 7. Adding a route

1. Choose a path-segment prefix and authorize it explicitly.
2. Add the route in `routes.lua` or the JSON route file.
3. If it reads a new variable, add `env NAME;` to `nginx.conf` and set `NAME`.
4. Validate and reload:

   ```powershell
   docker exec vindegis-gateway openresty -t
   docker exec vindegis-gateway openresty -s reload
   ```

5. In the panel, create the service/endpoint and use **Apply routes**. The panel
   merges with standalone routes and tracks ownership in `<routes>.managed`; a
   name collision returns `409 route_ownership_conflict` and writes nothing.
6. Smoke-test the route with a valid bearer token.

Route rules: `ws_upstream` requires `roles` or `allow_all_authenticated=true`; a
signing `s3` route requires **both** `roles` and `write_roles` (or
`allow_all_authenticated=true`); a plain `upstream` without a role decision
starts with a warning. `roles`/`write_roles` need **any** of the listed roles.

## 8. Repository gotchas

- The gateway suite defaults to ports 8080-8084; the dev stack also uses 8080.
  Stop the dev stack or override the runner ports.
- JSON routes interpolate `${NAME}` strictly; a missing variable fails startup.
- `routes.lua` only adds optional routes when their env vars are set.
- Panel apply is a merge, not a replace.
- Keycloak re-imports the realm only when `dev/keycloak/data` is empty.
- Use `127.0.0.1`, not `localhost`, so the token issuer matches.
- `GATEWAY_TUNNEL_SECRET` is required for tunnel routes even outside strict mode.
- `SESSION_SECRET` has no default; without it sessions do not survive restarts.
- `/metrics` is loopback-only by default; RFC1918 needs
  `METRICS_ALLOW_PRIVATE=true`.
- `strip_prefix` redirects an exact prefix to `<prefix>/` with 308 before auth.
- Signed S3 bodies are capped at 16 MiB; presigned URLs need
  `s3.presigned=true`.
- The panel frontend production base is `VITE_BASE=/vindegis/`.
- The gateway Docker context excludes most of the repo; do not rely on `tests/`,
  `dev/`, `client/`, `tunnel/` or `webapp/` during a gateway build.

## 9. Where to look

| Topic | File |
|---|---|
| Overview, install, env, routes | `README.md` |
| Docs index | `docs/README.md` |
| Version/contract | `docs/COMPATIBILITY.md` |
| Exposure policy | `docs/ACCESS_POLICY.md` |
| Revocation | `docs/REVOCATION.md` |
| Route ownership | `docs/ROUTE_OWNERSHIP.md` |
| Panel tunnel map | `docs/TUNNEL_MAP.md` |
| Operations | `docs/runbooks/` |
| Gateway tests | `tests/README.md` |
| Dev stack | `dev/README.md` |
| Standalone templates | `deploy/standalone/README.md` |
| Tunnel | `tunnel/README.md` |
| Client | `client/README.md` |
| Panel | `webapp/README.md` |
| CI | `.github/workflows/ci.yml` |

## 10. Definition of done

1. Route/config change: `openresty -t`, reload, smoke the route.
2. Gateway code: `docker build -t vindegis:test .` then `.\tests\run.ps1 -SkipBuild`.
3. Security/hardened change: `.\tests\run.ps1 -Hardened -Workers 4`.
4. Client: `python -m unittest discover -s client/tests -v` and `python -m build client`.
5. Tunnel: `python -m unittest discover -s tunnel/tests -v`.
6. Backend: `python -m pytest` from `webapp/backend`.
7. Frontend: `npm.cmd run build` and `npm.cmd run test:unit`; Playwright for UI behaviour.
8. Compose/template: `docker compose ... config --quiet` for every affected file.
9. Dependency change: run the CI security audits (`pip-audit`, `npm audit`).
