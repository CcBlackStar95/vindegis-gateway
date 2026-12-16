-- Gateway + tunnel topology route. The tunnel target is a plain TCP echo
-- service; the service name is `mongo` so the fixture token's existing
-- `svc-mongo-tunnel` role is exercised.
return {
  {
    name         = "tunnel",
    prefix       = "/tunnel",
    ws_upstream  = "http://tunnel:8080",
    profile      = "stream",
    roles        = { "db-tunnel" },
    service_role = "svc-%s-tunnel",
  },
}
