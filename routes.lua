-- Route table, loaded once at startup (path: $GATEWAY_ROUTES, default
-- <nginx prefix>/conf/routes.lua). Mount your own file to add services.
--
-- Route fields:
--   name      unique, [A-Za-z0-9_-]; also names the session cookie (<name>_oidc)
--   prefix    path-segment prefix: "/blazegraph" matches /blazegraph and
--             /blazegraph/..., not /blazegraphX
--   login     true  -> browsers without a session are redirected to Keycloak and
--                      the OIDC callback is served at <prefix>/callback
--                      (register https://<host><prefix>/callback in Keycloak)
--             false -> JWT only (Authorization header or auth_token cookie)
--   upstream  "http://host:port" (no path); the request path is passed as is
--   ws_upstream  optional "http://host:port" for `Upgrade: websocket` requests
--             Plain requests keep going to `upstream`; a route
--             with only ws_upstream answers plain requests with 426.
--             A ws route MUST declare `roles` or allow_all_authenticated = true.
--   profile   "default" | "bulk" | "stream"; "default" = HTTP/1.0, no buffering.
--             "bulk" = HTTP/1.1, response buffering on, request buffering off,
--             5 min send/read timeouts (large/long responses; needs `upstream`).
--             "stream" = long idle timeout, HTTP/1.1, no buffering.
--             Upgrades always use the stream profile.
--   strip_prefix  true = /prefix/<path> is proxied as /<path> (an upstream that
--             serves its own root; not valid on s3 routes)
--   app_subpath  true = the app is mounted under its public prefix: implies
--             strip_prefix, sends X-Forwarded-Prefix: <prefix> upstream (HTTP
--             and WebSocket handshakes) and keeps 3xx Location values under the
--             prefix (local and same-host/upstream URLs only). Not valid on s3.
--   s3        { endpoint, bucket, signing, access_key, secret_key, region }
--             maps <prefix>/<key> -> /<bucket>/<key> and optionally signs (SigV4).
--             With signing, client-supplied x-amz-* headers are dropped, and the
--             route MUST declare `roles` or allow_all_authenticated = true.
--   roles        optional list; the user needs ANY of these (realm roles, or roles of
--                KEYCLOAK_CLIENT_ID) -> otherwise 403
--   service_role optional role pattern with exactly one %s on a ws/stream route;
--                the first path segment after the prefix is substituted, so
--                /tunnel/mongo requires svc-mongo-tunnel. Only the
--                gateway checks it; the tunnel trusts the asserted identity.
--   write_roles  optional list that replaces `roles` for non-GET/HEAD/OPTIONS requests
--   keep_cookies true -> forward the gateway's own cookies (auth_token, <name>_oidc*)
--                to the upstream; by default they are removed
--
-- !! Without `roles`, EVERY valid token/session gets full access to the route (a warning
-- !! is logged at startup). Two kinds fail startup instead, unless `roles` or
-- !! allow_all_authenticated = true is set: `ws_upstream`, and `s3` with signing (the
-- !! gateway signs with its own credentials, so that means the whole bucket).
--
-- All routes share the same authentication, identity headers
-- (X-User / X-Email / X-Roles) and CORS policy.
local env = os.getenv

local function set(name)
  local v = env(name)
  return v ~= nil and v ~= ""
end

local function truthy(name)
  local v = (env(name) or ""):lower()
  return v == "true" or v == "1" or v == "yes"
end

local routes = {}

-- A normal web service with interactive login
if set("BLAZEGRAPH_UPSTREAM") then
  routes[#routes + 1] = {
    name     = "blazegraph",
    prefix   = "/blazegraph",
    upstream = env("BLAZEGRAPH_UPSTREAM"),     -- e.g. http://blazegraph:9999
    login    = true,
    -- roles = { "blazegraph-user" },
  }
end

-- S3 / MinIO, JWT only
if set("BACKEND_ENDPOINT") then
  routes[#routes + 1] = {
    name   = "assets",
    prefix = "/assets",
    login  = false,
    s3     = {
      endpoint   = env("BACKEND_ENDPOINT"),
      bucket     = env("BACKEND_BUCKET"),
      signing    = truthy("USE_AWS_SIGNING"),
      access_key = env("BACKEND_ACCESS_KEY"),
      secret_key = env("BACKEND_SECRET_KEY"),
      region     = env("AWS_REGION"),          -- default us-east-1
    },
    -- roles       = { "assets-reader", "assets-writer" },
    -- write_roles = { "assets-writer" },
  }
end

-- Raw TCP WebSocket tunnel. The gateway authenticates the
-- handshake and checks the role; the tunnel is protocol-agnostic, so the
-- service's own authentication decides what the connection may do. The startup
-- validator refuses a ws route without roles. The role name `db-tunnel` is
-- retained for compatibility.
if set("DB_TUNNEL_UPSTREAM") then
  local function csv(name, fallback)
    local v = env(name)
    if v == nil or v == "" then return fallback end
    local out = {}
    for part in v:gmatch("[^,]+") do
      part = part:match("^%s*(.-)%s*$")
      if part ~= "" then out[#out + 1] = part end
    end
    return out
  end

  -- Per-service authorization: the selected service must be covered by a
  -- role, so a token that may use one tunnel cannot use every tunnel. The
  -- default convention matches the panel's service roles
  -- (`svc-<slug>-tunnel`). Set TUNNEL_SERVICE_ROLE=off only to keep the old
  -- one-role-for-every-service behaviour.
  local service_role = env("TUNNEL_SERVICE_ROLE")
  if service_role == nil or service_role == "" then service_role = "svc-%s-tunnel" end
  if service_role == "off" or service_role == "none" then service_role = nil end

  routes[#routes + 1] = {
    name         = "tunnel",
    prefix       = "/tunnel",
    login        = false,                       -- JWT/cookie only, no browser login redirect
    ws_upstream  = env("DB_TUNNEL_UPSTREAM"),   -- e.g. http://db-bridge:8080
    profile      = "stream",
    tunnel       = true,                        -- gets GATEWAY_TUNNEL_SECRET, not the upstream secret
    roles        = csv("DB_TUNNEL_ROLES", { "db-tunnel" }),
    service_role = service_role,
  }
end

return routes
