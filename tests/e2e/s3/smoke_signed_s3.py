"""Real MinIO smoke test for the gateway's SigV4 signing path.

Started by tests/e2e/s3/run.ps1 or tests/e2e/s3/run.sh. Skipped unless GW_S3_BASE and
MINIO_DIRECT_BASE point at the gateway and the MinIO host port.
"""
import datetime
import hashlib
import hmac
import http.client
import os
import re
import socket
import unittest
from urllib.parse import quote, urlsplit

GW_S3_BASE = os.environ.get("GW_S3_BASE")
MINIO_DIRECT_BASE = os.environ.get("MINIO_DIRECT_BASE")


def request(base, method, path, headers=None, body=None, timeout=30):
    parts = urlsplit(base)
    conn = http.client.HTTPConnection(
        parts.hostname, parts.port or 80, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        data = response.read()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, data
    finally:
        conn.close()


def raw_request(base, payload, timeout=30):
    """Send raw bytes (used for chunked bodies with trailers)."""
    parts = urlsplit(base)
    sock = socket.create_connection((parts.hostname, parts.port or 80), timeout=timeout)
    try:
        sock.sendall(payload)
        data = b""
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
    finally:
        sock.close()
    head, _, body = data.partition(b"\r\n\r\n")
    status = int(head.split(b" ", 2)[1])
    return status, body


def presigned_query(method, path, host, access_key, secret_key,
                    region="us-east-1", expires=300):
    """Build an AWS SigV4 presigned query accepted by MinIO."""
    now = datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    scope = f"{date_stamp}/{region}/s3/aws4_request"
    params = {
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{access_key}/{scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(expires),
        "X-Amz-SignedHeaders": "host",
    }
    canonical_query = "&".join(
        f"{quote(key, safe='-_.~')}={quote(value, safe='-_.~')}"
        for key, value in sorted(params.items())
    )
    canonical_request = "\n".join([
        method,
        path,
        canonical_query,
        f"host:{host}\n",
        "host",
        "UNSIGNED-PAYLOAD",
    ])
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        scope,
        hashlib.sha256(canonical_request.encode()).hexdigest(),
    ])

    def sign(key, message):
        if isinstance(message, str):
            message = message.encode()
        return hmac.new(key, message, hashlib.sha256).digest()

    key = sign(("AWS4" + secret_key).encode(), date_stamp)
    key = sign(key, region)
    key = sign(key, "s3")
    key = sign(key, "aws4_request")
    signature = hmac.new(key, string_to_sign.encode(), hashlib.sha256).hexdigest()
    return canonical_query + "&X-Amz-Signature=" + signature


@unittest.skipUnless(
    GW_S3_BASE and MINIO_DIRECT_BASE,
    "GW_S3_BASE and MINIO_DIRECT_BASE are not set")
