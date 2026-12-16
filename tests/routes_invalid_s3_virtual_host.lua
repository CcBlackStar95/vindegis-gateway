-- Virtual-hosted S3 (bucket in the Host) is not implemented; startup must
-- fail closed instead of silently ignoring the option.
return {
  {
    name = "vhost",
    prefix = "/vhost",
    allow_all_authenticated = true,
    s3 = {
      endpoint = "http://mock-upstream:9000",
      bucket = "Bad_Bucket",
      virtual_host = true,
    },
  },
}
