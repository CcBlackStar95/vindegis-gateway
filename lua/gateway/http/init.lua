-- HTTP request pipeline: route lookup, authentication/authorization, identity
-- headers, cookie stripping and upstream selection. Reached through the
-- entry points in gateway/init.lua (nginx.conf calls require("gateway")).
local util      = require("gateway.util")
local forwarded = require("gateway.forwarded")
local cors    = require("gateway.http.cors")
local auth    = require("gateway.http.auth")
local accounts = require("gateway.accounts")
local metrics = require("gateway.metrics")
local s3      = require("gateway.s3")
local tcp     = require("gateway.tcp")
local routes  = require("gateway.router")
local redirects = require("gateway.http.redirects")

local _M = {}

local cfg

-- set by the gateway only, never trusted from the client
local RESERVED_HEADERS = { "X-User", "X-Email", "X-Roles", "X-Gateway-Secret",
                            "X-Token-Exp", "X-Forwarded-Prefix",
                            "X-HTTP-Method-Override", "X-HTTP-Method",
                            "X-Method-Override",
                            "X-Original-URL", "X-Rewrite-URL" }

local PREFLIGHT = "preflight"
local STREAM    = "stream"
local BULK      = "bulk"
local REDIRECT  = "redirect"

function _M.configure(c)
  cfg = c
end

local function is_gateway_cookie(name)
  if type(name) ~= "string" then return false end
  name = name:lower()
  return name == "auth_token" or name:sub(-5) == "_oidc"
end

