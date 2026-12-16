-- Route table: loading, validation and prefix matching. Shared by every
-- transport; operators supply the actual table. `.lua` files return a table;
-- `.json` files are an array of route objects with `${NAME}` interpolation
-- from the nginx environment.
local _M = {}

local routes = {}

local function interpolate(value, env, where)
  if type(value) == "string" then
    local missing
    local out = value:gsub("%${([A-Za-z_][A-Za-z0-9_]*)}", function(name)
      local v = env(name)
      if v == nil or v == "" then
        missing = name
        return ""
      end
      return v
    end)
    if missing then
      error(where .. ": environment variable " .. missing .. " is not set")
    end
    return out
  end
  if type(value) == "table" then
    for key, item in pairs(value) do
      value[key] = interpolate(item, env, where .. "." .. tostring(key))
    end
  end
  return value
end

local function load_json(path)
  local cjson = require("cjson.safe")
  local file, open_err = io.open(path, "rb")
  if not file then error("cannot read routes file: " .. path .. ": " .. tostring(open_err)) end
  local body, read_err = file:read("*a")
  file:close()
  if not body then error("cannot read routes file: " .. path .. ": " .. tostring(read_err)) end
  local first = body:gsub("^%s+", ""):sub(1, 1)
  if first ~= "[" then error(path .. " must contain a JSON array of routes") end

  local raw, decode_err = cjson.decode(body)
  if decode_err then error(path .. ": invalid JSON: " .. tostring(decode_err)) end
  if type(raw) ~= "table" then error(path .. " must contain a JSON array of routes") end

  return interpolate(raw, os.getenv, path)
end

local function load_lua(path)
  local chunk, err = loadfile(path)
  if not chunk then error("cannot load routes file: " .. tostring(err)) end
  local raw = chunk()
  if type(raw) ~= "table" then error(path .. " must return a table of routes") end
  return raw
end

