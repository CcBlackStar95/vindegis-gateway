local resty_sha256 = require "resty.sha256"
local str = require "resty.string"
local ngx = ngx

local _M = {}

local function hmac_sha256(key, data)
    local hmac = require "resty.hmac"
    local hmac_sha256 = hmac:new(key, hmac.ALGOS.SHA256)
    if not hmac_sha256 then
        return nil, "failed to create hmac object"
    end
    local ok = hmac_sha256:update(data)
    if not ok then
        return nil, "failed to update hmac"
    end
    return hmac_sha256:final()
end

local function sha256_hex(data)
    local sha256 = resty_sha256:new()
    sha256:update(data or "")
    local digest = sha256:final()
    return str.to_hex(digest)
end

local function get_signature_key(key, date_stamp, region, service)
    local k_date = hmac_sha256("AWS4" .. key, date_stamp)
    local k_region = hmac_sha256(k_date, region)
    local k_service = hmac_sha256(k_region, service)
    local k_signing = hmac_sha256(k_service, "aws4_request")
    return k_signing
end

-- SigV4 sorts query parameters by name and requires the "=" even when the
-- value is empty. MinIO canonicalises `?uploads` as `uploads=`, so signing the
-- raw `uploads` would produce a mismatched signature (multipart initiate).
local function canonical_query(query)
    if not query or query == "" then return "" end
    local parts = {}
    for pair in query:gmatch("[^&]+") do
        local name, value = pair:match("^([^=]*)=?(.*)$")
        if name and name ~= "" then
            parts[#parts + 1] = { name = name, value = value or "" }
        end
    end
    table.sort(parts, function(a, b)
        if a.name == b.name then return a.value < b.value end
        return a.name < b.name
    end)
    local out = {}
    for _, item in ipairs(parts) do
        out[#out + 1] = item.name .. "=" .. item.value
    end
    return table.concat(out, "&")
end

function _M.sign_request(opts)
    local method = opts.method or "GET"
    local uri = opts.uri or "/"
    local query_string = opts.query_string or ""
    local headers = opts.headers or {}
    local body = opts.body or ""
    local access_key = opts.access_key
    local secret_key = opts.secret_key
    local region = opts.region or "us-east-1"
    local service = opts.service or "s3"
    local host = opts.host
    
    -- Get current time
    local t = ngx.time()
    local amz_date = os.date("!%Y%m%dT%H%M%SZ", t)
    local date_stamp = os.date("!%Y%m%d", t)
    
    -- Calculate payload hash
    local payload_hash = sha256_hex(body)
    
    -- Create canonical headers
    local canonical_headers = "host:" .. host .. "\n" ..
                             "x-amz-content-sha256:" .. payload_hash .. "\n" ..
                             "x-amz-date:" .. amz_date .. "\n"
    
    local signed_headers = "host;x-amz-content-sha256;x-amz-date"
    
    -- Create canonical request
    local canonical_request = method .. "\n" ..
                             uri .. "\n" ..
                             canonical_query(query_string) .. "\n" ..
                             canonical_headers .. "\n" ..
                             signed_headers .. "\n" ..
                             payload_hash
    
    -- Create string to sign
    local algorithm = "AWS4-HMAC-SHA256"
    local credential_scope = date_stamp .. "/" .. region .. "/" .. service .. "/aws4_request"
    local string_to_sign = algorithm .. "\n" ..
                          amz_date .. "\n" ..
                          credential_scope .. "\n" ..
                          sha256_hex(canonical_request)
    
    -- Calculate signature
    local signing_key = get_signature_key(secret_key, date_stamp, region, service)
    local signature = str.to_hex(hmac_sha256(signing_key, string_to_sign))
    
    -- Create authorization header
    local authorization_header = algorithm .. " " ..
                                "Credential=" .. access_key .. "/" .. credential_scope .. ", " ..
                                "SignedHeaders=" .. signed_headers .. ", " ..
                                "Signature=" .. signature
    
    return {
        ["Authorization"] = authorization_header,
        ["x-amz-date"] = amz_date,
        ["x-amz-content-sha256"] = payload_hash,
        ["Host"] = host
    }
end

return _M