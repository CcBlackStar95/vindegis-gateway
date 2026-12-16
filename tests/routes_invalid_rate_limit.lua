-- Used by the runners: the gateway must refuse to start with this route table
-- (rate_limit_burst without rate_limit_rps).
return {
  { name = "bad-rate", prefix = "/bad-rate",
    upstream = "http://mock-upstream:9000",
    rate_limit_burst = 5 },
}