class SignedS3SmokeTest(unittest.TestCase):
    def test_01_signed_get(self):
        status, _, body = request(GW_S3_BASE, "GET", "/signed/hello.txt")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"hello from minio\n")

    def test_02_unsigned_get_public_bucket(self):
        status, _, body = request(GW_S3_BASE, "GET", "/unsigned/hello.txt")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"hello from minio\n")

    def test_03_badsign_passes_through_403(self):
        status, _, body = request(GW_S3_BASE, "GET", "/badsign/hello.txt")
        self.assertEqual(status, 403, body[:200])

    def test_04_signed_put(self):
        status, _, body = request(
            GW_S3_BASE, "PUT", "/signed/put.txt",
            headers={"x-amz-acl": "public-read"}, body=b"signed put\n")
        self.assertTrue(200 <= status < 300, (status, body[:200]))

    def test_05_signed_get_after_put(self):
        status, _, body = request(GW_S3_BASE, "GET", "/signed/put.txt")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"signed put\n")

    def test_06_private_object_stays_private(self):
        status, _, body = request(
            MINIO_DIRECT_BASE, "GET", "/s3private/put.txt")
        self.assertEqual(status, 403, body[:200])

    def test_07_public_bucket_is_really_public(self):
        status, _, body = request(
            MINIO_DIRECT_BASE, "GET", "/s3public/hello.txt")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"hello from minio\n")

    def test_08_signed_put_multi_buffer(self):
        payload = b"0123456789abcdef" * 4096
        status, _, body = request(
            GW_S3_BASE, "PUT", "/signed/large.bin", body=payload)
        self.assertTrue(200 <= status < 300, (status, body[:200]))

        status, _, body = request(GW_S3_BASE, "GET", "/signed/large.bin")
        self.assertEqual(status, 200)
        self.assertEqual(hashlib.sha256(body).hexdigest(),
                         hashlib.sha256(payload).hexdigest())

    def test_09_signed_put_ignores_amz_acl_trailer(self):
        """A client x-amz-acl must not be smuggled in an HTTP trailer."""
        parts = urlsplit(GW_S3_BASE)
        host = f"{parts.hostname}:{parts.port}"
        payload = (
            f"PUT /signed/trailer.txt HTTP/1.1\r\n"
            f"Host: {host}\r\n"
            "Transfer-Encoding: chunked\r\n"
            "Trailer: x-amz-acl\r\n"
            "Connection: close\r\n\r\n"
            "5\r\nhello\r\n"
            "0\r\nx-amz-acl: public-read\r\n\r\n"
        ).encode()
        status, body = raw_request(GW_S3_BASE, payload)
        self.assertTrue(200 <= status < 300, (status, body[:200]))

        status, _, body = request(MINIO_DIRECT_BASE, "GET", "/s3private/trailer.txt")
        self.assertEqual(status, 403, body[:200])

    def test_10_signed_put_ignores_amz_copy_source_trailer(self):
        """A client x-amz-copy-source trailer must not copy another object."""
        parts = urlsplit(GW_S3_BASE)
        host = f"{parts.hostname}:{parts.port}"
        payload = (
            f"PUT /signed/copy-trailer.txt HTTP/1.1\r\n"
            f"Host: {host}\r\n"
            "Transfer-Encoding: chunked\r\n"
            "Trailer: x-amz-copy-source\r\n"
            "Connection: close\r\n\r\n"
            "0\r\nx-amz-copy-source: /s3private/hello.txt\r\n\r\n"
        ).encode()
        status, body = raw_request(GW_S3_BASE, payload)
        self.assertTrue(200 <= status < 300, (status, body[:200]))

        status, _, body = request(GW_S3_BASE, "GET", "/signed/copy-trailer.txt")
        self.assertEqual(status, 200)
        self.assertNotEqual(body, b"hello from minio\n")


    def test_11_signed_multipart_upload(self):
        """Initiate, upload parts and complete through the signing route."""
        status, _, body = request(
            GW_S3_BASE, "POST", "/signed/multipart.bin?uploads")
        self.assertEqual(status, 200, body[:200])
        upload_id = re.search(rb"<UploadId>([^<]+)</UploadId>", body).group(1)
        self.assertTrue(upload_id)

        # S3 requires every part except the last to be at least 5 MiB.
        parts = [b"a" * (5 * 1024 * 1024), b"multipart tail\n"]
        etags = []
        for number, payload in enumerate(parts, start=1):
            status, headers, body = request(
                GW_S3_BASE, "PUT",
                f"/signed/multipart.bin?partNumber={number}"
                f"&uploadId={quote(upload_id.decode())}",
                body=payload,
            )
            self.assertEqual(status, 200, body[:200])
            etags.append(headers["etag"])

        document = "".join(
            f"<Part><PartNumber>{number}</PartNumber><ETag>{etag}</ETag></Part>"
            for number, etag in enumerate(etags, start=1)
        )
        status, _, body = request(
            GW_S3_BASE, "POST",
            f"/signed/multipart.bin?uploadId={quote(upload_id.decode())}",
            headers={"Content-Type": "application/xml"},
            body=(
                "<CompleteMultipartUpload>" + document
                + "</CompleteMultipartUpload>"
            ).encode(),
        )
        self.assertEqual(status, 200, body[:300])

        status, _, body = request(GW_S3_BASE, "GET", "/signed/multipart.bin")
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(hashlib.sha256(body).hexdigest(),
                         hashlib.sha256(b"".join(parts)).hexdigest())

    def test_12_presigned_url_is_forwarded(self):
        access = os.environ.get("BACKEND_ACCESS_KEY", "minioadmin")
        secret = os.environ.get("BACKEND_SECRET_KEY", "minioadmin")
        region = os.environ.get("AWS_REGION", "us-east-1")
        query = presigned_query(
            "GET", "/s3private/hello.txt", "minio:9000", access, secret, region
        )
        status, _, body = request(
            GW_S3_BASE, "GET", "/presigned/hello.txt?" + query)
        self.assertEqual(status, 200, body[:300])
        self.assertEqual(body, b"hello from minio\n")

    def test_13_presigned_passthrough_uses_the_public_host(self):
        access = os.environ.get("BACKEND_ACCESS_KEY", "minioadmin")
        secret = os.environ.get("BACKEND_SECRET_KEY", "minioadmin")
        region = os.environ.get("AWS_REGION", "us-east-1")
        host = urlsplit(GW_S3_BASE).netloc
        query = presigned_query(
            "GET", "/s3private/hello.txt", host, access, secret, region
        )
        status, _, body = request(
            GW_S3_BASE, "GET", "/presigned-data/s3private/hello.txt?" + query)
        self.assertEqual(status, 200, body[:300])
        self.assertEqual(body, b"hello from minio\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
