-- S3 / MinIO upstream: map  <prefix>/<key>  ->  /<bucket>/<key>  and, when
-- enabled, sign the request with AWS Signature V4 (via aws_signer.lua).
local _M = {}

local MAX_SIGNED_BODY = 16 * 1024 * 1024
local SIGNED_BODY_LIMIT_MESSAGE =
  "signed S3 body exceeds the 16 MiB gateway limit; use multipart parts <= 16 MiB " ..
  "or a presigned URL for larger objects"

-- A valid-looking AWS SigV4 presigned query. MinIO validates the signature;
-- the gateway only needs to recognise the capability request so it can skip
-- its own authentication/signing. Require the core fields and a non-empty
-- signature: an incomplete query must not bypass gateway auth.
function _M.is_presigned(route)
  local s3 = route and route.s3
  if not (s3 and s3.presigned) then return false end
  local args = ngx.var.args
  if not args or args == "" then return false end
  local query = {}
  for pair in args:gmatch("[^&]+") do
    local name, value = pair:match("^([^=]*)=?(.*)$")
    if name then query[name:lower()] = value or "" end
  end
  return query["x-amz-algorithm"] == "AWS4-HMAC-SHA256"
     and query["x-amz-signature"] ~= nil and query["x-amz-signature"] ~= ""
     and query["x-amz-credential"] ~= nil and query["x-amz-credential"] ~= ""
     and query["x-amz-date"] ~= nil and query["x-amz-date"] ~= ""
     and query["x-amz-signedheaders"] ~= nil and query["x-amz-signedheaders"] ~= ""
end

local PRESIGNED_STRIP_EXACT = {
  ["x-amz-sdk-checksum-algorithm"] = true,
  ["x-amz-trailer"] = true,
  ["x-amz-user-agent"] = true,
}

local function signed_header_set()
  local args = ngx.var.args or ""
  local signed_headers
  for pair in args:gmatch("[^&]+") do
    local name, value = pair:match("^([^=]*)=?(.*)$")
    if name and name:lower() == "x-amz-signedheaders" then
      signed_headers = value
      break
    end
  end
  if not signed_headers then return nil end
  local signed = {}
  for name in signed_headers:gmatch("[^;]+") do
    signed[name:lower():gsub("%s", "")] = true
  end
  return signed
end

local function is_strippable_unsigned_header(lower, signed)
  if signed[lower] then return false end
  if lower:find("x-amz-checksum-", 1, true) == 1 then return true end
  return PRESIGNED_STRIP_EXACT[lower] == true
end

-- Presigned URLs sign only the headers named in X-Amz-SignedHeaders. Never
-- forward an x-amz-* header that the signature does not cover: otherwise a
-- capability URL could be combined with an unsigned x-amz-copy-source/acl/...
-- header. Client checksum/trailer hints are safe to drop because they are not
-- part of the S3 operation; signed headers are always preserved.
function _M.unsigned_presigned_header(route)
  if not (route and route.s3 and route.s3.presigned) then return nil end
  local signed = signed_header_set()
  if not signed then return nil end
  for name in pairs(ngx.req.get_headers(0)) do
    local lower = name:lower()
    if lower:sub(1, 6) == "x-amz-"
        and not signed[lower]
        and not is_strippable_unsigned_header(lower, signed) then
      return lower
    end
  end
  return nil
end

-- Drop client checksum/trailer hints that were not signed. They cannot be
-- recomputed by the gateway and are not needed by MinIO for a capability URL.
function _M.strip_unsigned_presigned_headers()
  local signed = signed_header_set()
  if not signed then return end
  for name in pairs(ngx.req.get_headers(0)) do
    local lower = name:lower()
    if lower:sub(1, 6) == "x-amz-"
        and is_strippable_unsigned_header(lower, signed) then
      ngx.req.clear_header(name)
    end
  end
end

local function read_signed_body()
  ngx.req.read_body()

  local body = ngx.req.get_body_data()
  if body then
    if #body > MAX_SIGNED_BODY then
      return nil, 413, "payload_too_large", SIGNED_BODY_LIMIT_MESSAGE
    end
    return body
  end

  local path = ngx.req.get_body_file()
  if not path then return "" end

  local file = io.open(path, "rb")
  if not file then
    return nil, 500, "internal_error", "cannot read signed request body"
  end

  local size = file:seek("end")
  if not size or size > MAX_SIGNED_BODY then
    file:close()
    if not size then
      return nil, 500, "internal_error", "cannot read signed request body"
    end
    return nil, 413, "payload_too_large", SIGNED_BODY_LIMIT_MESSAGE
  end

  if not file:seek("set", 0) then
    file:close()
    return nil, 500, "internal_error", "cannot read signed request body"
  end

  body = file:read("*a")
  file:close()
  if not body or #body ~= size then
    return nil, 500, "internal_error", "cannot read signed request body"
  end
  return body
end

