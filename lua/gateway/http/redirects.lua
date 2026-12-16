-- Redirect rewriting for routes that strip their prefix (`strip_prefix = true`).
--
-- The app serves its own root but is published under the route prefix, so an
-- upstream 3xx must not send the browser outside the public prefix
-- (Apache's ProxyPassReverse behaviour):
--   * a local path /login                 -> /<prefix>/login
--   * an absolute URL on the request host
--     or on the route's upstream host      -> /<prefix>/<path>
--   * any other absolute URL (Keycloak, an
--     OAuth provider, a CDN, ...)          -> unchanged
-- The prefix is applied once: a path already under the prefix boundary keeps
-- it. Query strings (and fragments) are preserved.
local _M = {}

-- Normalized host from "host[:port]" / "[v6]:port" (ports are ignored when
-- comparing, userinfo is dropped). nil for an empty authority.
local function split_host(authority)
  if type(authority) ~= "string" then return nil end
  local hostport = authority:match("^[^@]*@(.+)$") or authority
  if hostport == "" then return nil end
  if hostport:sub(1, 1) == "[" then
    local host = hostport:match("^(%[[^%]]*%])")
    return (host or hostport):lower()
  end
  local host = hostport:match("^([^:]+)")
  return (host or hostport):lower()
end

local function host_from_url(url)
  if type(url) ~= "string" then return nil end
  return split_host(url:match("^%a[%w+.-]*://([^/?#]+)"))
end

local function under_prefix(path, prefix)
  return path == prefix or path:sub(1, #prefix + 1) == prefix .. "/"
end

-- Returns the possibly rewritten Location. Only 3xx responses with a string
-- Location on a `strip_prefix` route are considered; everything else is
-- returned unchanged. `public_prefix` is the browser-facing prefix (base path
-- plus route prefix) when the gateway is mounted under an external path.
function _M.rewrite(location, route, request_host, status, public_prefix)
  if type(location) ~= "string" or location == "" then return location end
  if type(status) ~= "number" or status < 300 or status >= 400 then return location end
  if not route or not route.strip_prefix then return location end
  local prefix = public_prefix
  if prefix == nil or prefix == "" then prefix = route.prefix or "" end
  if prefix == "" then return location end

  local authority, rest, absolute
  local _, after_scheme = location:match("^(%a[%w+.-]*://)(.*)$")
  if after_scheme then
    absolute = true
    authority, rest = after_scheme:match("^([^/?#]*)(.*)$")
  elseif location:sub(1, 2) == "//" then
    absolute = true
    authority, rest = location:sub(3):match("^([^/?#]*)(.*)$")
  else
    -- a relative reference without a leading "/" is relative to the current
    -- path and already stays under the prefix
    if location:sub(1, 1) ~= "/" then return location end
    rest = location
  end

  local path, suffix = rest:match("^([^?#]*)(.*)$")

  if absolute then
    local location_host = split_host(authority)
    local request = split_host(request_host)
    -- route.upstream may have been rewritten to an /etc/hosts address; the
    -- original name kept in *_name must still count as the same host.
    local upstream_hosts = {
      route.upstream_name,
      route.ws_upstream_name,
      host_from_url(route.upstream),
      host_from_url(route.ws_upstream),
    }
    local same_host = false
    if location_host ~= nil then
      if request ~= nil and location_host == request then
        same_host = true
      else
        for _, host in ipairs(upstream_hosts) do
          if type(host) == "string" and location_host == host:lower() then
            same_host = true
            break
          end
        end
      end
    end
    if not same_host then return location end
  end

  if under_prefix(path, prefix) then
    -- already public; drop the upstream host so the browser stays on ours
    return path .. suffix
  end
  if path == "" then path = "/" end
  return prefix .. path .. suffix
end

return _M
