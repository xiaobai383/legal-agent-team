$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$projectName = "legal-assistant-smoke-$PID"
$previousPort = $env:LEGAL_ASSISTANT_HTTP_PORT
$previousBootstrapPassword = $env:LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD
$previousOwnerPassword = $env:LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD
$previousAppPassword = $env:LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD
$previousJwtSecret = $env:LEGAL_ASSISTANT_JWT_SECRET
$previousAdminPassword = $env:LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_PASSWORD

$listener = [System.Net.Sockets.TcpListener]::new(
    [System.Net.IPAddress]::Loopback,
    0
)
$listener.Start()
$smokePort = $listener.LocalEndpoint.Port
$listener.Stop()
$env:LEGAL_ASSISTANT_HTTP_PORT = "$smokePort"
$env:LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD = [guid]::NewGuid().ToString("N")
$env:LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD = [guid]::NewGuid().ToString("N")
$env:LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD = [guid]::NewGuid().ToString("N")
$env:LEGAL_ASSISTANT_JWT_SECRET = ([guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N"))
$env:LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_PASSWORD = [guid]::NewGuid().ToString("N")
$primaryError = $null
$cleanupExitCode = 0
$cleanupError = $null

Push-Location $projectRoot
try {
    docker compose --project-name $projectName config --quiet
    if ($LASTEXITCODE -ne 0) { throw "Compose configuration validation failed." }

    docker compose --project-name $projectName build
    if ($LASTEXITCODE -ne 0) { throw "Compose image build failed." }

    docker compose --project-name $projectName up -d --wait --wait-timeout 60
    if ($LASTEXITCODE -ne 0) { throw "Compose services did not become ready." }

    $baseUrl = "http://127.0.0.1:$smokePort"
    $health = Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/health" `
        -Headers @{ Authorization = "Bearer smoke-secret"; Cookie = "session=smoke-cookie" } `
        -TimeoutSec 10
    if ($health.status -ne "ok" -or $health.service -ne "legal-assistant-api") {
        throw "Health response did not match the API contract."
    }

    $version = Invoke-RestMethod -Uri "$baseUrl/api/v1/version" -TimeoutSec 10
    if ($version.version -ne "0.1.0") {
        throw "Version response did not match the API contract."
    }

    $docs = Invoke-WebRequest -UseBasicParsing -Uri "$baseUrl/api/v1/docs" -TimeoutSec 10
    if ($docs.StatusCode -ne 200) { throw "OpenAPI documentation is unavailable." }

    $schema = Invoke-RestMethod -Uri "$baseUrl/api/v1/openapi.json" -TimeoutSec 10
    if ($schema.info.title -ne "Legal Assistant API") {
        throw "OpenAPI schema did not match the API contract."
    }

    $web = Invoke-WebRequest -UseBasicParsing -Uri "$baseUrl/" -TimeoutSec 10
    if ($web.StatusCode -ne 200 -or -not $web.Content.Contains('<div id="app"></div>')) {
        throw "Vue application shell is unavailable through Caddy."
    }

    $caddyLogs = (docker compose --project-name $projectName logs --no-color web) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw "Caddy logs could not be read." }
    if ($caddyLogs -notmatch 'http\.log\.access') {
        throw "Caddy access logging is not enabled."
    }
    if ($caddyLogs -match 'smoke-secret|smoke-cookie') {
        throw "Caddy logs exposed credential values."
    }

    Write-Output "Compose smoke test passed on $baseUrl."
}
catch {
    $primaryError = $_
}
finally {
    try {
        docker compose --project-name $projectName down --volumes --remove-orphans --rmi local
        $cleanupExitCode = $LASTEXITCODE
    }
    catch {
        $cleanupExitCode = 1
        $cleanupError = $_
    }
    if ($null -eq $previousPort) {
        Remove-Item Env:LEGAL_ASSISTANT_HTTP_PORT -ErrorAction SilentlyContinue
    }
    else {
        $env:LEGAL_ASSISTANT_HTTP_PORT = $previousPort
    }
    if ($null -eq $previousBootstrapPassword) {
        Remove-Item Env:LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD -ErrorAction SilentlyContinue
    }
    else {
        $env:LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD = $previousBootstrapPassword
    }
    if ($null -eq $previousOwnerPassword) {
        Remove-Item Env:LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD -ErrorAction SilentlyContinue
    }
    else {
        $env:LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD = $previousOwnerPassword
    }
    if ($null -eq $previousAppPassword) {
        Remove-Item Env:LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD -ErrorAction SilentlyContinue
    }
    else {
        $env:LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD = $previousAppPassword
    }
    if ($null -eq $previousJwtSecret) {
        Remove-Item Env:LEGAL_ASSISTANT_JWT_SECRET -ErrorAction SilentlyContinue
    }
    else {
        $env:LEGAL_ASSISTANT_JWT_SECRET = $previousJwtSecret
    }
    if ($null -eq $previousAdminPassword) {
        Remove-Item Env:LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_PASSWORD -ErrorAction SilentlyContinue
    }
    else {
        $env:LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_PASSWORD = $previousAdminPassword
    }
    Pop-Location
}

if ($cleanupExitCode -ne 0) {
    $cleanupMessage = "Docker Compose cleanup failed with exit code $cleanupExitCode."
    if ($null -ne $cleanupError) {
        $cleanupMessage = "$cleanupMessage $($cleanupError.Exception.Message)"
    }
    if ($null -ne $primaryError) {
        Write-Warning "$cleanupMessage The original failure is preserved."
    }
    else {
        throw $cleanupMessage
    }
}

if ($null -ne $primaryError) {
    throw $primaryError
}
