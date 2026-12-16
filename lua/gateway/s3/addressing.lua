-- S3 addressing strategies.
--
-- The gateway sees a public route prefix (for example /signed/<key>) and must
-- produce the upstream URI plus the Host used by SigV4. Path-style puts the
-- bucket in the path; virtual-hosted style puts it in the Host and removes it
-- from the path. Keeping the two mappings here makes the request path in
-- s3/init.lua independent of the addressing mode.
local _M = {}

-- <prefix>/<key> -> /<bucket>/<key>, Host = endpoint host
function _M.path_style(route, uri)
    local key = uri:sub(#route.prefix + 1):gsub("^/+", "")
    return "/" .. route.s3.bucket .. "/" .. key, route.s3.host
end

-- <prefix>/<key> -> /<key>, Host = <bucket>.<endpoint host>
-- The TCP connection still goes to route.s3.endpoint; only the HTTP Host (and
-- therefore the SigV4 authority) carries the bucket. A provider that terminates
-- TLS for the bucket needs wildcard DNS/certificates and SNI.
function _M.virtual_host(route, uri)
    local key = uri:sub(#route.prefix + 1):gsub("^/+", "")
    return "/" .. key, route.s3.bucket .. "." .. route.s3.host
end

-- Presigned URLs are signed by MinIO over the path MinIO will see. The gateway
-- must not normalize or rebuild that path. In passthrough mode the route prefix
-- is removed and the rest (which already contains /<bucket>/<key>) is sent as
-- received. In bucket-prefix mode the bucket is prepended to the raw remainder.
function _M.presigned(route, raw_path)
    local suffix = raw_path:sub(#route.prefix + 1)
    if suffix == "" then suffix = "/" end
    if suffix:sub(1, 1) ~= "/" then
        return nil, "bad_request",
               "presigned URL path does not match the route prefix"
    end

    if route.s3.presigned_passthrough then
        local expected = "/" .. route.s3.bucket
        if suffix ~= expected
            and suffix:sub(1, #expected + 1) ~= expected .. "/" then
            return nil, "presigned_path_mismatch",
                   "presigned URL path must include /" .. route.s3.bucket .. "/"
        end
        return suffix
    end

    return "/" .. route.s3.bucket .. suffix
end

function _M.resolve(route, uri)
    if route.s3.virtual_host then
        return _M.virtual_host(route, uri)
    end
    return _M.path_style(route, uri)
end

return _M
