-- CORS policy, shared by the HTTP pipeline and the websocket handshake check.
--
-- NOTE: the audited original of this module was not delivered with the code;
-- this is a reconstruction from its call sites and README.md. Re-verify it with
-- the rebuilt test suite.
local util = require("gateway.util")

local _M = {}

local allowed = {}
local any_origin = false

-- Returns the number of configured origins and whether "*" was requested.
function _M.configure(value)
  allowed, any_origin = {}, false
  local list = util.split_csv(value)
  for _, origin in ipairs(list) do
    if origin == "*" then any_origin = true else allowed[origin] = true end
  end
  return #list, any_origin
end

function _M.origin_allowed(origin)
  if not origin or origin == "" then return false end
  if any_origin then return true end
  return allowed[origin] == true
end

-- Answer a CORS preflight. Returns nil (fail the request) for a foreign origin.
function _M.preflight()
  if not _M.origin_allowed(ngx.var.http_origin) then
    return util.fail(403, "forbidden", "origin not allowed")
  end
  ngx.status = 204
  return ngx.exit(204)
end

-- Add response headers for any request that carries an allowed Origin.
function _M.response_headers()
  local origin = ngx.var.http_origin
  if not origin or not _M.origin_allowed(origin) then return end

  ngx.header["Access-Control-Allow-Origin"] = origin
  ngx.header["Access-Control-Allow-Credentials"] = "true"
  local vary = ngx.header["Vary"]
  if not vary then
    ngx.header["Vary"] = "Origin"
  elseif not tostring(vary):lower():find("origin", 1, true) then
    ngx.header["Vary"] = tostring(vary) .. ", Origin"
  end

  if ngx.req.get_method() == "OPTIONS" then
    ngx.header["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, HEAD, OPTIONS"
    local requested = ngx.var.http_access_control_request_headers
    ngx.header["Access-Control-Allow-Headers"] = requested or "Authorization, Content-Type"
    ngx.header["Access-Control-Max-Age"] = "3600"
  end
end

return _M
