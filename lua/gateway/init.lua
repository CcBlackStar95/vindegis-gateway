-- Gateway entry points, called from nginx.conf:
--   init_by_lua_block          { require("gateway").init() }
--   access_by_lua_block        { require("gateway").access() }
--   header_filter_by_lua_block { require("gateway").header_filter() }
--
-- Layout:
--   gateway.http  HTTP request pipeline and credentials/CORS
--   gateway.s3    S3/MinIO path mapping and SigV4 signing
--   gateway.tcp   WebSocket/stream handling
--   gateway.router, gateway.util  shared by the transports
local util     = require("gateway.util")
local cors     = require("gateway.http.cors")
local auth     = require("gateway.http.auth")
local accounts = require("gateway.accounts")
local http     = require("gateway.http")
local tcp      = require("gateway.tcp")
local routes   = require("gateway.router")
local forwarded = require("gateway.forwarded")

local _M = {}

local cfg

----------------------------------------------------------------------------
-- startup: read the environment once, validate, fail fast
----------------------------------------------------------------------------

function _M.init()
  local env = os.getenv
  local function nonempty(name)
    local v = env(name)
    if v and v ~= "" then return v end
  end
  local function int_env(name, default, min, max)
    local raw = env(name)
    if raw == nil or raw == "" then return default end
    local value = tonumber(raw)
    if not value or value % 1 ~= 0 or value < min or value > max then
      error(name .. " must be an integer between " .. min .. " and " .. max)
    end
    return value
  end

  -- Public path prefix stripped by the TLS edge (for example /proxy-gateway).
  -- The gateway sees the stripped path; this value is prepended to browser-
  -- facing URLs and session cookie paths so OIDC round-trips stay public.
  local function base_path_env()
    local raw = nonempty("GATEWAY_BASE_PATH")
    if not raw then return "" end
    if #raw > 255 then
      error("GATEWAY_BASE_PATH must be at most 255 characters")
    end
    if raw:find("//", 1, true) then
      error("GATEWAY_BASE_PATH must not contain '//'")
    end
    local path = raw:gsub("/+$", "")
    if path == "" or path == "/" then return "" end
    if path:sub(1, 1) ~= "/" then
      error("GATEWAY_BASE_PATH must start with '/'")
    end
    if path:find("\\", 1, true) or path:find("[%c%s?#]") then
      error("GATEWAY_BASE_PATH must be a clean URL path")
    end
    for segment in path:gmatch("[^/]+") do
      if segment == "." or segment == ".."
          or not segment:match("^[A-Za-z0-9._~-]+$") then
        error("GATEWAY_BASE_PATH must contain only URL path segments")
      end
    end
    return path
  end

  local base_path = base_path_env()

  local issuer = nonempty("KEYCLOAK_ISSUER")
  local client_id = nonempty("KEYCLOAK_CLIENT_ID")
  -- optional public endpoints for browser-facing OIDC; token/JWKS traffic stays
  -- on the internal issuer. Values must be absolute http(s) URLs.
  local function url_or_nil(name)
    local v = nonempty(name)
    if not v then return nil end
    local scheme = v:match("^https://") or v:match("^http://")
    if not scheme or #v == #scheme then
      error(name .. " must be an absolute http:// or https:// URL")
    end
    return v
  end
  local public_authorization_endpoint = url_or_nil("KEYCLOAK_PUBLIC_AUTHORIZATION_ENDPOINT")
  local public_end_session_endpoint = url_or_nil("KEYCLOAK_PUBLIC_END_SESSION_ENDPOINT")
  local public_issuer = url_or_nil("KEYCLOAK_PUBLIC_ISSUER")
  -- authenticated per-account/per-route request rate: 1-second fixed window;
  -- "off" disables, anything else must be a positive integer
  local account_rps = 20
  local raw_account_rps = env("ACCOUNT_RATE_LIMIT_RPS")
  if raw_account_rps ~= nil and raw_account_rps ~= "" then
    if raw_account_rps:lower() == "off" then
      account_rps = nil
    else
      account_rps = tonumber(raw_account_rps)
      if not account_rps or account_rps <= 0 or account_rps % 1 ~= 0 then
        error("ACCOUNT_RATE_LIMIT_RPS must be a positive integer or 'off'")
      end
    end
  end
  local strict = util.truthy(env("GATEWAY_STRICT_STARTUP"))
  local token_introspection = util.truthy(env("TOKEN_INTROSPECTION"))
  local introspection_ttl, introspection_timeout = 10, 500
  if token_introspection then
    introspection_ttl = int_env("TOKEN_INTROSPECTION_TTL", 10, 1, 60)
    introspection_timeout = int_env("TOKEN_INTROSPECTION_TIMEOUT_MS", 500, 50, 5000)
  end
  cfg = {
    no_auth        = util.truthy(env("NO_AUTH")),
    strict         = strict,
    issuer         = issuer and issuer:gsub("/+$", "") or nil,
    public_issuer  = public_issuer and public_issuer:gsub("/+$", "") or nil,
    public_authorization_endpoint = public_authorization_endpoint,
    public_end_session_endpoint   = public_end_session_endpoint,
    base_path      = base_path,
    client_id      = client_id,
    client_secret  = nonempty("KEYCLOAK_CLIENT_SECRET"),
    -- some WAFs in front of Keycloak reject the default lua-resty-http
    -- User-Agent; when set, this is sent on every back-channel request
    keycloak_user_agent = nonempty("KEYCLOAK_USER_AGENT"),
    session_secret = nonempty("SESSION_SECRET"),
    cookie_secure  = env("COOKIE_SECURE") == nil or util.truthy(env("COOKIE_SECURE")),
    auth_debug     = util.truthy(env("AUTH_DEBUG")),
    session_access_token = env("SESSION_KEEP_ACCESS_TOKEN") == nil or util.truthy(env("SESSION_KEEP_ACCESS_TOKEN")),
    leeway         = tonumber(env("JWT_LEEWAY")) or 10,   -- seconds of clock tolerance on exp/nbf
    -- websocket/stream routes: concurrent streams per identity (0 disables the cap)
    stream_max     = tonumber(env("STREAM_MAX_PER_IDENTITY")) or 10,
    -- authenticated requests per (verified iss, sub, route) per second (nil = off)
    account_rate_limit = account_rps,
    -- shared secret sent to upstreams so they can tell traffic came via the gateway
    upstream_secret = nonempty("GATEWAY_UPSTREAM_SECRET"),
    -- separate assertion secret for the raw TCP tunnel. It is required when a
    -- tunnel/service_role route is configured; strict mode refuses the legacy
    -- upstream-secret fallback.
    tunnel_secret   = nonempty("GATEWAY_TUNNEL_SECRET"),
    -- temporary M1 migration: allow the tunnel to reuse GATEWAY_UPSTREAM_SECRET
    -- when no tunnel secret is set. Rejected by strict startup.
    allow_legacy_tunnel_secret = util.truthy(env("ALLOW_UPSTREAM_SECRET_FOR_TUNNEL")),
    -- optional Keycloak token introspection (cached in lua_shared_dict)
    token_introspection = token_introspection,
    introspection_endpoint = nonempty("KEYCLOAK_INTROSPECTION_ENDPOINT"),
    introspection_client_id = nonempty("KEYCLOAK_INTROSPECTION_CLIENT_ID"),
    introspection_client_secret = nonempty("KEYCLOAK_INTROSPECTION_CLIENT_SECRET"),
    introspection_ttl = introspection_ttl,
    introspection_timeout_ms = introspection_timeout,
    introspection_fail_closed = util.truthy(env("TOKEN_INTROSPECTION_FAIL_CLOSED")),
  }
  cfg.audiences = util.split_csv(nonempty("JWT_AUDIENCE") or client_id)

  if strict and cfg.no_auth then
    error("GATEWAY_STRICT_STARTUP forbids NO_AUTH=true")
  end
  if cfg.no_auth then
    ngx.log(ngx.WARN, "NO_AUTH is enabled: authentication is DISABLED for every route")
  else
    if not (cfg.issuer and cfg.client_id) then
      error("KEYCLOAK_ISSUER and KEYCLOAK_CLIENT_ID must be set (or NO_AUTH=true)")
    end
    if strict and not cfg.session_secret then
      error("GATEWAY_STRICT_STARTUP requires SESSION_SECRET (generate one with: openssl rand -hex 32)")
    end
    cfg.discovery_url = cfg.issuer .. "/.well-known/openid-configuration"
    cfg.jwks_uri = cfg.issuer .. "/protocol/openid-connect/certs"
    if not cfg.session_secret then
      ngx.log(ngx.WARN, "SESSION_SECRET not set: login sessions will not survive restarts")
    end
  end

  if cfg.token_introspection then
    if cfg.no_auth then
      error("TOKEN_INTROSPECTION cannot be combined with NO_AUTH=true")
    end
    if not cfg.introspection_endpoint then
      cfg.introspection_endpoint = cfg.issuer .. "/protocol/openid-connect/token/introspect"
    end
    if not cfg.introspection_endpoint:match("^https?://[^/]+") then
      error("KEYCLOAK_INTROSPECTION_ENDPOINT must be an http(s) URL")
    end
    if not (cfg.introspection_client_id and cfg.introspection_client_secret) then
      error("TOKEN_INTROSPECTION requires KEYCLOAK_INTROSPECTION_CLIENT_ID and KEYCLOAK_INTROSPECTION_CLIENT_SECRET")
    end
    ngx.log(ngx.INFO, "token introspection enabled: ", cfg.introspection_endpoint,
            " (cache ", tostring(cfg.introspection_ttl), "s, fail-closed=",
            tostring(cfg.introspection_fail_closed), ")")
  end

  local _, any_origin = cors.configure(env("CORS_ALLOWED_ORIGINS"))
  if any_origin then
    if strict then
      error("GATEWAY_STRICT_STARTUP forbids CORS_ALLOWED_ORIGINS=* with authentication")
    end
    ngx.log(ngx.WARN, "CORS_ALLOWED_ORIGINS=* reflects ANY origin together with credentials; prefer an explicit list")
  end

  auth.configure(cfg)
  accounts.configure(cfg)
  http.configure(cfg)
  tcp.configure(cfg)

  -- Browser-facing URLs (the OIDC redirect_uri) must not be derived from an
  -- untrusted Host header. GATEWAY_PUBLIC_HOST pins the canonical authority;
  -- GATEWAY_ALLOWED_HOSTS narrows which direct Host values are accepted.
  local public_host = nonempty("GATEWAY_PUBLIC_HOST")
  local raw_allowed = nonempty("GATEWAY_ALLOWED_HOSTS")
  local allowed_hosts = {}
  if raw_allowed then
    for _, host in ipairs(util.split_csv(raw_allowed)) do
      host = host:lower():gsub(":%d+$", "")
      if host ~= "" then allowed_hosts[host] = true end
    end
  end
  forwarded.configure({
    public_host = public_host,
    allowed_hosts = allowed_hosts,
    has_allowlist = raw_allowed ~= nil,
    base_path = base_path,
  })

  routes.load(nonempty("GATEWAY_ROUTES") or (ngx.config.prefix() .. "conf/routes.lua"))
  local all = routes.all()
  local has_tunnel = false
  for _, r in ipairs(all) do
    if r.tunnel or r.service_role then has_tunnel = true; break end
  end
  if strict then
    if cfg.allow_legacy_tunnel_secret then
      error("GATEWAY_STRICT_STARTUP forbids ALLOW_UPSTREAM_SECRET_FOR_TUNNEL")
    end
    local raw_role = nonempty("TUNNEL_SERVICE_ROLE")
    if raw_role and (raw_role:lower() == "off" or raw_role:lower() == "none") then
      error("GATEWAY_STRICT_STARTUP forbids TUNNEL_SERVICE_ROLE=off/none")
    end
    for _, r in ipairs(all) do
      if (r.upstream or r.ws_upstream) and not cfg.upstream_secret then
        error("GATEWAY_STRICT_STARTUP requires GATEWAY_UPSTREAM_SECRET for upstream route '" ..
              tostring(r.name) .. "' (the gateway asserts X-Gateway-Secret)")
      end
      if r.tunnel or r.service_role then
        if not r.service_role then
          error("GATEWAY_STRICT_STARTUP requires 'service_role' on tunnel route '" ..
                tostring(r.name) .. "'")
        end
        if not cfg.tunnel_secret then
          error("GATEWAY_STRICT_STARTUP requires GATEWAY_TUNNEL_SECRET for tunnel route '" ..
                tostring(r.name) .. "'")
        end
        if cfg.upstream_secret and cfg.tunnel_secret == cfg.upstream_secret then
          error("GATEWAY_STRICT_STARTUP requires GATEWAY_TUNNEL_SECRET to differ from " ..
                "GATEWAY_UPSTREAM_SECRET")
        end
      end
    end
  end
  if has_tunnel and not cfg.tunnel_secret then
    if cfg.allow_legacy_tunnel_secret and cfg.upstream_secret then
      ngx.log(ngx.WARN, "ALLOW_UPSTREAM_SECRET_FOR_TUNNEL is enabled: the tunnel ",
              "accepts GATEWAY_UPSTREAM_SECRET; give the tunnel its own ",
              "GATEWAY_TUNNEL_SECRET and remove this flag")
      cfg.tunnel_secret = cfg.upstream_secret
    else
      error("GATEWAY_TUNNEL_SECRET is required when a tunnel or service_role " ..
            "route is configured (set it on the gateway and the tunnel; the " ..
            "upstream secret is not reused)")
    end
  end
  if has_tunnel and cfg.upstream_secret and cfg.tunnel_secret == cfg.upstream_secret
      and not cfg.allow_legacy_tunnel_secret then
    ngx.log(ngx.WARN, "GATEWAY_TUNNEL_SECRET equals GATEWAY_UPSTREAM_SECRET: ",
            "application upstreams can use the tunnel assertion; use different values")
  end
  if #all == 0 then
    ngx.log(ngx.WARN, "no routes configured: every request will get 404")
  end
  for _, r in ipairs(all) do
    local target
    if r.s3 then
      target = " -> s3 " .. r.s3.endpoint .. "/" .. r.s3.bucket
    elseif r.ws_upstream then
      target = (r.upstream and (" -> " .. r.upstream) or "") .. " [ws -> " .. r.ws_upstream .. "]"
    else
      target = " -> " .. r.upstream
    end
    ngx.log(ngx.NOTICE, "route ", r.name, ": ", r.prefix == "" and "/" or r.prefix, target,
            r.login and " [login]" or "", r.profile and (" [" .. r.profile .. "]") or "")
  end
end

----------------------------------------------------------------------------
-- request handling (delegated to the HTTP pipeline)
----------------------------------------------------------------------------

function _M.access()
  return http.access()
end

function _M.header_filter()
  return http.header_filter()
end

-- log phase: release per-identity stream accounting (stream routes only)
function _M.log()
  return tcp.release()
end

return _M
