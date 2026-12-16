-- Standardized authentication for every route.
--
-- Credentials, in order of precedence:
--   1. "Authorization: Bearer <jwt>"   -> authoritative: if invalid => 401
--   2. cookie "auth_token" = <jwt>     -> same verification; if invalid and the
--                                         route allows login, fall through to 3
--   3. OIDC session cookie (route.login = true only)
--        - browser navigation without a session -> redirect to the login page
--        - anything else (API call, XHR, assets) -> 401, never an HTML page
--
-- Every function returns an identity table, or nil + a denial {status, error,
-- description}; nothing here terminates the request except the OIDC redirect.
--
-- Hardening (each one found by probing the running gateway):
--   * only real access tokens: Keycloak refresh/offline/ID tokens carry azp=<our
--     client> too and would otherwise pass the audience check
--   * small clock tolerance (JWT_LEEWAY, default 10s) instead of the library's 120s
--   * unknown "kid" budget: lua-resty-openidc re-downloads the JWKS for every
--     unknown kid, so unauthenticated callers could make us hammer the IdP
--   * rejected-token logging is sampled (a flood of bad tokens must not flood logs)
local cjson   = require("cjson.safe")
local b64     = require("ngx.base64")
local openidc = require("resty.openidc")
local http     = require("resty.http")
local util      = require("gateway.util")
local forwarded = require("gateway.forwarded")
local cors    = require("gateway.http.cors")
local metrics = require("gateway.metrics")

local _M = {}

local cfg
local wanted_audiences = {}

-- Sent on every back-channel request to Keycloak (token, discovery, JWKS,
-- introspection) when KEYCLOAK_USER_AGENT is set. A WAF in front of the IdP
-- may reject the default lua-resty-http User-Agent with an HTML page, which
-- surfaces as "JSON decoding failed" on the token exchange.
local function backchannel_request(req)
  req.headers = req.headers or {}
  if cfg.keycloak_user_agent and not req.headers["User-Agent"] then
    req.headers["User-Agent"] = cfg.keycloak_user_agent
  end
  return req
end

function _M.configure(c)
  cfg = c
  -- Keep the historical discovery-based bearer verification unless a public
  -- issuer is configured. With a public KC_HOSTNAME the internal discovery
  -- document advertises public endpoints, so point jwt_verify at the internal
  -- JWKS directly in that case.
  if c.public_issuer then
    cfg.jwt_discovery = { issuer = c.public_issuer, jwks_uri = c.jwks_uri }
  else
    cfg.jwt_discovery = c.discovery_url
  end
  wanted_audiences = {}
  for _, a in ipairs(c.audiences) do wanted_audiences[a] = true end
end

---------------------------------------------------------------------------
-- helpers
---------------------------------------------------------------------------

-- openidc.jwt_verify() checks signature and exp/nbf but NOT audience or
-- issuer (opts.audience is not read by lua-resty-openidc), so do it here.
-- Accepts a token whose `aud` contains a wanted value, or whose `azp`
-- (authorized party, set by Keycloak to the requesting client) matches.
local function audience_ok(claims)
  local aud = claims.aud
  if type(aud) == "string" then
    if wanted_audiences[aud] then return true end
  elseif type(aud) == "table" then
    for _, a in ipairs(aud) do
      if wanted_audiences[a] then return true end
    end
  end
  return type(claims.azp) == "string" and wanted_audiences[claims.azp] == true
end

local SAFE_METHODS = { GET = true, HEAD = true, OPTIONS = true }

-- CSRF guard for credentials that browsers attach automatically (cookies):
-- a state-changing request must prove its origin. Fail closed: a cookie request
-- without Origin/Referer is refused (non-browser clients should send a bearer
-- token). Same-origin and the configured CORS allow-list are accepted.
local function same_origin(origin)
  local scheme, host = origin:match("^(https?)://([^/]+)")
  if not scheme then return false end
  local public = forwarded.canonical_host()
  if not public then return false end
  local function normalize(authority, proto)
    authority = authority:lower()
    if proto == "https" then
      authority = authority:gsub(":443$", "")
    else
      authority = authority:gsub(":80$", "")
    end
    return authority
  end
  return scheme == forwarded.current().scheme
     and normalize(host, scheme) == normalize(public, forwarded.current().scheme)