-- Remove the gateway's own credentials from the Cookie header before proxying:
-- the upstream has no use for them, and the session cookie alone can exceed the
-- upstream's header limit (Jetty: 8 KB). Names are matched case-insensitively
-- and every route's `<name>_oidc` session cookie is removed, not only this
-- route's: browsers send sibling route cookies on shared parents.
local function strip_gateway_cookies(route)
  if route.keep_cookies then return end
  local header = ngx.var.http_cookie
  if not header then return end
  local kept, changed = {}, false
  for pair in header:gmatch("[^;]+") do
    local name = pair:match("^%s*([^=%s]+)")
    if is_gateway_cookie(name) then
      changed = true
    else
      kept[#kept + 1] = (pair:gsub("^%s+", ""))
    end
  end
  if not changed then return end
  if #kept == 0 then
    ngx.req.clear_header("Cookie")
  else
    ngx.req.set_header("Cookie", table.concat(kept, "; "))
  end
end

-- An upstream must not set a cookie that the gateway owns; otherwise a
-- compromised app could plant `auth_token`/session cookies for the gateway's
-- domain and get them replayed on a protected route.
local function strip_upstream_gateway_cookies()
  local raw = ngx.header["Set-Cookie"]
  if not raw then return end
  local list = type(raw) == "table" and raw or { raw }
  local kept = {}
  for _, value in ipairs(list) do
    local name = tostring(value):match("^%s*([^=%s]+)%s*=")
    if not is_gateway_cookie(name) then kept[#kept + 1] = value end
  end
  if #kept == #list then return end
  if #kept == 0 then
    ngx.header["Set-Cookie"] = nil
  else
    ngx.header["Set-Cookie"] = kept
  end
end

-- Per-service tunnel authorization: a tunnel route can name a role
-- pattern such as "svc-%s-tunnel". The service selected by the first path
-- segment after the prefix must match the caller's roles. This is enforced here,
-- after the route's base `roles` check, so a token allowed for one service can
-- no longer reach every tunnel-enabled service.
local function service_role_denial(route, identity)
  if not route.service_role then return nil end
  local prefix = route.prefix or ""
  local uri = ngx.var.uri
  if uri == prefix then
    return { 400, "bad_request", "tunnel service name is required" }
  end
  local service = uri:sub(#prefix + 2):match("^([^/]+)")
  if not service then
    return { 400, "bad_request", "tunnel service name is required" }
  end
  if not service:match("^[A-Za-z0-9._-]+$") then
    return { 400, "bad_request", "invalid tunnel service name" }
  end
  local needed = route.service_role:gsub("%%s", service)
  for _, role in ipairs(identity.role_list or {}) do
    if role == needed then return nil end
  end
  return { 403, "forbidden", "insufficient role for tunnel service" }
end

-- returns nil to let the request through, a denial table {status, error,
-- description}, or PREFLIGHT
local function handle()
  local uri = ngx.var.uri

  -- Routing uses nginx's decoded+normalized path. Refuse what an upstream could
  -- read differently: control characters, "..;" / ".;" segments (servlet
  -- containers treat ";..." as a path parameter, so "/app/..;/admin" escapes),
  -- and backslashes or their encoded remnants (Windows/servlet separators).
  local raw_path = (ngx.var.request_uri or ""):match("^[^?]*")
  local uri_lower = uri:lower()
  if uri:find("%c") or uri:find("/%.%.?;")
      or uri:find("\\", 1, true)
      or uri_lower:find("%5c", 1, true)
      or raw_path:lower():find("%5c", 1, true) then
    return { 400, "bad_request" }
  end

  local route = routes.match(uri)
  if not route then return { 404, "not_found" } end
  ngx.ctx.gw_route = route
  ngx.var.gw_route = route.name
  ngx.var.gw_profile = route.profile or "default"

  -- Apps mounted under a stripped prefix need the canonical trailing slash
  -- before authentication/login; /minio-console must become /minio-console/ so
  -- relative assets and the OIDC callback resolve under the public prefix.
  -- Routes that do not strip the prefix (for example /assets or /tunnel) keep
  -- their exact-prefix behaviour.
  if route.strip_prefix and route.prefix ~= "" and uri == route.prefix then
    local location = forwarded.public_path(route.prefix .. "/")
    local args = ngx.var.args
    if args and args ~= "" then location = location .. "?" .. args end
    ngx.ctx.gw_redirect = location
    return REDIRECT
  end

  if ngx.req.get_method() == "OPTIONS" and ngx.var.http_origin then
    return PREFLIGHT
  end

  -- A presigned S3 URL is a capability signed by MinIO. On an explicitly
  -- presigned-enabled route it skips gateway authentication; MinIO validates
  -- the signature and expiry. An incomplete query does not match.
  local presigned = s3.is_presigned(route)
  if presigned then
    local unsigned = s3.unsigned_presigned_header(route)
    if unsigned then
      return { 403, "unsigned_presigned_header",
               "header " .. unsigned .. " is not covered by X-Amz-SignedHeaders" }
    end
    ngx.ctx.gw_presigned = true
    ngx.var.gw_via = "presigned"
  end

  -- never trust gateway-owned headers sent by the client
  for _, h in ipairs(RESERVED_HEADERS) do ngx.req.clear_header(h) end

  local identity
  if not cfg.no_auth and not presigned then
    if route.login and ngx.var.uri == route.callback then
      return auth.callback(route)
    end
    if route.login and ngx.var.uri == route.logout then
      return auth.logout(route)
    end
    local denial
    identity, denial = auth.authenticate(route)
    if denial then
      metrics.incr("auth_failures")
      return denial
    end
    auth.observe(identity)
    -- authenticated per-account/per-route request limit (after identity is known)
    local allowed, retry_after = accounts.allow(identity, route)
    if not allowed then
      ngx.header["Retry-After"] = tostring(retry_after or 1)
      return { 429, "rate_limited", "per-account rate limit exceeded" }
    end
    denial = auth.authorize(route, identity)
    if denial then
      metrics.incr("auth_failures")
      return denial
    end
    denial = service_role_denial(route, identity)
    if denial then
      metrics.incr("auth_failures")
      return denial
    end
    auth.forward_identity(identity)
    if (route.tunnel or route.service_role) and identity.exp and identity.exp > 0 then
      ngx.req.set_header("X-Token-Exp", tostring(identity.exp))
    end
  end

  strip_gateway_cookies(route)

  -- Public proto/host/port come from a configured trusted proxy only; every
  -- other client keeps its connection values (spoofed X-Forwarded-* ignored).
  forwarded.apply_upstream_headers()

  local target, denial = tcp.route(route, identity)
  if denial then return denial end

  if target.s3 then
    ngx.var.gw_profile = "s3"
    return s3.prepare(route, cfg)
  end

  ngx.var.gw_profile = target.profile or route.profile or "default"

  -- an app mounted under its public prefix needs to know that prefix (HTTP
  -- responses and WebSocket handshakes alike)
  if route.app_subpath then
    ngx.req.set_header("X-Forwarded-Prefix", forwarded.public_path(route.prefix))
  end

  -- assertion header for the upstream: tunnel routes get the tunnel
  -- assertion, every other HTTP/WS upstream gets the (separate) upstream
  -- assertion. Never share the tunnel secret with application upstreams.
  local needs_tunnel_secret = route.tunnel or route.service_role
  if needs_tunnel_secret and not cfg.tunnel_secret then
    return { 503, "misconfigured", "tunnel secret is not configured" }
  end
  if cfg.upstream_secret or cfg.tunnel_secret then
    local secret = cfg.upstream_secret
    if (route.tunnel or route.service_role) and cfg.tunnel_secret then
      secret = cfg.tunnel_secret
    end
    if secret then ngx.req.set_header("X-Gateway-Secret", secret) end
  end

  -- send the upstream the SAME normalized path that was used for routing
  -- (by default nginx would forward the raw request line); a route may ask to
  -- strip its prefix so the upstream sees paths relative to its own root
  local upstream_uri = uri
  if route.strip_prefix then
    upstream_uri = uri:sub(#route.prefix + 1)
    if upstream_uri == "" then
      upstream_uri = "/"
    elseif upstream_uri:sub(1, 1) ~= "/" then
      upstream_uri = "/" .. upstream_uri
    end
  end
  ngx.req.set_uri(upstream_uri, false)
  ngx.var.upstream = target.upstream
  -- original host name for proxy_ssl_name, even when gateway.hosts rewrote the
  -- address (nginx would otherwise verify/SNI the IP)
  ngx.var.gw_upstream_name = target.name or ""

  -- hand the request to a named location after pcall has returned: ngx.exec
  -- must not run inside pcall
  if target.profile == "stream" then return STREAM end
  if target.profile == "bulk" then return BULK end
end

function _M.access()
  local ok, result = pcall(handle)
  if not ok then
    ngx.log(ngx.ERR, "gateway error: ", tostring(result))
    return util.fail(500, "internal_error")
  end
  if result == REDIRECT then
    return ngx.redirect(ngx.ctx.gw_redirect, 308)
  elseif result == PREFLIGHT then
    return cors.preflight()
  elseif result == STREAM then
    return ngx.exec("@gw_stream")
  elseif result == BULK then
    return ngx.exec("@gw_bulk")
  elseif result then
    return util.fail(result[1], result[2], result[3])
  end
end

function _M.header_filter()
  -- Only an upstream response can plant a gateway cookie. Gateway-generated
  -- responses (OIDC login/callback/logout redirects) must keep their own
  -- `<route>_oidc` session cookie.
  local upstream_status = ngx.var.upstream_status
  if upstream_status and upstream_status ~= "" then
    strip_upstream_gateway_cookies()
  end
  cors.response_headers()

  -- keep the browser under the public prefix when the upstream sees the
  -- prefix-stripped path (Apache ProxyPassReverse behaviour). Only rewrite a
  -- redirect that actually came from the upstream: gateway-generated redirects
  -- (the OIDC login) already point at the public identity provider.
  local route = ngx.ctx.gw_route
  if route and route.strip_prefix and upstream_status and upstream_status ~= "" then
    local location = ngx.header["Location"]
    local public_host = forwarded.current().host
    local rewritten = redirects.rewrite(
      location, route, public_host, ngx.status, forwarded.public_path(route.prefix))
    if rewritten ~= location then ngx.header["Location"] = rewritten end
  end
end

return _M
