param(
    [string]$Image = "vindegis:test",
    [int]$Port = 8080,
    [int]$RatePort = 8081,
    [int]$JsonPort = 8082,
    [int]$AccountPort = 8083,
    [int]$IdlePort = 8084,
    [int]$BasePathPort = 8085,
    [string]$Workers = "auto",
    [switch]$SkipBuild,
    [switch]$Hardened,
    [switch]$Keep
)

$ErrorActionPreference = "Stop"
$tests = (Resolve-Path $PSScriptRoot).Path
$root = Split-Path -Parent $tests
$network = "gwtest"
$names = @("gw-gateway", "gw-ratelimit", "gw-json", "gw-account", "gw-idle", "gw-basepath", "gw-upstream", "gw-oidc",
           "gw-invalid", "gw-invalid-rate", "gw-json-invalid", "gw-json-missing",
           "gw-strict-secret", "gw-strict-noauth", "gw-tunnel-secret-required",
           "gw-strict-legacy-tunnel")
$runtime = Join-Path $env:TEMP "vindegis-gw-json-$PID"

$hardenedArgs = @()
if ($Hardened) {
    $hardenedArgs = @("--read-only", "--cap-drop=ALL", "--security-opt", "no-new-privileges",
                      "--tmpfs", "/tmp:rw,noexec,nosuid,mode=1777")
}

function Remove-Stale {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    foreach ($name in $names) {
        docker rm -f $name 2>&1 | Out-Null
    }
    docker network rm $network 2>&1 | Out-Null
    $ErrorActionPreference = $previous
}

function Cleanup {
    if ($Keep) {
        Write-Host "Keeping containers and network '$network' for inspection"
        Write-Host "JSON route runtime directory: $runtime"
        return
    }
    Remove-Stale
    Remove-Item -LiteralPath $runtime -Recurse -Force -ErrorAction SilentlyContinue
}

function Assert-StartupFailure {
    param([string]$Container, [string]$Routes, [string]$Pattern)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    docker rm -f $Container 2>&1 | Out-Null
    $args = @("run", "-d", "--name", $Container, "--network", $network) + $hardenedArgs + @(
        "-e", "NO_AUTH=true", "-e", "GATEWAY_ROUTES=/etc/gateway/routes.json",
        "-v", "${tests}\${Routes}:/etc/gateway/routes.json:ro",
        $Image)
    & docker @args | Out-Null
    if ($LASTEXITCODE -ne 0) {
        $ErrorActionPreference = $previous
        throw "could not start $Container"
    }
    $running = "true"
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        $running = (docker inspect -f "{{.State.Running}}" $Container 2>&1 | Out-String).Trim()
        if ($running -ne "true") { break }
    }
    $exitCode = (docker inspect -f "{{.State.ExitCode}}" $Container 2>&1 | Out-String).Trim()
    $log = & cmd /c "docker logs $Container 2>&1" | Out-String
    docker rm -f $Container 2>&1 | Out-Null
    $ErrorActionPreference = $previous
    if ($running -eq "true") { throw "$Container accepted invalid JSON routes (still running)" }
    if ($exitCode -eq "0") { throw "$Container did not fail on invalid JSON routes (exit 0)" }
    if ($log -notmatch $Pattern) {
        Write-Host $log
        throw "$Container failed without the expected message: $Pattern"
    }
}

function Assert-LuaStartupFailure {
    param([string]$Container, [string]$Routes, [string]$Pattern)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    docker rm -f $Container 2>&1 | Out-Null
    $args = @("run", "-d", "--name", $Container, "--network", $network) + $hardenedArgs + @(
        "-e", "NO_AUTH=true", "-e", "GATEWAY_ROUTES=/etc/gateway/routes.lua",
        "-v", "${tests}\${Routes}:/etc/gateway/routes.lua:ro",
        $Image)
    & docker @args | Out-Null
    if ($LASTEXITCODE -ne 0) {
        $ErrorActionPreference = $previous
        throw "could not start $Container"
    }
    $running = "true"
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        $running = (docker inspect -f "{{.State.Running}}" $Container 2>&1 | Out-String).Trim()
        if ($running -ne "true") { break }
    }
    $exitCode = (docker inspect -f "{{.State.ExitCode}}" $Container 2>&1 | Out-String).Trim()
    $log = & cmd /c "docker logs $Container 2>&1" | Out-String
    docker rm -f $Container 2>&1 | Out-Null
    $ErrorActionPreference = $previous
    if ($running -eq "true") { throw "$Container accepted invalid Lua routes (still running)" }
    if ($exitCode -eq "0") { throw "$Container did not fail on invalid Lua routes (exit 0)" }
    if ($log -notmatch $Pattern) {
        Write-Host $log
        throw "$Container failed without the expected message: $Pattern"
    }
}

