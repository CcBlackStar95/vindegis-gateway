-- Shared helpers: environment parsing, JSON denials, navigation detection.
--
-- NOTE: the audited original of this module was not delivered with the code;
-- this is a reconstruction from its call sites and the documented behaviour in
-- README.md. Re-verify it with the rebuilt test suite.
local cjson = require("cjson.safe")

local _M = {}

function _M.truthy(v)
  if v == nil then return false end
  local s = tostring(v):lower()
  return s == "true" or s == "1" or s == "yes"
end

function _M.split_csv(s)
  local out = {}
  if not s then return out end
  for part in tostring(s):gmatch("[^,]+") do
    part = part:match("^%s*(.-)%s*$")
    if part ~= "" then out[#out + 1] = part end
  end
  return out
end

-- A browser navigating to a page (link click, reload, address bar) versus a
-- fetch/XHR/SDK call. Modern browsers send Sec-Fetch-Mode; older ones are
-- detected from the Accept header.
function _M.is_browser_navigation()
  local method = ngx.req.get_method()
  if method ~= "GET" and method ~= "HEAD" then return false end
  local mode = ngx.var.http_sec_fetch_mode
  if mode then return mode == "navigate" end
  local accept = ngx.var.http_accept or ""
  return accept:find("text/html", 1, true) ~= nil
end

-- Deny with a JSON body (never an HTML error page) and finish the request.
-- Per-request logging is sampled elsewhere, so denials do not log here.
function _M.fail(status, err, description)
  ngx.status = status
  ngx.header["Content-Type"] = "application/json"
  local body = { error = err }
  if description ~= nil and description ~= "" then body.error_description = description end
  ngx.print(cjson.encode(body) or '{"error":"internal_error"}')
  return ngx.exit(status)
end

return _M
