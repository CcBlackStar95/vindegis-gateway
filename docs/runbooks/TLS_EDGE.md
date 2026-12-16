# TLS edge and trusted proxies

The gateway listens on `8080` without TLS. Terminate TLS in front of it and keep
the gateway bound to loopback/private interfaces. The edge is the only public
listener.

## Required gateway settings

| Variable | Value |
|---|---|
| `TRUSTED_PROXIES` | comma-separated CIDRs of the TLS edge/load balancer (for example `127.0.0.1/32` or `10.0.0.0/8`). Never `0.0.0.0/0` on a public host |
| `COOKIE_SECURE` | `true` |
| `GATEWAY_STRICT_STARTUP` | `true` (the standalone templates set it) |
| `GATEWAY_UPSTREAM_SECRET` | required for every HTTP/WebSocket upstream route |
| `GATEWAY_TUNNEL_SECRET` | required for tunnel routes; must differ from the upstream secret |
| `SESSION_SECRET` | a generated 32-byte hex string, shared by every gateway replica |
| `GATEWAY_PUBLIC_HOST` | the canonical public `host[:port]` (for example `gateway.example.com`), used for the OIDC `redirect_uri` |
| `GATEWAY_ALLOWED_HOSTS` | optional comma-separated Host values accepted when no public host is pinned |
| `GATEWAY_BASE_PATH` | optional public path prefix stripped by this edge (for example `/proxy-gateway`); used for OIDC/cookie paths |

Do not set `NO_AUTH=true`; strict startup refuses it.

## What the gateway does with forwarded headers

Only a direct peer inside `TRUSTED_PROXIES` may control the public request
metadata. The edge must send:

* `X-Forwarded-Proto: https`
* `X-Forwarded-Host: <public host>`
* `X-Forwarded-Port: 443`
* `X-Forwarded-For: <client address>` (the first edge overwrites; later trusted
  hops may append)

For a trusted peer the gateway uses those values for:

* the `Host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto`,
  `X-Forwarded-Host` and `X-Forwarded-Port` sent upstream;
* the absolute OIDC `redirect_uri` (so login works when the gateway itself only
  sees HTTP);
* prefix `Location` rewriting and the WebSocket cookie-origin check.

For any other peer the values are **ignored and replaced** with the connection
values. A client cannot spoof HTTPS, a public host or a different client address.
`X-Forwarded-For` from an untrusted client is not forwarded.

`GATEWAY_PUBLIC_HOST` pins the authority used for the OIDC `redirect_uri`. When
it is empty, a direct client's Host is trusted only for loopback/IP-literal
names or entries in `GATEWAY_ALLOWED_HOSTS`; a trusted edge may supply
`X-Forwarded-Host` instead. Browser login fails closed with `400 invalid_host`
when neither yields a trusted authority, so set the public host explicitly in
production (and register the resulting callback URL in Keycloak).

### Gateway mounted under a path prefix

If this edge publishes the gateway under a path (for example
`https://gateway.example.com/proxy-gateway/`) and strips that prefix before
forwarding, set `GATEWAY_BASE_PATH=/proxy-gateway`. Routes still match on the
stripped path; the gateway adds the prefix to OIDC `redirect_uri`, logout and
session cookie paths, and to upstream `Location` rewrites. Register
`https://gateway.example.com/proxy-gateway/<route>/callback` in Keycloak.

Strip exactly that prefix: an nginx `location /proxy-gateway/ { proxy_pass
http://127.0.0.1:8080/; }` strips it; `proxy_pass http://127.0.0.1:8080;`
without the trailing slash preserves it (then do not set
`GATEWAY_BASE_PATH`). Do not strip it twice or leave part of it in the route
prefix.

## Apache example

