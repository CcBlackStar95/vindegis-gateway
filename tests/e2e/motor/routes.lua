-- Motor end-to-end harness route.
-- One WebSocket-only route: the gateway authenticates the handshake and the
-- `db-tunnel` role, then proxies the stream to the server bridge.
return {
  {
    name        = "tunnel",
    prefix      = "/tunnel",
    ws_upstream  = "http://tunnel:8080",
    profile      = "stream",
    tunnel       = true,
    roles        = { "db-tunnel" },
    service_role = "svc-%s-tunnel",
  },
}
