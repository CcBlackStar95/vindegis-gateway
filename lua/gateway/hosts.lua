-- /etc/hosts resolution for route upstreams.
--
-- `proxy_pass $upstream` is resolved by nginx's own resolver, which does not
-- read /etc/hosts: an entry such as Docker's extra_hosts
-- `host.docker.internal:host-gateway` is invisible to it even though getent,
-- wget and every other process in the container resolve it. Routes are loaded
-- once per start/reload, so a host that has a hosts entry is replaced by its
-- address and the original name is kept for proxy_ssl_name (SNI/certificate
-- verification keep using the name).

local _M = {}

local MAX_BYTES = 1024 * 1024

local function is_ipv6(ip)
  return ip:find(":", 1, true) ~= nil
end

-- Split "scheme://host[:port]" into scheme, host (no brackets) and port
-- (including the leading ":" or ""). Upstream URLs are validated to have no
-- path, so this is enough.
local function split_url(url)
  local scheme, authority = url:match("^(https?)://([^/]+)$")
  if not scheme then return nil end
  local host, port
  if authority:sub(1, 1) == "[" then
    host, port = authority:match("^%[([^%]]+)%](:%d+)$")
    if not host then host, port = authority:match("^%[([^%]]+)%]$"), "" end
  else
    host, port = authority:match("^([^:]+)(:%d+)$")
    if not host then host, port = authority, "" end
  end
  if not host then return nil end
  return scheme, host, port
end

function _M.load(path)
  path = path or "/etc/hosts"
  local file = io.open(path, "rb")
  if not file then return {} end
  local body = file:read(MAX_BYTES) or ""
  file:close()

  local map = {}
  for line in body:gmatch("[^\r\n]+") do
    line = line:gsub("#.*$", "")
    local ip, names = line:match("^%s*(%S+)%s+(.+)$")
    if ip and (ip:match("^%d+%.%d+%.%d+%.%d+$") or is_ipv6(ip)) then
      for name in names:gmatch("%S+") do
        name = name:lower()
        -- prefer an IPv4 answer when a name has both families; container
        -- networks often have no working IPv6 egress
        local found = map[name]
        if not found or (is_ipv6(found) and not is_ipv6(ip)) then
          map[name] = ip
        end
      end
    end
  end
  return map
end

local function rewrite(url, map)
  local scheme, host, port = split_url(url)
  if not scheme then return nil end
  local ip = map[host:lower()]
  if not ip then return nil, host end
  local authority = is_ipv6(ip) and ("[" .. ip .. "]") or ip
  return scheme .. "://" .. authority .. (port or ""), host
end

-- Replace upstream hosts that appear in the hosts map. The original host is
-- recorded as <field>_name for proxy_ssl_name.
function _M.apply(route, map)
  local function apply_field(field)
    local url = route[field]
    if type(url) ~= "string" then return end
    local new_url, host = rewrite(url, map)
    if new_url then route[field] = new_url end
    route[field .. "_name"] = host
  end
  apply_field("upstream")
  apply_field("ws_upstream")
  if type(route.s3) == "table" and type(route.s3.endpoint) == "string" then
    local new_url, host = rewrite(route.s3.endpoint, map)
    if new_url then route.s3.endpoint = new_url end
    route.s3.upstream_name = host
  end
end

return _M
