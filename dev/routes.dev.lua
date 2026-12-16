-- Routes for dev/docker-compose.yml.
--
-- Reference copy of the seed routes. The stack mounts the runtime JSON file
-- (dev/runtime/gateway/routes.json), not this file; panel-managed routes are
-- merged into that JSON alongside these seeds.
--
-- The dev stack runs the gateway with NO_AUTH=true, so requests are not
-- authenticated; allow_all_authenticated is set explicitly to document that
-- choice (the route validator refuses signing S3 and ws routes otherwise).
-- Replace it with real roles before exposing anything outside localhost.
local env = os.getenv

local function required(name)
  local value = env(name)
  assert(value ~= nil and value ~= "", name .. " must be set")
  return value
end

return {
  -- MinIO via the S3 path: signed with the gateway's own credentials
  { name = "assets", prefix = "/assets",
    allow_all_authenticated = true,
    s3 = {
      endpoint   = required("BACKEND_ENDPOINT"),
      bucket     = required("BACKEND_BUCKET"),
      signing    = true,
      access_key = required("BACKEND_ACCESS_KEY"),
      secret_key = required("BACKEND_SECRET_KEY"),
      region     = env("AWS_REGION") or "us-east-1",
    } },

  -- Elasticsearch: /es/<path> -> http://elasticsearch:9200/<path>
  { name = "elasticsearch", prefix = "/es",
    upstream     = required("ES_UPSTREAM"),
    strip_prefix = true,
    allow_all_authenticated = true },

  -- Raw TCP over the WebSocket tunnel: /tunnel/mongo -> tunnel -> mongodb:27017
  { name = "tunnel", prefix = "/tunnel",
    ws_upstream  = required("DB_TUNNEL_UPSTREAM"),
    profile      = "stream",
    roles        = { "db-tunnel" },
    service_role = "svc-%s-tunnel" },
}
