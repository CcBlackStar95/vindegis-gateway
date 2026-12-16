param(
    [string]$Image = "vindegis:test",
    [string]$TunnelImage = "vindegis-tunnel:test",
    [string]$ClientImage = "vindegis-client:test",
    [int]$Port = 18080,
    [int]$TunnelPort = 18090,
    [int]$GatewayOnlyPort = 18082,
    [int]$ClientPort = 18091,
    [int]$StallTunnelPort = 18095,
    [switch]$SkipBuild,
    [switch]$Keep
)

$ErrorActionPreference = "Stop"
$topology = (Resolve-Path $PSScriptRoot).Path
$tests = Split-Path -Parent $topology
$root = Split-Path -Parent $tests
$network = "gwtopo"
$names = @("topo-gateway", "topo-tunnel", "topo-gateway-only", "topo-client",
           "topo-oidc", "topo-echo", "topo-stall", "topo-stall-tunnel")

function Remove-Stale {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    foreach ($name in $names) { docker rm -f $name 2>&1 | Out-Null }
    docker network rm $network 2>&1 | Out-Null
    $ErrorActionPreference = $previous
}

function Cleanup {
    if ($Keep) {
        Write-Host "Keeping topology containers and network '$network'"
        return
    }
    Remove-Stale
}

Remove-Stale

try {
    if (-not $SkipBuild) {
        Write-Host "Building gateway, tunnel and client images"
        docker build -t $Image $root
        if ($LASTEXITCODE -ne 0) { throw "gateway image build failed" }
        docker build -t $TunnelImage (Join-Path $root "tunnel")
        if ($LASTEXITCODE -ne 0) { throw "tunnel image build failed" }
        docker build -t $ClientImage (Join-Path $root "client")
        if ($LASTEXITCODE -ne 0) { throw "client image build failed" }
    }

    docker network create $network | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "docker network create failed" }

    Write-Host "Starting mock OIDC and TCP echo"
    docker run -d --name topo-oidc --network $network --network-alias mock-oidc `
        -v "${tests}:/tests:ro" python:3.13-alpine `
        python /tests/mock_oidc.py | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting mock oidc failed" }
    docker run -d --name topo-echo --network $network --network-alias tcp-echo `
        -e PORT=9000 -v "${tests}:/tests:ro" python:3.13-alpine `
        python /tests/topology/tcp_echo.py | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting tcp echo failed" }
    docker run -d --name topo-stall --network $network --network-alias tcp-stall `
        -v "${tests}:/tests:ro" python:3.13-alpine `
        python /tests/topology/stall_server.py | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting stall server failed" }

    Write-Host "Starting tunnel on port $TunnelPort"
    docker run -d --name topo-tunnel --network $network --network-alias tunnel `
        -p "127.0.0.1:${TunnelPort}:8080" `
        -e GATEWAY_TUNNEL_SECRET=topology-tunnel-secret `
        -e TUNNEL_SERVICES=mongo=tcp-echo:9000 `
        -e TUNNEL_PATH_PREFIX=/tunnel `
        $TunnelImage | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting tunnel failed" }
    docker run -d --name topo-stall-tunnel --network $network --network-alias tunnel-stall `
        -p "127.0.0.1:${StallTunnelPort}:8080" `
        -e GATEWAY_TUNNEL_SECRET=topology-tunnel-secret `
        -e TUNNEL_SERVICES=stall=tcp-stall:9000 `
        -e TUNNEL_PATH_PREFIX=/tunnel `
        -e TUNNEL_MAX_AGE=2 -e TUNNEL_MAX_PER_IDENTITY=1 `
        $TunnelImage | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting stall tunnel failed" }

    Write-Host "Starting gateway on port $Port"
    docker run -d --name topo-gateway --network $network --network-alias gateway `
        -p "127.0.0.1:${Port}:8080" `
        -e KEYCLOAK_ISSUER=http://mock-oidc:8080 `
        -e KEYCLOAK_CLIENT_ID=gateway `
        -e SESSION_SECRET=topology-session-secret `
        -e GATEWAY_UPSTREAM_SECRET=topology-upstream-secret `
        -e GATEWAY_TUNNEL_SECRET=topology-tunnel-secret `
        -e COOKIE_SECURE=false `
        -e RATE_LIMIT_RPS=1000 -e RATE_LIMIT_BURST=1000 `
        -e ACCOUNT_RATE_LIMIT_RPS=1000 `
        -e GATEWAY_ROUTES=/etc/gateway/routes.lua `
        -v "${topology}\routes.lua:/etc/gateway/routes.lua:ro" `
        $Image | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting gateway failed" }

    Write-Host "Starting gateway-only instance on port $GatewayOnlyPort"
    docker run -d --name topo-gateway-only --network $network `
        -p "127.0.0.1:${GatewayOnlyPort}:8080" `
        -e NO_AUTH=true -e RATE_LIMIT_RPS=1000 -e RATE_LIMIT_BURST=1000 `
        -e GATEWAY_ROUTES=/etc/gateway/routes_empty.lua `
        -v "${topology}\routes_gateway_only.lua:/etc/gateway/routes_empty.lua:ro" `
        $Image | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting gateway-only instance failed" }

    Write-Host "Starting client bridge on local port $ClientPort"
    docker run -d --name topo-client --network $network `
        -p "127.0.0.1:${ClientPort}:27018" `
        -e GATEWAY_WS_URL=ws://gateway:8080/tunnel `
        -e KEYCLOAK_TOKEN_URL=http://mock-oidc:8080/token `
        -e KEYCLOAK_CLIENT_ID=gateway `
        -e USERNAME=topology -e PASSWORD=topology -e ALLOW_PASSWORD_GRANT=1 `
        -e ALLOW_INSECURE_TRANSPORT=1 `
        -e TUNNEL_SERVICES=mongo=27018 `
        -e LOCAL_BIND=0.0.0.0 -e ALLOW_NON_LOOPBACK_BIND=1 `
        $ClientImage | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting client failed" }

    $env:GW_TOPOLOGY_BASE = "http://127.0.0.1:$Port"
    $env:GW_TOPOLOGY_TUNNEL = "http://127.0.0.1:$TunnelPort"
    $env:GW_TOPOLOGY_GATEWAY_ONLY = "http://127.0.0.1:$GatewayOnlyPort"
    $env:GW_TOPOLOGY_CLIENT = "http://127.0.0.1:$ClientPort"
    $env:GW_TOPOLOGY_STALL_TUNNEL = "http://127.0.0.1:$StallTunnelPort"
    $env:GW_TOPOLOGY_SECRET = "topology-tunnel-secret"

    Write-Host "Running topology matrix"
    Push-Location $root
    try {
        python -m unittest discover -s tests/topology -p "topology_*.py" -v
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($code -ne 0) { throw "topology matrix failed (exit $code)" }
}
catch {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    Write-Host "--- gateway log (tail) ---"
    & cmd /c "docker logs --tail 40 topo-gateway 2>&1" | Write-Host
    Write-Host "--- tunnel log (tail) ---"
    & cmd /c "docker logs --tail 40 topo-tunnel 2>&1" | Write-Host
    Write-Host "--- client log (tail) ---"
    & cmd /c "docker logs --tail 40 topo-client 2>&1" | Write-Host
    Write-Host "--- echo log (tail) ---"
    & cmd /c "docker logs --tail 20 topo-echo 2>&1" | Write-Host
    $ErrorActionPreference = $previous
    throw
}
finally {
    Cleanup
}
