-- A signing S3 route with read roles must also declare write_roles; otherwise
-- PUT/DELETE would be signed for read-only users.
return {
  {
    name   = "signed",
    prefix = "/signed",
    roles  = { "assets-reader" },
    s3 = {
      endpoint   = "http://minio:9000",
      bucket     = "assets",
      signing    = true,
      access_key = "test-access",
      secret_key = "test-secret",
    },
  },
}
