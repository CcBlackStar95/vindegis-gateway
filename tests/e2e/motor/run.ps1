param(
    [switch]$Keep
)

$ErrorActionPreference = "Stop"
$here = (Resolve-Path $PSScriptRoot).Path
$root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $here))
$compose = Join-Path $here "docker-compose.yml"
$keepProject = $Keep -or ($env:KEEP -eq "1")

Push-Location $root
try {
    & docker compose -f $compose up -d --build --wait
    if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }

    if (-not $env:MOTOR_URI) {
        $motorPort = if ($env:MOTOR_PORT) { $env:MOTOR_PORT } else { "27018" }
        $env:MOTOR_URI = "mongodb://127.0.0.1:$motorPort/?directConnection=true"
    }
    if (-not $env:MOTOR_GATEWAY_URL) {
        $gatewayPort = if ($env:GATEWAY_PORT) { $env:GATEWAY_PORT } else { "18080" }
        $env:MOTOR_GATEWAY_URL = "ws://127.0.0.1:$gatewayPort/tunnel/mongo"
    }

    Write-Host "Running Motor end-to-end tests (MOTOR_URI=$env:MOTOR_URI)"
    & python -m unittest discover -s tests/e2e/motor -p "test_*.py" -v
    if ($LASTEXITCODE -ne 0) { throw "Motor end-to-end tests failed (exit $LASTEXITCODE)" }
}
catch {
    Write-Host "--- compose logs (tail) ---"
    & docker compose -f $compose logs --tail 80 gateway tunnel client mongodb mock-oidc
    throw
}
finally {
    if ($keepProject) {
        Write-Host "Keep set: leaving the compose project running"
    }
    else {
        & docker compose -f $compose down -v --remove-orphans
    }
    Pop-Location
}
