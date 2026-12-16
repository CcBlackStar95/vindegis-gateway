param(
    [switch]$SkipBuild,
    [switch]$Keep
)

$ErrorActionPreference = "Stop"
$here = (Resolve-Path $PSScriptRoot).Path
$root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $here))
$image = "vindegis:test"
$minioImage = if ($env:MINIO_IMAGE) { $env:MINIO_IMAGE } else { "bitnamilegacy/minio:latest" }
$runId = "vindegis-s3-$PID"
$network = $runId
$minio = "$runId-minio"
$seed = "$runId-seed"
$gateway = "$runId-gateway"
$gwPort = 18090
$minioPort = 19000
$skipBuildRun = $SkipBuild -or ($env:SKIP_BUILD -eq "1")
$keepProject = $Keep -or ($env:KEEP -eq "1")

function Remove-Harness {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    if ($keepProject) {
        Write-Host "Keep set: leaving $gateway, $minio and network $network running"
    }
    else {
        foreach ($name in @($gateway, $seed, $minio)) {
            & docker rm -f $name 2>&1 | Out-Null
        }
        & docker network rm $network 2>&1 | Out-Null
    }
    $ErrorActionPreference = $previous
}

try {
    if (-not $skipBuildRun) {
        Write-Host "Building $image"
        & docker build -t $image $root
        if ($LASTEXITCODE -ne 0) { throw "docker build failed" }
    }
    else {
        & docker image inspect $image 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "image $image not found; build it or omit -SkipBuild" }
    }

    & docker network create $network 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "docker network create failed" }

    Write-Host "Starting MinIO"
    & docker run -d --name $minio --network $network --network-alias minio `
        -p "127.0.0.1:${minioPort}:9000" `
        -e MINIO_ROOT_USER=minioadmin `
        -e MINIO_ROOT_PASSWORD=minioadmin `
        $minioImage 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting MinIO failed" }

    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        $ErrorActionPreference = "SilentlyContinue"
        & docker exec $minio curl -fsS http://127.0.0.1:9000/minio/health/live 2>&1 | Out-Null
        $exitCode = $LASTEXITCODE
        $ErrorActionPreference = "Stop"
        if ($exitCode -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw "MinIO did not become ready" }

    Write-Host "Seeding s3private and s3public"
    & docker run --rm --name $seed --network $network --entrypoint /bin/sh `
        -e MINIO_ROOT_USER=minioadmin `
        -e MINIO_ROOT_PASSWORD=minioadmin `
        -v "${here}\seed.sh:/seed.sh:ro" `
        $minioImage /seed.sh
    if ($LASTEXITCODE -ne 0) { throw "MinIO seed failed" }

    Write-Host "Starting gateway on 127.0.0.1:$gwPort"
    & docker run -d --name $gateway --network $network `
        -p "127.0.0.1:${gwPort}:8080" `
        -e NO_AUTH=true `
        -e GATEWAY_ROUTES=/etc/gateway/routes.json `
        -v "${here}\routes.json:/etc/gateway/routes.json:ro" `
        -e BACKEND_ENDPOINT=http://minio:9000 `
        -e BACKEND_BUCKET=s3private `
        -e BACKEND_ACCESS_KEY=minioadmin `
        -e BACKEND_SECRET_KEY=minioadmin `
        -e AWS_REGION=us-east-1 `
        -e RATE_LIMIT_RPS=1000 `
        -e RATE_LIMIT_BURST=1000 `
        $image 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "starting gateway failed" }

    $ready = $false
    for ($i = 0; $i -lt 120; $i++) {
        $ErrorActionPreference = "SilentlyContinue"
        & docker exec $gateway wget -q -O /dev/null http://127.0.0.1:8080/healthz 2>&1 | Out-Null
        $exitCode = $LASTEXITCODE
        $running = (& docker inspect -f "{{.State.Running}}" $gateway 2>&1 | Out-String).Trim()
        $ErrorActionPreference = "Stop"
        if ($exitCode -eq 0) { $ready = $true; break }
        if ($running -ne "true") { break }
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) { throw "gateway did not become healthy" }

    $env:GW_S3_BASE = "http://127.0.0.1:$gwPort"
    $env:MINIO_DIRECT_BASE = "http://127.0.0.1:$minioPort"

    Write-Host "Running signed S3 smoke tests (GW_S3_BASE=$env:GW_S3_BASE, MINIO_DIRECT_BASE=$env:MINIO_DIRECT_BASE)"
    Push-Location $root
    try {
        & python -m unittest discover -s tests/e2e/s3 -p "smoke_*.py" -v
        $code = $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
    if ($code -ne 0) { throw "signed S3 smoke tests failed (exit $code)" }
}
catch {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    Write-Host "--- gateway log (tail) ---"
    & cmd /c "docker logs --tail 100 $gateway 2>&1" | Write-Host
    Write-Host "--- MinIO log (tail) ---"
    & cmd /c "docker logs --tail 100 $minio 2>&1" | Write-Host
    $ErrorActionPreference = $previous
    throw
}
finally {
    Remove-Harness
}
