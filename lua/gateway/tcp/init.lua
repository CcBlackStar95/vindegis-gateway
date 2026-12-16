-- WebSocket / stream handling.
--
-- Owns: upgrade detection, choosing between `ws_upstream` and `upstream`,
-- the cookie-authenticated upgrade origin check, per-identity stream accounting
-- and the stream proxy profile (named location @gw_stream in nginx.conf).
-- The handshake itself is an ordinary HTTP request and is authenticated by
-- gateway.http before this module is reached.
local cors      = require("gateway.http.cors")
local forwarded = require("gateway.forwarded")
local metrics   = require("gateway.metrics")

local _M = {}

local cfg

function _M.configure(c)
  cfg = c
end

-- Upgrade header is a comma-separated list; websocket is case-insensitive.
function _M.is_upgrade()
  local value = ngx.var.http_upgrade
  if not value then return false end
  return value:lower():find("websocket", 1, true) ~= nil
end

-- "https://host[:port]" == Host header. Browsers always send Origin on a
-- WebSocket handshake, so a same-origin SPA works without listing itself in
-- CORS_ALLOWED_ORIGINS.
local function same_origin(origin)
  -- compare against the effective public host (trusted X-Forwarded-Host when
  -- the gateway is behind a TLS edge), not the internal connection host
  local host = forwarded.canonical_host()
  if not origin or not host then return false end
  local from_origin = origin:match("^%a[%w+.-]*://([^/]+)")
  return from_origin ~= nil and from_origin:lower() == host:lower()
end

-- Credentials attached by the browser itself (auth_token or the OIDC session
-- cookie) need an Origin check: the CSRF guard is method-based and the
-- handshake is a GET.
local function origin_denial(identity)
  if not identity or (identity.via ~= "jwt-cookie" and identity.via ~= "session") then
    return nil
  end
  local origin = ngx.var.http_origin
  -- No Origin means a non-browser client (it cannot be tricked into attaching
  -- cookies); a browser always sends one.
  if not origin then return nil end
  if cors.origin_allowed(origin) or same_origin(origin) then return nil end
  return { 403, "forbidden", "cross-origin websocket upgrade refused" }
end

local function identity_key(identity)
  local sub = identity and identity.sub
  if type(sub) == "string" and sub ~= "" then return "stream:" .. sub end
  return "stream:ip:" .. (ngx.var.remote_addr or "unknown")
end

-- Count an open stream per identity so one user cannot exhaust the bridge or
-- the database. Disabled when STREAM_MAX_PER_IDENTITY is 0.
local function acquire(identity)
  local max = cfg and cfg.stream_max or 0
  local key
  if max > 0 then
    local dict = ngx.shared.gw_state
    if dict then
      key = identity_key(identity)
      local n, err = dict:incr(key, 1, 0, 86400)
      if not n then
        ngx.log(ngx.ERR, "stream accounting failed: ", tostring(err))
        return { 503, "unavailable", "stream accounting failed" }
      end
      if n > max then
        dict:incr(key, -1)
        return { 429, "too_many_requests", "too many concurrent streams" }
      end
    end
  end
  -- an nginx variable (declared in nginx.conf), not ngx.ctx: the value must
  -- survive the internal redirect to @gw_stream
  metrics.incr("active_streams")
  ngx.var.gw_stream_active = "1"
  if key then ngx.var.gw_stream_key = key end
  return nil
end

-- Called from the log phase: every request has an end, including a stream that
-- nginx closed on a timeout or an upstream that went away.
function _M.release()
  if ngx.var.gw_stream_active == "1" then
    metrics.decr("active_streams")
    ngx.var.gw_stream_active = ""
  end
  local key = ngx.var.gw_stream_key
  if not key or key == "" then return end
  local dict = ngx.shared.gw_state
  if dict then dict:incr(key, -1) end
  ngx.var.gw_stream_key = ""
end

-- Decide where an authenticated request goes.
-- Returns { upstream = ..., profile = "default"|"bulk"|"stream" } or { s3 = true },
-- or nil + a denial table.
function _M.route(route, identity)
  if _M.is_upgrade() then
    -- Only routes that opted in can carry an upgrade; anything else is proxied
    -- as plain HTTP and the upstream is free to reject it.
    if route.ws_upstream == nil and route.profile ~= "stream" then
      if route.s3 then
        return nil, { 400, "bad_request", "websocket upgrade is not supported on this route" }
      end
      if not route.upstream then return nil, { 404, "not_found" } end
      return { upstream = route.upstream, name = route.upstream_name,
               profile = route.profile or "default" }
    end

    local denial = origin_denial(identity)
    if denial then return nil, denial end
    denial = acquire(identity)
    if denial then return nil, denial end
    return { upstream = route.ws_upstream or route.upstream,
             name = route.ws_upstream_name or route.upstream_name,
             profile = "stream", ws = true }
  end

  if route.s3 then return { s3 = true } end
  if not route.upstream then
    return nil, { 426, "upgrade_required", "this route accepts websocket upgrades only" }
  end
  if route.profile == "stream" then
    local denial = acquire(identity)
    if denial then return nil, denial end
  end
  return { upstream = route.upstream, name = route.upstream_name,
           profile = route.profile or "default" }
end

return _M
