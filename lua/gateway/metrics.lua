local cjson = require("cjson.safe")

local _M = {}

local DICT = "gw_metrics"

local function dict()
  return ngx.shared[DICT]
end

function _M.incr(name, delta)
  local d = dict()
  if not d then return nil end
  return d:incr(name, delta or 1, 0)
end

function _M.decr(name, delta)
  local d = dict()
  if not d then return nil end
  return d:incr(name, -(delta or 1))
end

function _M.get(name)
  local d = dict()
  local value = d and d:get(name)
  return tonumber(value) or 0
end

function _M.snapshot()
  return {
    auth_failures = _M.get("auth_failures"),
    jwks_refreshes = _M.get("jwks_refreshes"),
    active_streams = _M.get("active_streams"),
    introspection_denied = _M.get("introspection_denied"),
    introspection_errors = _M.get("introspection_errors"),
    introspection_config_errors = _M.get("introspection_config_errors"),
    introspection_cache_write_failed = _M.get("introspection_cache_write_failed"),
  }
end

function _M.serve()
  local body = cjson.encode(_M.snapshot())
  if not body then
    ngx.status = 500
    ngx.header["Content-Type"] = "application/json"
    ngx.print('{"error":"internal_error"}')
    return
  end
  ngx.status = 200
  ngx.header["Content-Type"] = "application/json"
  ngx.header["Cache-Control"] = "no-store"
  ngx.print(body)
end

return _M