end

local function csrf_blocked()
  if SAFE_METHODS[ngx.req.get_method()] then return false end
  local origin = ngx.var.http_origin
  if not origin then
    local referer = ngx.var.http_referer
    origin = referer and referer:match("^https?://[^/]+") or nil
  end
  if not origin then return true end
  return not (same_origin(origin) or cors.origin_allowed(origin))
end

local CSRF_DENIAL = { 403, "forbidden", "cross-site request blocked" }

local MAX_TOKEN_LEN = 8192

-- decoded JSON of the n-th dot-separated JWT segment (1 = header, 2 = payload)
local function jwt_json(token, index)
  local i, part = 0, nil
  for p in token:gmatch("[^.]+") do
    i = i + 1
    if i == index then part = p; break end
  end
  local raw = part and b64.decode_base64url(part)
  return raw and cjson.decode(raw) or nil
end

local REFRESH_BUDGET, REFRESH_WINDOW = 5, 30   -- unknown-kid JWKS refreshes per window

-- Returns allowed, kid-cache-key, already-known
local function kid_allowed(token)
  local hdr = jwt_json(token, 1)
  if type(hdr) ~= "table" then return false end
  local kid = type(hdr.kid) == "string" and hdr.kid or "(none)"
  if #kid > 200 then return false end
  local key = "kid:" .. kid
  local dict = ngx.shared.gw_state
  if dict:get(key) then return true, key, true end
  local n = dict:incr("jwks_refresh", 1, 0, REFRESH_WINDOW)
  local allowed = n ~= nil and n <= REFRESH_BUDGET
  if allowed then metrics.incr("jwks_refreshes") end
  return allowed, key, false
end

local function log_reject(source, err)
  local msg = "rejected " .. source .. " token: " .. tostring(err)
  if ngx.shared.gw_state:add("reject_log", true, 5) then
    ngx.log(ngx.WARN, msg, " (further rejections are logged at info level for 5s)")
  else
    ngx.log(ngx.INFO, msg)
  end
end

-- claims checks that lua-resty-openidc does not do for bearer tokens
local function claim_error(claims)
  if not claims.exp then return "token has no exp claim" end
  local expected_issuer = cfg.public_issuer or cfg.issuer
  if expected_issuer and claims.iss ~= expected_issuer then
    return "token issuer does not match the configured issuer"
  end
  if type(claims.typ) ~= "string" or claims.typ:lower() ~= "bearer" then
    return "token type is not an access token"
  end
  if type(claims.sub) ~= "string" or claims.sub == "" then
    return "token has no subject"
  end
  -- role names end up in the comma-separated X-Roles header; a comma would
  -- create a second role in any upstream that splits the value.
  local function roles_ok(container)
    if type(container) ~= "table" then return true end
    local roles = container.roles
    if type(roles) ~= "table" then return true end
    for _, role in ipairs(roles) do
      if type(role) == "string" and role:find(",", 1, true) then return false end
    end
    return true
  end
  if not roles_ok(claims.realm_access) then return "role name contains a comma" end
  if type(claims.resource_access) == "table" then
    for _, client in pairs(claims.resource_access) do
      if type(client) == "table" and not roles_ok(client) then
        return "role name contains a comma"
      end
    end
  end
  if not audience_ok(claims) then
    return "token audience not accepted (aud/azp do not match JWT_AUDIENCE)"
  end
end

-- header values built from claims: strings/numbers only, no control characters
local function clean(v)
  if type(v) == "number" then v = tostring(v) end
  if type(v) ~= "string" then return "" end
  return (v:gsub("%c", ""):sub(1, 512))
