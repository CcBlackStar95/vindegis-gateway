-- Used by the runners: the gateway must refuse to start with this route table
-- (signing S3 without roles).
return {
  { name = "bad", prefix = "/bad",
    s3 = {
      endpoint   = "http://mock-upstream:9000",
      bucket     = "testbucket",
      signing    = true,
      access_key = "test-key",
      secret_key = "test-secret",
    } },
}