```apache
<VirtualHost *:443>
    ServerName gateway.example.com
    SSLEngine on
    # SSLCertificateFile / SSLCertificateKeyFile ...

    ProxyPreserveHost On
    # Overwrite, never forward, client-supplied metadata. Use the public
    # ServerName for the host (do not interpolate the client Host header).
    RequestHeader set X-Forwarded-Proto "https"
    RequestHeader set X-Forwarded-Host  "gateway.example.com"
    RequestHeader set X-Forwarded-Port  "443"
    RequestHeader set X-Forwarded-For   "%{REMOTE_ADDR}s"
    # Apache 2.4.47+: upgrade=websocket keeps the Upgrade/Connection headers
    # for the tunnel; older Apache needs mod_proxy_wstunnel + a ws:// RewriteRule
    ProxyPass        / http://127.0.0.1:8080/ upgrade=websocket
    ProxyPassReverse / http://127.0.0.1:8080/
</VirtualHost>
```

`ProxyPreserveHost On` keeps the public `Host`; the explicit headers overwrite
the scheme, host, port and client address. Do not interpolate the client `Host`
into `X-Forwarded-Host`: the gateway trusts this edge peer, so the edge must
author the value. For a multi-proxy chain, set `X-Forwarded-For` only at the
first edge and append only at already-trusted hops.

## nginx edge example

Define the upgrade map once in the `http` context (hop-by-hop headers are not
forwarded by default):

```nginx
map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}
```

```nginx
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_http_version 1.1;
    proxy_set_header Upgrade           $http_upgrade;
    proxy_set_header Connection        $connection_upgrade;
    # WebSocket/stream connections are long-lived
    proxy_read_timeout                 3600s;
    proxy_send_timeout                 3600s;
    proxy_set_header Host              $host;
    proxy_set_header X-Real-IP         $remote_addr;
    # overwrite, do not append a client-supplied X-Forwarded-For
    proxy_set_header X-Forwarded-For   $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    # author the public host at the edge; do not forward a client value
    proxy_set_header X-Forwarded-Host  "gateway.example.com";
    proxy_set_header X-Forwarded-Port  $server_port;
}
```

If this edge is itself behind another trusted proxy, restore `real_ip`/append
only for that trusted hop; never trust a client-supplied `X-Forwarded-*`.

For Apache 2.4.47+ the same location needs `upgrade=websocket` on the
`ProxyPass` (or `mod_proxy_wstunnel`); older versions cannot upgrade a mixed
HTTP/WebSocket location.

A `426 upgrade_required` from the gateway on `/tunnel/<service>` means the
`Upgrade`/`Connection` headers did not reach it: Cloudflare forwards them, but
an origin nginx without the lines above drops them. Check with a raw handshake:

```sh
curl -i --max-time 5 \
  -H "Connection: Upgrade" -H "Upgrade: websocket" \
  -H "Sec-WebSocket-Version: 13" -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" \
  -H "Authorization: Bearer $TOKEN" \
  https://gateway.example.com/tunnel/mongo
```

`101 Switching Protocols` means the edge forwards the upgrade; `426` means it
does not.

## Verify

From a machine that is **not** the edge (so the gateway sees an untrusted peer),
send forged headers and confirm the upstream does not receive them:

```sh
curl -sS -H "Authorization: Bearer $TOKEN" \
  -H "X-Forwarded-Proto: https" \
  -H "X-Forwarded-Host: evil.example" \
  https://gateway.example.com/echo/headers
```

The response must show the real scheme/host, not the forged ones. Then check
through the edge that the upstream sees `X-Forwarded-Proto: https`, the public
host and the real client address in `X-Forwarded-For`.

The gateway test suite automates the untrusted case
(`tests/test_gateway.py::test_05_...`) and the trusted case against the
`TRUSTED_PROXIES=0.0.0.0/0` instance (`tests/test_ratelimit.py::test_05_...`).

## Common mistakes

* Leaving `TRUSTED_PROXIES` empty behind an edge: the edge's headers are ignored
  and the gateway reports HTTP/internal hosts; login redirects use `http`.
* Trusting a whole private range that also contains clients: any host in that
  range can set forwarded headers. List only the edge addresses.
* Exposing `/metrics` through the edge: it is internal-only, but the edge should
  deny it explicitly as well.
* Setting `COOKIE_SECURE=false` on an HTTPS deployment.
