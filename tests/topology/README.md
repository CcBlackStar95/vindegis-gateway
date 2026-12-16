# Local/private topology matrix

Starts the built gateway, tunnel and client images in the supported non-full
modes **without any webapp container** and checks the raw-TCP path end to end.

| Mode | What runs | Check |
|---|---|---|
| Gateway only | gateway (`NO_AUTH`, empty route table) | `/tunnel/mongo` is **404**: raw TCP needs the tunnel |
| Gateway + tunnel | gateway, tunnel, mock OIDC, TCP echo | a generic WebSocket client opens `/tunnel/mongo`, sends binary bytes and reads the echo |
| Gateway + tunnel + client | the same plus the client image and a local listener | an unmodified TCP connection to the client's loopback port echoes through the full chain |
| Negative | tunnel directly | no `X-Gateway-Secret` -> **403**; unknown service with the secret -> **404** |
| Negative | gateway | token for another service -> **403**; `db-tunnel` without the per-service role -> **403**; missing service segment -> **400** |

Gateway-only HTTP/S3/WebSocket-upstream routes are covered by the main suite in
`tests/` (same image, mock upstream/OIDC); this matrix deliberately does not
duplicate it. The Motor/Mongo end-to-end suite in `tests/e2e/motor/` remains the
real-database variant of the client mode.

## Run

Windows:

    .\tests\topology\run.ps1                 # build images, start, test, clean up
    .\tests\topology\run.ps1 -SkipBuild      # reuse vindegis{,-tunnel,-client}:test
    .\tests\topology\run.ps1 -Keep           # leave containers up

Linux/CI:

    tests/topology/run.sh
    SKIP_BUILD=1 KEEP=1 tests/topology/run.sh

Ports default to gateway `18080`, tunnel `18090`, gateway-only `18082` and
client `18091`; override with `-Port`/`-TunnelPort`/`-GatewayOnlyPort`/
`-ClientPort` or the matching environment variables. The tunnel is published on
loopback only for the negative direct-connection tests; in a real deployment it
has no host port.

## What the test needs

* Docker and Python 3 (stdlib only for the tests).
* The gateway image built from the repository root, the tunnel image from
  `tunnel/` and the client image from `client/`. The runner builds them unless
  `-SkipBuild`/`SKIP_BUILD=1` is set.
* The mock OIDC server and fixtures from `tests/`, mounted read-only into the
  helper containers. The mock token is the `valid` fixture, which carries
  `db-tunnel` and `svc-mongo-tunnel`; the tunnel service is named `mongo` so that
  role is exercised.

CI/public wiring is not part of this line; this is a local verification gate. See
[`../README.md`](../README.md) for the main suite and
[`../../docs/COMPATIBILITY.md`](../../docs/COMPATIBILITY.md) for the version
matrix.
