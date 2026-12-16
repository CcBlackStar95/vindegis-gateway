-- Authenticated per-account/per-route request limiting.
--
-- Counts every authenticated request in a 1-second fixed window keyed by the
-- verified issuer + subject + route name. The raw JWT is never used as a key:
-- the tuple is hashed with md5 so shared-dict keys stay short and contain no
-- raw identity strings.
-- A route may override the global limit with `rate_limit_rps`; 0 disables the
-- per-account bucket for that route. `rate_limit_burst` is the maximum count
-- in the existing 1-second fixed window (default: the effective rps), so this
-- is fixed-window capacity, not a smooth token bucket.
-- A missing or failing shared dict fails open: a metrics-store error must not
-- take the gateway down.
local _M = {}

local cfg

local DICT = "gw_account_rate"

function _M.configure(c)
  cfg = c
end

-- Returns true when the request may proceed, or false + retry_after seconds.
function _M.allow(identity, route)
  if not identity or not route then return true end

  -- A route that sets `rate_limit_rps` overrides the global limit, including
  -- 0 (disabled). An absent field inherits ACCOUNT_RATE_LIMIT_RPS.
  local limit
  if route.rate_limit_rps ~= nil then
    limit = route.rate_limit_rps
  else
    limit = cfg and cfg.account_rate_limit
  end
  if not limit or limit <= 0 then return true end

  -- The burst is the fixed-window capacity; absent means the effective rps.
  local burst = route.rate_limit_burst or limit

  local sub = identity.sub
  if type(sub) ~= "string" or sub == "" then sub = "" end
  local iss = identity.iss
  if type(iss) ~= "string" or iss == "" then iss = (cfg and cfg.issuer) or "" end
  local route_name = route.name or ""
  local key = "acct:" .. ngx.md5(iss .. "\0" .. sub .. "\0" .. route_name)

  local dict = ngx.shared.gw_account_rate
  if not dict then
    ngx.log(ngx.ERR, "account rate limit dict ", DICT, " is not configured; allowing request")
    return true
  end

  local n, err = dict:incr(key, 1, 0, 1)
  if not n then
    ngx.log(ngx.ERR, "account rate limit failed: ", tostring(err))
    return true
  end
  if n > burst then return false, 1 end
  return true
end

return _M