function Assert-StrictStartupFailure {
    param([string]$Container, [string[]]$EnvArgs, [string]$Pattern)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    docker rm -f $Container 2>&1 | Out-Null
    $args = @("run", "-d", "--name", $Container, "--network", $network) + $hardenedArgs + $EnvArgs + @(
        "-e", "GATEWAY_ROUTES=/etc/gateway/routes.lua",
        "-v", "${tests}\routes.lua:/etc/gateway/routes.lua:ro",
        $Image)
    & docker @args | Out-Null
    if ($LASTEXITCODE -ne 0) {
        $ErrorActionPreference = $previous
        throw "could not start $Container"
    }
    $running = "true"
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        $running = (docker inspect -f "{{.State.Running}}" $Container 2>&1 | Out-String).Trim()
        if ($running -ne "true") { break }
    }
    $exitCode = (docker inspect -f "{{.State.ExitCode}}" $Container 2>&1 | Out-String).Trim()
    $log = & cmd /c "docker logs $Container 2>&1" | Out-String
    docker rm -f $Container 2>&1 | Out-Null
    $ErrorActionPreference = $previous
    if ($running -eq "true") { throw "$Container accepted a strict-mode startup violation (still running)" }
    if ($exitCode -eq "0") { throw "$Container did not fail strict startup (exit 0)" }
    if ($log -notmatch $Pattern) {
        Write-Host $log
        throw "$Container failed without the expected strict-mode message: $Pattern"
    }
}

Remove-Stale