end

local function build_identity(claims, access_token, via)
  -- Keycloak puts roles in the access token; an OIDC session's id_token usually
  -- lacks them, so fall back to the (session-protected) access token.
  local ra, rs = claims.realm_access, claims.resource_access
  if type(ra) ~= "table" and type(rs) ~= "table" and access_token then
    local at = jwt_json(access_token, 2)
    if at then ra, rs = at.realm_access, at.resource_access end
  end

  local roles, seen = {}, {}
  local function add(list)
    if type(list) ~= "table" then return end
    for _, r in ipairs(list) do
      if type(r) == "string" and not r:find(",", 1, true) and not seen[r] then
        seen[r] = true; roles[#roles + 1] = r
      end
    end
  end
  if type(ra) == "table" then add(ra.roles) end                       -- realm roles
  if type(rs) == "table" and type(rs[cfg.client_id]) == "table" then  -- this client's roles
    add(rs[cfg.client_id].roles)
  end

  return { sub = claims.sub, iss = claims.iss, email = claims.email, roles = table.concat(roles, ","),
           role_list = roles, via = via, exp = tonumber(claims.exp) or 0 }
end

function _M.forward_identity(identity)
  ngx.req.set_header("X-User", clean(identity.sub))
  ngx.req.set_header("X-Email", clean(identity.email))
  ngx.req.set_header("X-Roles", clean(identity.roles))
end

function _M.observe(identity)
  if not identity then return end
  ngx.var.gw_sub = clean(identity.sub)
  ngx.var.gw_via = clean(identity.via)
end

-- Optional per-route authorization (route.roles / route.write_roles):
-- the user needs ANY of the listed roles; write_roles applies to non-safe methods.
function _M.authorize(route, identity)
  local needed = route.roles
  if route.write_roles and not SAFE_METHODS[ngx.req.get_method()] then
    needed = route.write_roles
  end
  if not needed then return nil end
  local have = {}
  for _, r in ipairs(identity.role_list) do have[r] = true end
  for _, r in ipairs(needed) do
    if have[r] then return nil end
  end
  return { 403, "forbidden", "insufficient role" }
end

local function cookie_value(name)
  -- nginx's $cookie_<name> lookup is case-insensitive, which would let an
  -- `Auth_Token` cookie authenticate us. Parse the header exactly instead.
  local header = ngx.var.http_cookie
  if not header then return nil end
  for pair in header:gmatch("[^;]+") do
    local key, value = pair:match("^%s*([^=%s]+)%s*=%s*(.-)%s*$")
    if key == name and value ~= "" then return value end
  end
end

local function extract_token()
  local h = ngx.var.http_authorization
  if h then
    local scheme, token = h:match("^(%S+)%s+(.+)$")
    if scheme and scheme:lower() == "bearer" then
      return token, "header"
    end
    return nil, "header", "expected a Bearer token"
  end
  local c = cookie_value("auth_token")
  if c then return c, "cookie" end
end

---------------------------------------------------------------------------
-- OIDC login (authorization code + PKCE) with an encrypted cookie session
---------------------------------------------------------------------------

local function login_opts(route)
  -- Split browser-facing and back-channel endpoints. The browser must be sent
  -- to a publicly reachable Keycloak URL; token and JWKS requests stay on the
  -- internal issuer so they work without public DNS from the gateway.
  local discovery = {
    issuer                 = cfg.public_issuer or cfg.issuer,
    authorization_endpoint = cfg.public_authorization_endpoint
                             or (cfg.issuer .. "/protocol/openid-connect/auth"),
    token_endpoint         = cfg.issuer .. "/protocol/openid-connect/token",
    jwks_uri               = cfg.jwks_uri,
  }
  if cfg.public_end_session_endpoint then
    discovery.end_session_endpoint = cfg.public_end_session_endpoint
  end
  local redirect_uri = forwarded.url(route.callback)
  if not redirect_uri then
    return nil, "Host header is not an allowed public authority"
  end
  return {
    discovery                  = discovery,
    client_id                  = cfg.client_id,
    client_secret              = cfg.client_secret,   -- nil for public clients
    -- absolute public URL, so a TLS edge's X-Forwarded-Proto/Host is honoured
    -- (the gateway itself sees plain HTTP on 8080 behind such an edge)
    redirect_uri               = redirect_uri,
    -- the edge strips the public base path before the gateway, so the local
    -- callback path differs from the public redirect_uri path
    local_redirect_uri_path    = route.callback,
    logout_path                = route.logout,
    scope                      = "openid email profile",
    -- keep the session cookie small (it travels on every request): the gateway
    -- only needs the id_token claims and, for roles, the access token
    -- (SESSION_KEEP_ACCESS_TOKEN=false roughly halves the cookie; roles are then only
    -- available if your id_token carries them, which Keycloak's does not by default)
    session_contents           = { id_token = true, access_token = cfg.session_access_token },
    use_pkce                   = true,
    -- applied to every token/discovery/JWKS request made by lua-resty-openidc
    http_request_decorator     = backchannel_request,
    -- lua-resty-openidc 1.9.3 has no "none" method; client_secret_post with an
    -- absent secret is the public-client (no client authentication) form, and
    -- keeps the client_id in the body for Keycloak.
    token_endpoint_auth_method = "client_secret_post",
  }
end

-- lua-resty-session 4.x takes FLAT option names (cookie_name, cookie_path...);
-- the 3.x style nested `cookie = {...}` / `name = ...` is silently ignored.
local function session_opts(route)
  return {
    secret           = cfg.session_secret,
    cookie_name      = route.name .. "_oidc",
    cookie_path      = forwarded.public_path(route.prefix == "" and "/" or route.prefix),
    cookie_secure    = cfg.cookie_secure,
    cookie_http_only = true,
    cookie_same_site = "Lax",
  }
end

local function return_target()
  -- Only a same-origin absolute path is returned after login; never bounce to
  -- an absolute or protocol-relative URL supplied in the request target.
  local target = ngx.var.uri or "/"
  if target == "" or target:sub(1, 1) ~= "/" or target:sub(1, 2) == "//"
      or target:find("\\", 1, true) or target:find("%c") then
    return forwarded.public_path("/")
  end
  local args = ngx.var.args
  if args and args ~= "" then target = target .. "?" .. args end
  return forwarded.public_path(target)
end

local function session_login(route)
  -- nil  -> redirect to the login page; "deny" -> return an error instead.
  -- (the callback path is handled before this is reached)
  local unauth_action = nil
  if not util.is_browser_navigation() then unauth_action = "deny" end

  local opts, host_err = login_opts(route)
  if not opts then
    return nil, { 400, "invalid_host", cfg.auth_debug and host_err or nil }
  end
  local res, err = openidc.authenticate(opts, return_target(), unauth_action, session_opts(route))
  if err or not res then
    return nil, { 401, "unauthorized", cfg.auth_debug and err or nil }
  end
  if csrf_blocked() then return nil, CSRF_DENIAL end
  return build_identity(res.id_token or {}, res.access_token, "session")
end

-- Requests to <prefix>/callback: finish the login. On success openidc redirects
-- to the page the user originally asked for, so returning means failure.
function _M.callback(route)
  local opts, host_err = login_opts(route)
  if not opts then
    return { 400, "invalid_host", cfg.auth_debug and host_err or nil }
  end
  local _, err = openidc.authenticate(opts, nil, nil, session_opts(route))
  ngx.log(ngx.WARN, "login failed on ", route.name, ": ", tostring(err))
  metrics.incr("auth_failures")
  return { 401, "login_failed", cfg.auth_debug and err or nil }
end

-- Requests to <prefix>/logout: drop the gateway session and, when configured,
-- redirect to the IdP end-session endpoint. Returning means the flow failed.
function _M.logout(route)
  local opts, host_err = login_opts(route)
  if not opts then
    return { 400, "invalid_host", cfg.auth_debug and host_err or nil }
  end
  local _, err = openidc.authenticate(opts, nil, nil, session_opts(route))
  ngx.log(ngx.WARN, "logout failed on ", route.name, ": ", tostring(err))
  return { 500, "logout_failed", cfg.auth_debug and err or nil }
end

---------------------------------------------------------------------------
-- Optional Keycloak token introspection, cached in lua_shared_dict.
--
-- Local JWKS verification cannot see a user being disabled or a token being
-- revoked, so an already-issued access token stays valid until `exp`. When
-- TOKEN_INTROSPECTION is enabled, each verified token is checked against
-- Keycloak's introspection endpoint at most once per TTL (default 10s) and the
-- result is cached. A disabled/revoked token is then refused within one TTL.
-- The check fails open by default so a Keycloak outage never blocks legitimate
-- traffic; set TOKEN_INTROSPECTION_FAIL_CLOSED=true to fail closed instead.
---------------------------------------------------------------------------

-- Stable cache key per access token without hashing the whole JWT. Keycloak
-- access tokens carry `jti`; fall back to iat + azp for tokens that do not.
local function introspection_key(claims)
  local sub = type(claims.sub) == "string" and claims.sub or ""
  if type(claims.jti) == "string" and claims.jti ~= "" then
    return "tok:" .. sub .. ":" .. claims.jti
  end
  local iat = tonumber(claims.iat) or 0
  local azp = type(claims.azp) == "string" and claims.azp or ""
  return "tok:" .. sub .. ":" .. iat .. ":" .. azp
end

local function introspection_ttl(claims)
  local now = ngx.time()
  local remaining = (tonumber(claims.exp) or now) - now
  if remaining < 1 then remaining = 1 end
  local ttl = cfg.introspection_ttl or 10
  if remaining < ttl then return remaining end
  return ttl
end

local function introspection_basic()
  if cfg.introspection_basic then return cfg.introspection_basic end
  cfg.introspection_basic = ngx.encode_base64(
    (cfg.introspection_client_id or "") .. ":" .. (cfg.introspection_client_secret or ""))
  return cfg.introspection_basic
end

-- Returns: active (boolean) | nil, kind ("outage"|"config"|nil), err
local function introspection_active(token)
  -- Split the per-call budget across connect/send/read so a hung IdP cannot
  -- multiply the configured timeout on the request path.
  local budget = cfg.introspection_timeout_ms or 500
  local connect = math.max(50, math.min(200, math.floor(budget / 2)))
  local phase = math.max(50, math.floor((budget - connect) / 2))
  local httpc = http.new()
  httpc:set_timeouts(connect, phase, phase)
  local res, err = httpc:request_uri(cfg.introspection_endpoint, {
    method = "POST",
    body = "token=" .. ngx.escape_uri(token) .. "&token_type_hint=access_token",
    headers = {
      ["Content-Type"] = "application/x-www-form-urlencoded",
      ["Authorization"] = "Basic " .. introspection_basic(),
      ["Accept"] = "application/json",
      ["User-Agent"] = cfg.keycloak_user_agent,
    },
    ssl_verify = true,
  })
  if not res then
    local lowered = type(err) == "string" and err:lower() or ""
    local kind = "outage"
    if lowered:find("certificate", 1, true) or lowered:find("handshake", 1, true)
        or lowered:find("ssl", 1, true) then
      kind = "config"
    end
    return nil, kind, err
  end
  if res.status == 400 or res.status == 401 or res.status == 403 or res.status == 404 then
    return nil, "config", "introspection HTTP " .. tostring(res.status)
  end
  if res.status ~= 200 then
    return nil, "outage", "introspection HTTP " .. tostring(res.status)
  end
  local decoded = cjson.decode(res.body or "")
  if type(decoded) ~= "table" then
    return nil, "config", "invalid introspection response"
  end
  return decoded.active == true, nil, nil
end

-- Returns nil when the token may proceed, or a denial table.
local function introspect_token(token, claims)
  if not cfg.token_introspection then return nil end
  local dict = ngx.shared.introspection
  if not dict then return nil end

  local key = introspection_key(claims)
  local cached = dict:get(key)
  if cached == "1" then return nil end
  if cached == "0" then
    metrics.incr("introspection_denied")
    return { 401, "token_inactive",
             "access token is not active (disabled or revoked)" }
  end

  -- A persistent configuration/authorization failure must not silently disable
  -- revocation; it fails closed even in the default fail-open mode.
  if dict:get("misconfigured") then
    return { 503, "introspection_unavailable",
             "token introspection is misconfigured" }
  end
  -- Do not hammer an unavailable IdP on every request.
  if dict:get("down") then
    if cfg.introspection_fail_closed then
      return { 503, "introspection_unavailable",
               "token introspection is unavailable" }
    end
    return nil
  end

  -- Single-flight: one request refreshes a token; concurrent misses pass through
  -- instead of each calling the IdP.
  if not dict:add(key .. ":lock", true, 2) then
    return nil
  end

  local active, kind, err = introspection_active(token)
  if active == nil then
    if kind == "config" then
      dict:set("misconfigured", true, 5)
      metrics.incr("introspection_config_errors")
      ngx.log(ngx.ERR, "token introspection misconfigured (failing closed): ",
              tostring(err))
      return { 503, "introspection_unavailable",
               "token introspection is misconfigured" }
    end
    dict:set("down", true, 5)
    metrics.incr("introspection_errors")
    ngx.log(ngx.WARN, "token introspection unavailable: ", tostring(err))
    if cfg.introspection_fail_closed then
      return { 503, "introspection_unavailable",
               "token introspection is unavailable" }
    end
    return nil
  end

  local stored, store_err = dict:set(key, active and "1" or "0", introspection_ttl(claims))
  if not stored then
    metrics.incr("introspection_cache_write_failed")
    ngx.log(ngx.WARN, "token introspection cache write failed: ", tostring(store_err))
  end
  if not active then
    metrics.incr("introspection_denied")
    return { 401, "token_inactive",
             "access token is not active (disabled or revoked)" }
  end
  return nil
end

-- entry point
---------------------------------------------------------------------------

function _M.authenticate(route)
  local token, source, problem = extract_token()
  if problem then
    return nil, { 401, "invalid_request", problem }
  end

  if token then
    local claims, err, kid_key, known

    if #token > MAX_TOKEN_LEN then
      err = "token too large"
    else
      local allowed
      allowed, kid_key, known = kid_allowed(token)
      if not allowed then
        err = "unknown signing key"
      else
        claims, err = openidc.jwt_verify(token, {
          discovery = cfg.jwt_discovery,
          iat_slack = cfg.leeway,
          http_request_decorator = backchannel_request,
        })
        -- jwt_verify can return claims AND an error (e.g. "JWT expired"): check err first
        if not err and claims then err = claim_error(claims) end
      end
    end

    if not err and claims then
      if not known then ngx.shared.gw_state:set(kid_key, true, 3600) end
      local denial = introspect_token(token, claims)
      if denial then
        log_reject(source, denial[2])
        metrics.incr("auth_failures")
        return nil, denial
      end
      if source == "cookie" then
        if csrf_blocked() then return nil, CSRF_DENIAL end
        -- expose the (now verified) token to the upstream as a normal bearer
        ngx.req.set_header("Authorization", "Bearer " .. token)
      end
      return build_identity(claims, token, "jwt-" .. source)
    end

    log_reject(source, err)
    if source == "header" or not route.login then
      return nil, { 401, "invalid_token", cfg.auth_debug and tostring(err) or nil }
    end
    -- stale cookie on a login route: fall through to interactive login
  end

  if route.login then
    return session_login(route)
  end
  return nil, { 401, "unauthorized" }
end

return _M