function _M.prepare(route, cfg)
  local s3 = route.s3
  local addressing = require("gateway.s3.addressing")
  local presigned = ngx.ctx.gw_presigned
  local new_uri, s3_host, presigned_query

  if presigned then
    -- Signatures are byte-sensitive: take the raw request target, strip only
    -- this route's prefix, and keep the query exactly as sent. ngx.var.uri is
    -- normalized and would invalidate %XX escapes.
    local raw = ngx.var.request_uri or ngx.var.uri
    local q = raw:find("?", 1, true)
    local raw_path = q and raw:sub(1, q - 1) or raw
    presigned_query = q and raw:sub(q) or ""

    local path, err, description = addressing.presigned(route, raw_path)
    if not path then return { 400, err, description } end
    new_uri = path

    if route.s3.presigned_passthrough then
      -- The capability was signed for the public authority. Preserve it for
      -- MinIO; the endpoint host is used only for the TCP/TLS connection.
      s3_host = ngx.var.gw_public_host or ngx.var.gw_host
      if not s3_host or s3_host == "" then
        return { 400, "host_required",
                 "a presigned S3 request needs a trusted public Host" }
      end
    else
      -- Bucket-prefix mode keeps the historical contract: the URL was signed
      -- for the endpoint host and the gateway prepends the bucket.
      s3_host = route.s3.host
    end

    _M.strip_unsigned_presigned_headers()
  else
    new_uri, s3_host = addressing.resolve(route, ngx.var.uri)
  end

  -- The identity/authorization headers are the gateway's authentication input:
  -- authenticate/authorize first (http/init.lua already did), then never forward
  -- them to S3. A signing route is translated to SigV4 with the gateway
  -- credentials; a non-signing route becomes anonymous; a presigned URL is the
  -- capability. In strict mode a presigned request carrying Authorization is
  -- rejected rather than silently stripped.
  local had_authorization = false
  for name in pairs(ngx.req.get_headers(0)) do
    if name:lower() == "authorization" then had_authorization = true; break end
  end
  ngx.req.clear_header("Authorization")
  ngx.req.clear_header("X-User")
  ngx.req.clear_header("X-Email")
  ngx.req.clear_header("X-Roles")
  if ngx.ctx.gw_presigned and had_authorization and cfg and cfg.strict then
    return { 400, "authorization_not_allowed",
             "a presigned S3 URL must not carry an Authorization header" }
  end

  if s3.signing and not ngx.ctx.gw_presigned then
    -- The gateway re-signs every request with its own credentials. A presigned
    -- query would be silently invalidated, so reject it explicitly rather than
    -- guessing whether the caller intended gateway auth or a capability URL.
    local args = ngx.var.args
    if args then
      local lower = args:lower()
      if lower:find("x-amz-signature=", 1, true)
          or lower:find("x-amz-algorithm=", 1, true)
          or lower:find("x-amz-credential=", 1, true) then
        return { 400, "presigned_unsupported",
                 "presigned S3 URLs are not supported on a signing route" }
      end
    end

    -- Requests are signed with the gateway's credentials, so a client must not be
    -- able to add its own x-amz-* headers (x-amz-copy-source, x-amz-acl, ...).
    for name in pairs(ngx.req.get_headers(0)) do
      if name:lower():sub(1, 6) == "x-amz-" then ngx.req.clear_header(name) end
    end

    -- reject an oversized declared body before nginx buffers it to memory/temp
    local declared = tonumber(ngx.var.content_length)
    if declared and declared > MAX_SIGNED_BODY then
      return { 413, "payload_too_large", SIGNED_BODY_LIMIT_MESSAGE }
    end

    local body, status, err, description = read_signed_body()
    if not body then return { status, err, description } end

    local aws_signer = require("aws_signer")
    local signed_headers = aws_signer.sign_request({
      method       = ngx.req.get_method(),
      uri          = new_uri,
      query_string = ngx.var.args or "",
      body         = body,
      access_key   = s3.access_key,
      secret_key   = s3.secret_key,
      host         = s3_host,
      region       = s3.region,
      service      = "s3",
    })
    for k, v in pairs(signed_headers) do
      ngx.req.set_header(k, v)
    end
  end

  if presigned then
    -- proxy_pass receives a complete URL so nginx does not re-encode the
    -- signed path or append the query a second time.
    ngx.var.upstream = s3.endpoint .. new_uri .. presigned_query
  else
    ngx.req.set_uri(new_uri, false)
    ngx.var.upstream = s3.endpoint
  end
  -- original endpoint host for proxy_ssl_name; gateway.hosts may have replaced
  -- the endpoint with an /etc/hosts address
  ngx.var.gw_upstream_name = s3.upstream_name or ""
  -- A re-signed request presents the endpoint (or virtual bucket) host. A
  -- presigned request must present the public host the client signed.
  ngx.var.gw_host = s3_host
end

return _M