try {
    if (-not $SkipBuild) {
        Write-Host "Building $Image"
        docker build -t $Image $root
        if ($LASTEXITCODE -ne 0) { throw "docker build failed" }
    }

    docker network create $network | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "docker network create failed" }

    Write-Host "Checking fail-closed startup (signing s3 without roles)"
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    docker rm -f gw-invalid 2>&1 | Out-Null
    $invalidArgs = @("run", "-d", "--name", "gw-invalid", "--network", $network) + $hardenedArgs + @(
        "-e", "NO_AUTH=true", "-e", "GATEWAY_ROUTES=/etc/gateway/routes.lua",
        "-v", "${tests}\routes_invalid_signing.lua:/etc/gateway/routes.lua:ro",
        $Image)
    & docker @invalidArgs | Out-Null
    if ($LASTEXITCODE -ne 0) {
        $ErrorActionPreference = $previous
        throw "could not start the invalid-config container"
    }
    $running = "true"
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        $running = (docker inspect -f "{{.State.Running}}" gw-invalid 2>&1 | Out-String).Trim()
        if ($running -ne "true") { break }
    }
    $exitCode = (docker inspect -f "{{.State.ExitCode}}" gw-invalid 2>&1 | Out-String).Trim()
    $log = & cmd /c "docker logs gw-invalid 2>&1" | Out-String
    docker rm -f gw-invalid 2>&1 | Out-Null
    $ErrorActionPreference = $previous
    if ($running -eq "true") { throw "gateway accepted a signing s3 route without roles (still running)" }
    if ($exitCode -eq "0") { throw "invalid routes did not fail the container (exit 0)" }
    if ($log -notmatch "signing s3 route must declare") {
        throw "startup failed without the expected fail-closed message"
    }
    Assert-LuaStartupFailure "gw-invalid-signing-write" "routes_invalid_signing_write.lua" `
        "must declare 'write_roles'"
    Assert-LuaStartupFailure "gw-invalid-s3-vhost" "routes_invalid_s3_virtual_host.lua" `
        "DNS-compatible bucket name"

    Write-Host "Checking JSON route startup failures"
    Assert-StartupFailure "gw-json-invalid" "routes_invalid.json" "must contain a JSON array"
    Assert-StartupFailure "gw-json-missing" "routes_missing_env.json" `
        "environment variable JSON_MISSING_VAR is not set"
    Assert-StartupFailure "gw-json-invalid" "routes_invalid_app_subpath.json" `
        "'app_subpath' is not valid on an s3 route"

    Write-Host "Checking rate-limit route startup failures"
    Assert-LuaStartupFailure "gw-invalid-rate" "routes_invalid_rate_limit.lua" `
        "rate_limit_burst requires rate_limit_rps"

    Write-Host "Checking strict standalone startup failures"
    Assert-StrictStartupFailure "gw-strict-secret" @(
        "-e", "GATEWAY_STRICT_STARTUP=True",
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway") "requires SESSION_SECRET"
    Assert-StrictStartupFailure "gw-strict-noauth" @(
        "-e", "GATEWAY_STRICT_STARTUP=true",
        "-e", "NO_AUTH=true",
        "-e", "SESSION_SECRET=test-session-secret",
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway") "forbids NO_AUTH"
    Assert-StrictStartupFailure "gw-strict-placeholder" @(
        "-e", "GATEWAY_STRICT_STARTUP=true",
        "-e", "SESSION_SECRET=generate-a-32-byte-hex-secret-with-openssl-rand-hex-32",
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway") "rejects the placeholder SESSION_SECRET"
    Assert-StrictStartupFailure "gw-strict-cors" @(
        "-e", "GATEWAY_STRICT_STARTUP=true",
        "-e", "SESSION_SECRET=test-session-secret",
        "-e", "CORS_ALLOWED_ORIGINS=*",
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway") "forbids CORS_ALLOWED_ORIGINS=*"
    Assert-StrictStartupFailure "gw-strict-proxy" @(
        "-e", "GATEWAY_STRICT_STARTUP=true",
        "-e", "SESSION_SECRET=test-session-secret",
        "-e", "TRUSTED_PROXIES=0.0.0.0/0",
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway") "forbids TRUSTED_PROXIES=0.0.0.0/0"
    Assert-StrictStartupFailure "gw-strict-service-role-off" @(
        "-e", "GATEWAY_STRICT_STARTUP=true",
        "-e", "SESSION_SECRET=test-session-secret",
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway",
        "-e", "GATEWAY_UPSTREAM_SECRET=test-upstream-secret",
        "-e", "GATEWAY_TUNNEL_SECRET=test-tunnel-secret",
        "-e", "TUNNEL_SERVICE_ROLE=off",
        "-e", "DB_TUNNEL_UPSTREAM=http://mock-upstream:9000") "forbids TUNNEL_SERVICE_ROLE=off"
    Assert-StrictStartupFailure "gw-strict-tunnel" @(
        "-e", "GATEWAY_STRICT_STARTUP=true",
        "-e", "SESSION_SECRET=test-session-secret",
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway",
        "-e", "GATEWAY_UPSTREAM_SECRET=test-upstream-secret",
        "-e", "DB_TUNNEL_UPSTREAM=http://mock-upstream:9000") "requires GATEWAY_TUNNEL_SECRET"
    Assert-StrictStartupFailure "gw-strict-tunnel-same" @(
        "-e", "GATEWAY_STRICT_STARTUP=true",
        "-e", "SESSION_SECRET=test-session-secret",
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway",
        "-e", "GATEWAY_UPSTREAM_SECRET=test-upstream-secret",
        "-e", "GATEWAY_TUNNEL_SECRET=test-upstream-secret",
        "-e", "DB_TUNNEL_UPSTREAM=http://mock-upstream:9000") "GATEWAY_TUNNEL_SECRET to differ"

    Write-Host "Checking tunnel secret is required in non-strict mode"
    Assert-StrictStartupFailure "gw-tunnel-secret-required" @(
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway",
        "-e", "GATEWAY_UPSTREAM_SECRET=test-upstream-secret") "GATEWAY_TUNNEL_SECRET is required"
    Assert-StrictStartupFailure "gw-strict-legacy-tunnel" @(
        "-e", "GATEWAY_STRICT_STARTUP=true",
        "-e", "SESSION_SECRET=test-session-secret",
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway",
        "-e", "GATEWAY_UPSTREAM_SECRET=test-upstream-secret",
        "-e", "GATEWAY_TUNNEL_SECRET=test-tunnel-secret",
        "-e", "ALLOW_UPSTREAM_SECRET_FOR_TUNNEL=true") "forbids ALLOW_UPSTREAM_SECRET_FOR_TUNNEL"

    Write-Host "Starting mock upstream and mock OIDC"
    docker run -d --name gw-upstream --network $network --network-alias mock-upstream `
        -e PORT=9000 -v "${tests}:/tests:ro" python:3.13-alpine python /tests/mock_upstream.py | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting mock upstream failed" }
    docker run -d --name gw-oidc --network $network --network-alias mock-oidc `
        -e MOCK_OIDC_TOKEN_USER_AGENT=vindegis-test-ua `
        -v "${tests}:/tests:ro" python:3.13-alpine python /tests/mock_oidc.py | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting mock oidc failed" }

    New-Item -ItemType Directory -Force -Path $runtime | Out-Null
    Copy-Item -LiteralPath (Join-Path $tests "routes.json") -Destination (Join-Path $runtime "routes.json") -Force

    Write-Host "Starting JSON gateway on port $JsonPort"
    $jsonArgs = @("run", "-d", "--name", "gw-json", "--network", $network,
                  "-p", "${JsonPort}:8080") + $hardenedArgs + @(
        "-e", "NO_AUTH=true",
        "-e", "GATEWAY_ROUTES=/etc/gateway/routes.json",
        "-e", "JSON_UPSTREAM=http://mock-upstream:9000",
        "-e", "JSON_S3_ENDPOINT=http://minio:9000",
        "-e", "JSON_S3_BUCKET=test-bucket",
        "-e", "JSON_S3_ACCESS_KEY=test-access",
        "-e", "JSON_S3_SECRET_KEY=test-secret",
        "-v", "${runtime}:/etc/gateway:ro",
        $Image)
    & docker @jsonArgs | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting JSON gateway failed" }

    Write-Host "Starting gateway on port $Port"
    $gatewayArgs = @("run", "-d", "--name", "gw-gateway", "--network", $network,
                     "-p", "${Port}:8080") + $hardenedArgs + @(
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway",
        "-e", "SESSION_SECRET=test-session-secret",
        "-e", "GATEWAY_UPSTREAM_SECRET=test-upstream-secret",
        "-e", "GATEWAY_TUNNEL_SECRET=test-tunnel-secret",
        "-e", "KEYCLOAK_PUBLIC_END_SESSION_ENDPOINT=http://mock-oidc:8080/logout",
        "-e", "COOKIE_SECURE=false",
        "-e", "AUTH_DEBUG=true",
        "-e", "TOKEN_INTROSPECTION=true",
        "-e", "KEYCLOAK_INTROSPECTION_ENDPOINT=http://mock-oidc:8080/introspect",
        "-e", "KEYCLOAK_INTROSPECTION_CLIENT_ID=gateway",
        "-e", "KEYCLOAK_INTROSPECTION_CLIENT_SECRET=test-introspection-secret",
        "-e", "TOKEN_INTROSPECTION_TTL=10",
        "-e", "NGINX_WORKERS=$Workers",
        "-e", "CORS_ALLOWED_ORIGINS=https://app.example.com",
        "-e", "STREAM_MAX_PER_IDENTITY=2",
        "-e", "RATE_LIMIT_RPS=1000",
        "-e", "RATE_LIMIT_BURST=1000",
        "-e", "ACCOUNT_RATE_LIMIT_RPS=1000",
        "-e", "GATEWAY_ROUTES=/etc/gateway/routes.lua",
        "-v", "${tests}\routes.lua:/etc/gateway/routes.lua:ro",
        $Image)
    & docker @gatewayArgs | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting gateway failed" }

    Write-Host "Starting rate-limit gateway on port $RatePort"
    $rateArgs = @("run", "-d", "--name", "gw-ratelimit", "--network", $network,
                  "-p", "${RatePort}:8080") + $hardenedArgs + @(
        "-e", "NO_AUTH=true",
        "-e", "RATE_LIMIT_RPS=5",
        "-e", "RATE_LIMIT_BURST=2",
        "-e", "TRUSTED_PROXIES=0.0.0.0/0",
        "-e", "GATEWAY_TUNNEL_SECRET=test-tunnel-secret",
        "-e", "GATEWAY_ROUTES=/etc/gateway/routes.lua",
        "-v", "${tests}\routes.lua:/etc/gateway/routes.lua:ro",
        $Image)
    & docker @rateArgs | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting rate-limit gateway failed" }

    Write-Host "Starting account-limit gateway on port $AccountPort"
    $accountArgs = @("run", "-d", "--name", "gw-account", "--network", $network,
                     "-p", "${AccountPort}:8080") + $hardenedArgs + @(
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway",
        "-e", "SESSION_SECRET=test-session-secret",
        "-e", "COOKIE_SECURE=false",
        "-e", "AUTH_DEBUG=true",
        "-e", "ACCOUNT_RATE_LIMIT_RPS=2",
        "-e", "GATEWAY_TUNNEL_SECRET=test-tunnel-secret",
        "-e", "GATEWAY_ROUTES=/etc/gateway/routes.lua",
        "-v", "${tests}\routes.lua:/etc/gateway/routes.lua:ro",
        $Image)
    & docker @accountArgs | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting account-limit gateway failed" }

    Write-Host "Starting idle-timeout gateway on port $IdlePort"
    $idleArgs = @("run", "-d", "--name", "gw-idle", "--network", $network,
                  "-p", "127.0.0.1:${IdlePort}:8080") + $hardenedArgs + @(
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway",
        "-e", "SESSION_SECRET=test-session-secret",
        "-e", "COOKIE_SECURE=false",
        "-e", "AUTH_DEBUG=true",
        "-e", "STREAM_MAX_PER_IDENTITY=1",
        "-e", "STREAM_IDLE_TIMEOUT=2s",
        "-e", "RATE_LIMIT_RPS=1000",
        "-e", "RATE_LIMIT_BURST=1000",
        "-e", "ACCOUNT_RATE_LIMIT_RPS=1000",
        "-e", "GATEWAY_TUNNEL_SECRET=test-tunnel-secret",
        "-e", "GATEWAY_ROUTES=/etc/gateway/routes.lua",
        "-v", "${tests}\routes.lua:/etc/gateway/routes.lua:ro",
        $Image)
    & docker @idleArgs | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting idle-timeout gateway failed" }

    Write-Host "Starting base-path gateway on port $BasePathPort"
    $basePathArgs = @("run", "-d", "--name", "gw-basepath", "--network", $network,
                      "-p", "${BasePathPort}:8080") + $hardenedArgs + @(
        "-e", "KEYCLOAK_ISSUER=http://mock-oidc:8080",
        "-e", "KEYCLOAK_CLIENT_ID=gateway",
        "-e", "KEYCLOAK_USER_AGENT=vindegis-test-ua",
        "-e", "SESSION_SECRET=test-session-secret",
        "-e", "GATEWAY_UPSTREAM_SECRET=test-upstream-secret",
        "-e", "GATEWAY_TUNNEL_SECRET=test-tunnel-secret",
        "-e", "GATEWAY_PUBLIC_HOST=gateway.test",
        "-e", "GATEWAY_BASE_PATH=/proxy-gateway",
        "-e", "COOKIE_SECURE=false",
        "-e", "AUTH_DEBUG=true",
        "-e", "GATEWAY_ROUTES=/etc/gateway/routes.lua",
        "-v", "${tests}\routes.lua:/etc/gateway/routes.lua:ro",
        $Image)
    & docker @basePathArgs | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting base-path gateway failed" }

    $env:GW_RATE_BASE = "http://127.0.0.1:$RatePort"
    $env:GW_JSON_BASE = "http://127.0.0.1:$JsonPort"
    $env:GW_ACCOUNT_BASE = "http://127.0.0.1:$AccountPort"
    $env:GW_IDLE_BASE = "http://127.0.0.1:$IdlePort"
    $env:GW_BASEPATH = "http://127.0.0.1:$BasePathPort"
    $env:GW_IDLE_TIMEOUT_SECONDS = "2"
    $env:GW_JSON_RUNTIME = $runtime
    $env:GW_JSON_CONTAINER = "gw-json"

    $env:GW_BASE = "http://127.0.0.1:$Port"
    Write-Host "Running tests against $env:GW_BASE"
    Push-Location $root
    try {
        python -m unittest discover -s tests -v
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($code -ne 0) { throw "tests failed (exit $code)" }
}
catch {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    Write-Host "--- gateway log (tail) ---"
    & cmd /c "docker logs --tail 60 gw-gateway 2>&1" | Write-Host
    Write-Host "--- rate-limit gateway log (tail) ---"
    & cmd /c "docker logs --tail 30 gw-ratelimit 2>&1" | Write-Host
    Write-Host "--- JSON gateway log (tail) ---"
    & cmd /c "docker logs --tail 30 gw-json 2>&1" | Write-Host
    Write-Host "--- account-limit gateway log (tail) ---"
    & cmd /c "docker logs --tail 30 gw-account 2>&1" | Write-Host
    Write-Host "--- idle-timeout gateway log (tail) ---"
    & cmd /c "docker logs --tail 30 gw-idle 2>&1" | Write-Host
    Write-Host "--- mock upstream log (tail) ---"
    & cmd /c "docker logs --tail 20 gw-upstream 2>&1" | Write-Host
    Write-Host "--- mock oidc log (tail) ---"
    & cmd /c "docker logs --tail 20 gw-oidc 2>&1" | Write-Host
    $ErrorActionPreference = $previous
    throw
}
finally {
    Cleanup
}
