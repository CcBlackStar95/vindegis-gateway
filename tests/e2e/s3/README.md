# Signed S3 / MinIO smoke test

Real MinIO end-to-end check for the gateway's SigV4 signing path. It builds
the gateway image, starts
`bitnamilegacy/minio:latest` (override with `MINIO_IMAGE`), seeds the buckets,
runs the gateway with `NO_AUTH=true` and executes `smoke_signed_s3.py` against
both the gateway and MinIO. It is separate from the gateway discovery suite so
that run stays Python-standard-library-only; `run.ps1`/`run.sh` use only the
standard library.

## Buckets and routes

`seed.sh` creates two buckets and uploads `hello.txt` to each:

| Bucket | Access | Route | Purpose |
|---|---|---|---|
| `s3private` | private | `/signed` | signed GET/PUT through the gateway |
| `s3private` | private | `/presigned` | bucket-prefix presigned URL signed for the endpoint host |
| `s3private` | private | `/presigned-data` | passthrough presigned URL signed for the public host |
| `s3private` | private | `/badsign` | intentionally wrong credentials, must reach MinIO as 403 |
| `s3public` | anonymous download | `/unsigned` | unsigned GET through the gateway |

The gateway listens on **18090** (container port 8080) and MinIO on **19000**
(container port 9000), both bound to `127.0.0.1`. `routes.json` reads the
MinIO endpoint, gateway credentials and region from the same `BACKEND_*` and
`AWS_REGION` variables used by the `/assets` route.

## Usage

Windows PowerShell:

```powershell
.\tests\e2e\s3\run.ps1                # build vindegis:test, run, clean up
.\tests\e2e\s3\run.ps1 -SkipBuild     # reuse vindegis:test
.\tests\e2e\s3\run.ps1 -Keep          # leave MinIO, the gateway and the network up
```

Linux / CI:

```bash
tests/e2e/s3/run.sh
SKIP_BUILD=1 tests/e2e/s3/run.sh      # reuse vindegis:test
KEEP=1 tests/e2e/s3/run.sh            # leave containers up for inspection
```

`run.sh` also accepts `IMAGE` (default `vindegis:test`), `MINIO_IMAGE`
(default `bitnamilegacy/minio:latest`), `GW_PORT` (default `18090`) and
`MINIO_PORT` (default `19000`). The PowerShell runner uses the same defaults and
supports `SKIP_BUILD=1`/`KEEP=1` through the environment as well as the
switches. On failure both runners print the tail of the gateway and MinIO logs
before cleaning up.

Requirements: Docker, Python 3, and network access for the first gateway build.

## What the 13 tests prove

`smoke_signed_s3.py` runs thirteen checks:

1. Signed GET of `hello.txt` through `/signed` returns 200 with the seeded body.
2. Unsigned GET through `/unsigned` reaches the public bucket.
3. A wrong-credential signed route (`/badsign`) passes MinIO's **403** through.
4. Signed PUT through `/signed` succeeds, with a client `x-amz-acl: public-read`
   header present on the request.
5. Signed GET after the PUT returns the uploaded bytes.
6. The private object is still private when fetched directly from MinIO
   (`/s3private/put.txt` is 403), proving the client ACL header was stripped.
7. The public bucket is genuinely public when fetched directly from MinIO.
8. Signed PUT of a 64 KiB multi-buffer body succeeds, and a signed GET returns
   a body whose SHA-256 matches the upload.
9. A client `x-amz-acl` sent as an HTTP trailer does not change the object ACL.
10. A client `x-amz-copy-source` sent as an HTTP trailer does not copy another
    object.
11. A multipart upload (initiate, two parts, complete) succeeds through
    `/signed` and the assembled object matches. SigV4 query canonicalisation
    adds the empty `=` and sorts parameters, so `?uploads` signs correctly.
12. A real SigV4 presigned URL is forwarded through `/presigned` (bucket-prefix
    mode, signed for the endpoint host) and MinIO returns the private object.
13. A presigned URL signed for the public gateway host is forwarded through
    `/presigned-data` unchanged; the gateway strips only the route prefix and
    MinIO validates the public Host and canonical path.

Signed PUTs hash the exact body: the gateway calls `ngx.req.read_body()`, hashes
the in-memory body or reads the spooled temp file, and propagates an S3 denial
through the HTTP pipeline.

## Signed body cap

Signed request bodies are buffered so SigV4 can hash the exact bytes. A body
larger than **16 MiB** is refused with JSON **413** `payload_too_large` before
signing; there is no streaming SigV4 body hash. Signature inputs are otherwise
unchanged.

## Limitations

* Signed bodies are buffered up to 16 MiB; streaming SigV4 body hashing is not
  implemented. The 413 branch is covered by the gateway mock suite; this harness
  does not send a body over the cap.
* Presigned URLs require an explicit `s3.presigned = true` route; without it a
  signing route returns JSON **400** `presigned_unsupported`. On an enabled
  route an `x-amz-*` header not listed in `X-Amz-SignedHeaders` gets **403**
  `unsigned_presigned_header`, except the checksum/trailer hints the gateway
  strips. Use `presigned_passthrough = true` for a public-host URL whose path
  already contains `/<bucket>/<key>`; otherwise the URL must be signed for the
  endpoint host and the gateway prepends the bucket.
* Not covered: virtual-hosted-style buckets and regions other than
  `us-east-1`.
* MinIO runs from `bitnamilegacy/minio:latest`, the same archived Bitnami image
  as the dev stack.
* The signed path is verified against one MinIO instance; multiple gateway
  replicas are not supported.
