-- Route table used by the integration tests (mounted at GATEWAY_ROUTES).
return {
  -- ordinary HTTP service; the mock echoes method/path/headers
  { name = "echo", prefix = "/echo", upstream = "http://mock-upstream:9000" },
  -- read/write role split used by the method-override regression; nobody in
  -- the fixture set holds "write-only", so a real unsafe method is 403.
  { name = "rw", prefix = "/rw", upstream = "http://mock-upstream:9000",
    roles = { "db-tunnel" }, write_roles = { "write-only" } },

  -- websocket-only route: role-gated
  { name = "ws", prefix = "/ws", ws_upstream = "http://mock-upstream:9000",
    profile = "stream", roles = { "db-tunnel" } },

  -- websocket route that opted out of roles (validator still accepts it)
  { name = "wsall", prefix = "/wsall", ws_upstream = "http://mock-upstream:9000",
    allow_all_authenticated = true },

  -- per-service authorization: /tunnel/<service> requires the base
  -- db-tunnel role plus svc-<service>-tunnel
  { name = "tunnel", prefix = "/tunnel", ws_upstream = "http://mock-upstream:9000",
    profile = "stream", tunnel = true, roles = { "db-tunnel" }, service_role = "svc-%s-tunnel" },

  -- one prefix, plain requests to upstream, upgrades to ws_upstream
  { name = "both", prefix = "/both", upstream = "http://mock-upstream:9000",
    ws_upstream = "http://mock-upstream:9000", roles = { "db-tunnel" } },

  -- HTTP route with an optional WebSocket upstream; both paths strip the prefix
  { name = "mixed", prefix = "/mixed", upstream = "http://mock-upstream:9000",
    ws_upstream = "http://mock-upstream:9000", strip_prefix = true,
    roles = { "db-tunnel" } },

  -- strip the prefix before proxying (/strip/deep -> /deep)
  { name = "stripped", prefix = "/strip", upstream = "http://mock-upstream:9000",
    strip_prefix = true },

  -- app-native sub-path mode: strips, advertises the prefix and rewrites 3xx
  { name = "app", prefix = "/app", upstream = "http://mock-upstream:9000",
    app_subpath = true },

  -- the same for a WebSocket handshake
  { name = "appws", prefix = "/appws", ws_upstream = "http://mock-upstream:9000",
    app_subpath = true, roles = { "db-tunnel" } },

  -- interactive login route: used by the Host/redirect_uri regression. The
  -- mock OIDC never finishes the code exchange; the test only inspects the
  -- authorization redirect issued before the callback.
  { name = "login", prefix = "/login", upstream = "http://mock-upstream:9000",
    login = true, strip_prefix = true, app_subpath = true },

  -- bulk profile: HTTP/1.1 upstream, response buffering on
  { name = "bulk", prefix = "/bulk", upstream = "http://mock-upstream:9000",
    profile = "bulk", roles = { "db-tunnel" } },

  -- per-route authenticated rate-limit overrides; exercised on the
  -- account-limit gateway, whose global ACCOUNT_RATE_LIMIT_RPS is 2
  { name = "rl-strict", prefix = "/rl/strict", upstream = "http://mock-upstream:9000",
    rate_limit_rps = 1, rate_limit_burst = 1 },
  { name = "rl-loose", prefix = "/rl/loose", upstream = "http://mock-upstream:9000",
    rate_limit_rps = 5, rate_limit_burst = 5 },
  { name = "rl-off", prefix = "/rl/off", upstream = "http://mock-upstream:9000",
    rate_limit_rps = 0 },

  -- S3 mapping without signing; upgrades must be refused
  { name = "store", prefix = "/store",
    s3 = { endpoint = "http://mock-upstream:9000", bucket = "testbucket" } },

  -- strict raw upstream for outbound request-framing/desync checks
  { name = "raw-default", prefix = "/raw-default",
    upstream = "http://mock-upstream:9001", allow_all_authenticated = true },
  { name = "raw-bulk", prefix = "/raw-bulk",
    upstream = "http://mock-upstream:9001", profile = "bulk",
    allow_all_authenticated = true },
  { name = "vstore", prefix = "/vstore", allow_all_authenticated = true,
    s3 = { endpoint = "http://mock-upstream:9000", bucket = "testbucket",
           virtual_host = true } },
  { name = "store-signed", prefix = "/store-signed",
    allow_all_authenticated = true,
    s3 = { endpoint = "http://mock-upstream:9000", bucket = "testbucket",
           signing = true, access_key = "test-access", secret_key = "test-secret",
           region = "us-east-1" } },
  -- presigned capability route: a valid MinIO presigned query bypasses gateway
  -- auth; a normal request still goes through the role check.
  { name = "presigned-store", prefix = "/presigned-store",
    roles = { "assets-reader" }, write_roles = { "assets-writer" },
    s3 = { endpoint = "http://mock-upstream:9000", bucket = "testbucket",
           signing = true, access_key = "test-access", secret_key = "test-secret",
           region = "us-east-1", presigned = true } },

  -- presigned passthrough: the public path already contains /<bucket>/<key>
  { name = "presigned-data", prefix = "/presigned-data",
    roles = { "assets-reader" }, write_roles = { "assets-writer" },
    s3 = { endpoint = "http://mock-upstream:9000", bucket = "testbucket",
           presigned = true, presigned_passthrough = true } },
}