local function normalize(raw, path)
  local out = {}
  for i, r in ipairs(raw) do
    local where = "route #" .. i .. (r.name and (" (" .. tostring(r.name) .. ")") or "")
    assert(type(r.name) == "string" and r.name:match("^[%w_%-]+$"), where .. ": 'name' must match [%w_-]+")
    assert(type(r.prefix) == "string" and r.prefix:sub(1, 1) == "/", where .. ": 'prefix' must start with /")
    r.prefix   = (r.prefix:gsub("/+$", ""))       -- "/assets/" -> "/assets", "/" -> ""
    r.login    = r.login and true or false
    r.callback = r.callback or (r.prefix .. "/callback")
    r.logout   = r.logout or (r.prefix .. "/logout")

    for _, field in ipairs({ "roles", "write_roles" }) do
      local list = r[field]
      if list ~= nil then
        assert(type(list) == "table" and #list > 0, where .. ": '" .. field .. "' must be a non-empty list of role names")
        for _, role in ipairs(list) do assert(type(role) == "string" and role ~= "", where .. ": '" .. field .. "' entries must be strings") end
      end
    end
    if r.strip_prefix ~= nil then
      assert(type(r.strip_prefix) == "boolean", where .. ": 'strip_prefix' must be a boolean")
      assert(not r.s3, where .. ": 'strip_prefix' is not valid on an s3 route")
    end
    if r.app_subpath ~= nil then
      assert(type(r.app_subpath) == "boolean", where .. ": 'app_subpath' must be a boolean")
      assert(not r.s3, where .. ": 'app_subpath' is not valid on an s3 route")
      if r.app_subpath then r.strip_prefix = true end
    end

    local has_upstream, has_ws = r.upstream ~= nil, r.ws_upstream ~= nil
    assert(r.profile == nil or r.profile == "default" or r.profile == "stream"
           or r.profile == "bulk",
           where .. ": 'profile' must be 'default', 'stream' or 'bulk'")
    if r.tunnel ~= nil then
      assert(type(r.tunnel) == "boolean", where .. ": 'tunnel' must be a boolean")
      assert(not r.s3, where .. ": 'tunnel' is not valid on an s3 route")
      assert(has_ws, where .. ": 'tunnel' requires 'ws_upstream'")
    end
    if r.service_role == "off" or r.service_role == "none" then
      -- JSON routes can interpolate ${TUNNEL_SERVICE_ROLE}; `off` disables the
      -- per-service check for a temporary legacy rollback, same as routes.lua.
      r.service_role = nil
    end
    if r.service_role ~= nil then
      -- Per-service authorization for a tunnel route: the first path
      -- segment after the prefix is substituted into the role pattern, so
      -- service A and service B can require different roles.
      assert(type(r.service_role) == "string",
             where .. ": 'service_role' must be a string")
      assert(has_ws or r.profile == "stream",
             where .. ": 'service_role' is only valid on a ws/stream route")
      assert(not r.s3, where .. ": 'service_role' is not valid on an s3 route")
      local _, placeholders = r.service_role:gsub("%%s", "")
      assert(placeholders == 1,
             where .. ": 'service_role' must contain exactly one '%s' placeholder")
      assert(not r.service_role:gsub("%%s", ""):find("%%", 1, true),
             where .. ": 'service_role' may contain only the '%s' placeholder")
      assert(r.service_role:match("^[A-Za-z0-9._:%-]*%%s[A-Za-z0-9._:%-]*$"),
             where .. ": 'service_role' must look like svc-%s-tunnel (role characters around '%s')")
    end
    assert(has_upstream or has_ws or r.s3 ~= nil,
           where .. ": set 'upstream', 'ws_upstream' or 's3'")
    assert(r.s3 == nil or not (has_upstream or has_ws or r.profile),
           where .. ": 's3' cannot be combined with 'upstream', 'ws_upstream' or 'profile'")
    -- bulk buffers responses, so it needs a plain HTTP upstream; a ws-only
    -- route (no `upstream`) cannot select it
    assert(r.profile ~= "bulk" or has_upstream,
           where .. ": 'bulk' profile requires 'upstream'")
    if r.allow_all_authenticated ~= nil then
      assert(type(r.allow_all_authenticated) == "boolean",
             where .. ": 'allow_all_authenticated' must be a boolean")
    end
    -- Optional per-route authenticated request rate. `rate_limit_rps`
    -- overrides the global ACCOUNT_RATE_LIMIT_RPS for this route; 0 disables
    -- the per-account bucket (the IP limiter still applies). The existing
    -- limiter is a 1-second fixed window, so `rate_limit_burst` is the fixed
    -- capacity for that window, not a smooth token-bucket size.
    if r.rate_limit_rps ~= nil then
      assert(type(r.rate_limit_rps) == "number" and r.rate_limit_rps % 1 == 0
             and r.rate_limit_rps >= 0,
             where .. ": 'rate_limit_rps' must be a non-negative integer")
    end
    if r.rate_limit_burst ~= nil then
      assert(type(r.rate_limit_burst) == "number" and r.rate_limit_burst % 1 == 0
             and r.rate_limit_burst >= 1,
             where .. ": 'rate_limit_burst' must be an integer >= 1")
      assert(r.rate_limit_rps ~= nil,
             where .. ": rate_limit_burst requires rate_limit_rps")
      assert(r.rate_limit_rps ~= 0,
             where .. ": 'rate_limit_burst' must be absent when 'rate_limit_rps' is 0")
      assert(r.rate_limit_burst >= r.rate_limit_rps,
             where .. ": 'rate_limit_burst' must be >= 'rate_limit_rps'")
    end
    if has_upstream then
      assert(r.upstream:match("^https?://[^/]+$"), where .. ": 'upstream' must look like http://host:port (no path)")
    end
    if has_ws then
      assert(r.ws_upstream:match("^https?://[^/]+$"),
             where .. ": 'ws_upstream' must look like http://host:port (no path)")
      -- fail closed for the new database-facing transport:
      -- a websocket route must name its roles or opt out explicitly
      assert(r.roles ~= nil or r.allow_all_authenticated == true,
             where .. ": a websocket route must declare 'roles' or 'allow_all_authenticated = true'")
      assert(not r.s3, where .. ": 'ws_upstream' cannot be combined with 's3'")
    end
    if has_upstream and not (r.roles or r.write_roles or r.allow_all_authenticated) then
      ngx.log(ngx.WARN, where, ": no 'roles'/'write_roles' and no 'allow_all_authenticated': ",
              "EVERY authenticated user can reach this route")
    end
    if r.s3 then
      local s = r.s3
      assert(type(s.endpoint) == "string" and s.endpoint:match("^https?://[^/]+"), where .. ": s3.endpoint must start with http(s)://")
      assert(s.bucket and s.bucket ~= "", where .. ": s3.bucket is required")
      s.endpoint = s.endpoint:match("^(https?://[^/]+)")
      -- Host header and SigV4 authority: keep a non-default port (and IPv6
      -- brackets) so the signed Host matches the request.
      s.host     = s.endpoint:match("//([^/]+)")
      s.region   = s.region or "us-east-1"
      if s.presigned ~= nil then
        assert(type(s.presigned) == "boolean",
               where .. ": s3.presigned must be a boolean")
      end
      if s.presigned_passthrough ~= nil then
        assert(type(s.presigned_passthrough) == "boolean",
               where .. ": s3.presigned_passthrough must be a boolean")
      end
      assert(not s.presigned_passthrough or s.presigned,
             where .. ": s3.presigned_passthrough requires s3.presigned = true")
      if s.presigned then
        assert(not s.virtual_host,
               where .. ": presigned URLs require path-style addressing")
        ngx.log(ngx.WARN, where, ": s3.presigned=true lets a valid MinIO ",
                "presigned URL bypass gateway authentication")
      end
      if s.virtual_host ~= nil then
        assert(type(s.virtual_host) == "boolean",
               where .. ": s3.virtual_host must be a boolean")
      end
      if s.virtual_host then
        assert(#s.bucket >= 3 and #s.bucket <= 63 and
               s.bucket:match("^[a-z0-9][a-z0-9%.%-]*[a-z0-9]$"),
               where .. ": virtual-hosted S3 needs a DNS-compatible bucket name")
        local endpoint_name = s.host:match("^([^:]+)")
        assert(endpoint_name and not endpoint_name:match("^%d+%.%d+%.%d+%.%d+"),
               where .. ": virtual-hosted S3 needs a DNS endpoint host, not an IP")
        assert(s.host:sub(1, 1) ~= "[",
               where .. ": virtual-hosted S3 does not support an IPv6 endpoint")
      end
      if s.signing then
        assert(s.access_key and s.secret_key, where .. ": s3 signing needs access_key and secret_key")
        -- The gateway signs with its own credentials, so an
        -- unguarded signing route gives every authenticated user the bucket.
        -- It must name roles or opt out explicitly.
        assert(r.roles ~= nil or r.allow_all_authenticated == true,
               where .. ": a signing s3 route must declare 'roles' or 'allow_all_authenticated = true'")
        -- roles alone gate every method; a signing route that omits
        -- write_roles would sign PUT/DELETE for users meant to read only.
        assert(r.allow_all_authenticated == true or r.write_roles ~= nil,
               where .. ": a signing s3 route must declare 'write_roles' (or allow_all_authenticated = true)")
      elseif not (r.roles or r.write_roles or r.allow_all_authenticated) then
        ngx.log(ngx.WARN, where, ": no 'roles'/'write_roles' and no 'allow_all_authenticated': ",
                "EVERY authenticated user can reach this bucket")
      end
    end
    out[#out + 1] = r
  end
  return out
end

local function load(path)
  local raw
  if path:match("%.json$") then
    raw = load_json(path)
  else
    raw = load_lua(path)
  end
  return normalize(raw, path)
end

function _M.load(path)
  routes = load(path)
  -- nginx's resolver does not read /etc/hosts; resolve those names once so
  -- routes can use host.docker.internal and other hosts-file entries.
  local hosts = require("gateway.hosts")
  local map = hosts.load()
  for _, r in ipairs(routes) do hosts.apply(r, map) end
end

function _M.all()
  return routes
end

-- longest path-segment prefix wins; "/blazegraph" matches /blazegraph and
-- /blazegraph/..., but not /blazegraphX
function _M.match(uri)
  local best
  for _, r in ipairs(routes) do
    local p = r.prefix
    if uri == p or uri:sub(1, #p + 1) == p .. "/" then
      if not best or #p > #best.prefix then best = r end
    end
  end
  return best
end

return _M
