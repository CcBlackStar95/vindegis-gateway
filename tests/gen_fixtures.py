#!/usr/bin/env python3
"""Generate the JWT fixtures used by the gateway tests.

Run once after changing the token set:

    python tests/gen_fixtures.py

Writes tests/fixtures/jwks.json and tests/fixtures/tokens.json. The RSA key is
created in a temporary directory and discarded: only the public JWKS and the
already-signed tokens are kept, so the test suite needs no crypto library and no
private key at run time. Tokens are test-only and expire in 2039.

Requires the openssl command line tool.
"""
import base64
import json
import pathlib
import subprocess
import tempfile

ISSUER = "http://mock-oidc:8080"
CLIENT = "gateway"
KID = "test-key-1"
FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def run(*args, input_bytes=None):
    return subprocess.run(args, input=input_bytes, capture_output=True, check=True, cwd=tempdir).stdout


def token(header, claims, key_path, mutate_signature=False):
    head = b64u(json.dumps(header, separators=(",", ":")).encode())
    body = b64u(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = (head + "." + body).encode("ascii")
    signature = run("openssl", "dgst", "-sha256", "-sign", str(key_path), input_bytes=signing_input)
    if mutate_signature:
        signature = bytes([signature[0] ^ 0xFF]) + signature[1:]
    return head + "." + body + "." + b64u(signature)


def claims(sub, roles, **overrides):
    base = {
        "iss": ISSUER,
        "aud": CLIENT,
        "azp": CLIENT,
        "sub": sub,
        "email": str(sub if sub is not None else "nosub") + "@example.com",
        "iat": 1760000000,
        "exp": 2200000000,
        "typ": "Bearer",
        "realm_access": {"roles": roles},
    }
    base.update(overrides)
    for key in [k for k, v in base.items() if v is None]:
        base.pop(key)
    return base


def main():
    global tempdir
    FIXTURES.mkdir(parents=True, exist_ok=True)
    header = {"alg": "RS256", "typ": "JWT", "kid": KID}

    with tempfile.TemporaryDirectory() as tmp:
        tempdir = tmp
        key = pathlib.Path(tmp) / "key.pem"
        run("openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
            "-out", str(key))
        modulus_hex = run("openssl", "rsa", "-in", str(key), "-noout", "-modulus").decode().strip()
        modulus_hex = modulus_hex.split("=", 1)[1]
        modulus = bytes.fromhex(modulus_hex)
        jwks = {"keys": [{
            "kty": "RSA", "kid": KID, "use": "sig", "alg": "RS256",
            "n": b64u(modulus), "e": "AQAB",
        }]}

        roles = ["db-tunnel", "blazegraph-user", "svc-mongo-tunnel"]
        tokens = {
            # `valid` includes one tunnel service role so the /tunnel/mongo
            # allow path can be exercised; the database e2e uses this token.
            "valid": token(header, claims("alice", ["db-tunnel", "blazegraph-user",
                                                    "svc-mongo-tunnel"]), key),
            "no_role": token(header, claims("bob", ["blazegraph-user"]), key),
            # base tunnel access without any per-service role
            "tunnel_only": token(header, claims("carol", ["db-tunnel"]), key),
            # allowed for the redis tunnel but not for mongo
            "service_redis": token(header, claims("dave", ["db-tunnel",
                                                           "svc-redis-tunnel"]), key),
            # security regressions: typeless (ID-token style), foreign issuer,
            # comma role, no sub, and ignored JOSE header extensions.
            "id_typeless": token(header, claims("mallory", roles, typ=None), key),
            "iss_other": token(header, claims("issuser", ["db-tunnel"],
                                               iss="http://evil-issuer:8080"), key),
            "roles_comma": token(header, claims("commauser", ["foo,admin"]), key),
            "no_sub": token(header, claims(None, ["db-tunnel"]), key),
            "typ_lower": token(header, claims("typlower", roles, typ="bearer"), key),
            "iat_future": token(header, claims("iatfuture", roles,
                                                iat=2200000000, exp=2200000300), key),
            "jku_header": token({**header, "jku": "http://evil.example/jwks"},
                                claims("jkuuser", roles), key),
            "x5u_header": token({**header, "x5u": "http://evil.example/cert.pem"},
                                claims("x5uuser", roles), key),
            "jwk_header": token({**header, "jwk": {"kty": "RSA", "n": "AQAB", "e": "AQAB"}},
                                claims("jwkuser", roles), key),
            "expired": token(header, claims("alice", ["db-tunnel"], exp=1500000000), key),
            "wrong_audience": token(header, claims("alice", ["db-tunnel"], aud="other-client", azp="other-client"), key),
            "refresh_type": token(header, claims("alice", ["db-tunnel"], typ="Refresh"), key),
            "bad_signature": token(header, claims("alice", ["db-tunnel"]), key, mutate_signature=True),
            "unknown_kid": token({**header, "kid": "unknown-key"}, claims("alice", ["db-tunnel"]), key),
            # introspection: a valid JWT that the mock reports as inactive
            # (disabled/revoked) so the gateway's introspection path is tested.
            "inactive": token(header, claims("disabled", roles, jti="revoked"), key),
        }

    (FIXTURES / "jwks.json").write_text(json.dumps(jwks, indent=2) + "\n", encoding="utf-8")
    (FIXTURES / "tokens.json").write_text(json.dumps(tokens, indent=2) + "\n", encoding="utf-8")
    print("wrote", FIXTURES / "jwks.json")
    print("wrote", FIXTURES / "tokens.json")


if __name__ == "__main__":
    main()
