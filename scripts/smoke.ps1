$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$projectName = "legal-assistant-smoke-$PID"
$previousPort = $env:LEGAL_ASSISTANT_HTTP_PORT
$previousBootstrapPassword = $env:LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD
$previousOwnerPassword = $env:LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD
$previousAppPassword = $env:LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD
$previousJwtSecret = $env:LEGAL_ASSISTANT_JWT_SECRET
$previousAdminEmail = $env:LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_EMAIL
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
$adminEmail = "smoke-$PID-$([guid]::NewGuid().ToString('N'))@example.com"
$adminPassword = [guid]::NewGuid().ToString("N")
$env:LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_EMAIL = $adminEmail
$env:LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_PASSWORD = $adminPassword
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
    $health = Invoke-RestMethod -Uri "$baseUrl/api/v1/health" -TimeoutSec 10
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

    $cookieContainer = [System.Net.CookieContainer]::new()
    $webSession = [Microsoft.PowerShell.Commands.WebRequestSession]::new()
    $webSession.Cookies = $cookieContainer
    $login = Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/auth/login" `
        -Method Post `
        -WebSession $webSession `
        -ContentType "application/json" `
        -Body (@{ email = $adminEmail; password = $adminPassword } | ConvertTo-Json -Compress) `
        -TimeoutSec 10
    if ($login.user.email -ne $adminEmail) {
        throw "Administrator login did not return the bootstrap identity."
    }

    foreach ($cookieName in ("legal_access", "legal_refresh", "legal_csrf")) {
        if (
            $null -eq
            $cookieContainer.GetCookies([uri]"$baseUrl/api/v1/auth/refresh")[$cookieName]
        ) {
            throw "Login did not set the expected authentication cookies."
        }
    }
    $authCookieUri = [uri]"$baseUrl/api/v1/auth/refresh"
    $accessCookie = $cookieContainer.GetCookies($authCookieUri)["legal_access"]
    $refreshCookie = $cookieContainer.GetCookies($authCookieUri)["legal_refresh"]
    if ($null -eq $accessCookie -or $null -eq $refreshCookie) {
        throw "Login did not expose the expected access and refresh cookies."
    }

    $currentUser = Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/auth/me" `
        -WebSession $webSession `
        -TimeoutSec 10
    if ($currentUser.email -ne $adminEmail) {
        throw "Current-user lookup did not preserve the authenticated identity."
    }

    $sessionTitle = "Smoke matter $([guid]::NewGuid().ToString('N'))"
    $sessionBody = @{ title = $sessionTitle } | ConvertTo-Json -Compress
    $deniedStatus = $null
    try {
        Invoke-WebRequest `
            -UseBasicParsing `
            -Uri "$baseUrl/api/v1/sessions" `
            -Method Post `
            -WebSession $webSession `
            -ContentType "application/json" `
            -Body $sessionBody `
            -TimeoutSec 10 | Out-Null
    }
    catch {
        if ($null -eq $_.Exception.Response) { throw }
        $deniedStatus = [int]$_.Exception.Response.StatusCode
    }
    if ($deniedStatus -ne 403) {
        throw "A session write without CSRF was not rejected with HTTP 403."
    }

    $csrfCookie = $cookieContainer.GetCookies([uri]$baseUrl)["legal_csrf"]
    if ($null -eq $csrfCookie) { throw "The CSRF cookie is unavailable." }
    $csrfValue = $csrfCookie.Value
    $csrfHeaders = @{ "X-CSRF-Token" = $csrfCookie.Value }
    $created = Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/sessions" `
        -Method Post `
        -WebSession $webSession `
        -Headers $csrfHeaders `
        -ContentType "application/json" `
        -Body $sessionBody `
        -TimeoutSec 10
    $sessionId = $created.id
    if (-not $sessionId -or $created.title -ne $sessionTitle) {
        throw "Authenticated session creation did not match the API contract."
    }

    $listed = Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/sessions" `
        -WebSession $webSession `
        -TimeoutSec 10
    if (-not (@($listed.items).id -contains $sessionId)) {
        throw "The created session was absent from the session list."
    }

    $renamedTitle = "Renamed smoke matter $([guid]::NewGuid().ToString('N'))"
    $renamed = Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/sessions/$sessionId" `
        -Method Patch `
        -WebSession $webSession `
        -Headers $csrfHeaders `
        -ContentType "application/json" `
        -Body (@{ title = $renamedTitle } | ConvertTo-Json -Compress) `
        -TimeoutSec 10
    if ($renamed.title -ne $renamedTitle) {
        throw "Session rename did not match the API contract."
    }

    $messages = Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/sessions/$sessionId/messages" `
        -WebSession $webSession `
        -TimeoutSec 10
    if (@($messages.items).Count -ne 0) {
        throw "A newly created session unexpectedly contained messages."
    }

    docker compose --project-name $projectName restart api
    if ($LASTEXITCODE -ne 0) { throw "API container restart failed." }

    $apiReady = $false
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        try {
            $postRestartUser = Invoke-RestMethod `
                -Uri "$baseUrl/api/v1/auth/me" `
                -WebSession $webSession `
                -TimeoutSec 3
            if ($postRestartUser.email -eq $adminEmail) {
                $apiReady = $true
                break
            }
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }
    if (-not $apiReady) { throw "API did not recover after restart." }

    $persisted = Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/sessions" `
        -WebSession $webSession `
        -TimeoutSec 10
    if (-not (@($persisted.items).id -contains $sessionId)) {
        throw "The session did not persist across API restart."
    }

    Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/sessions/$sessionId" `
        -Method Delete `
        -WebSession $webSession `
        -Headers $csrfHeaders `
        -TimeoutSec 10 | Out-Null
    $afterDelete = Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/sessions" `
        -WebSession $webSession `
        -TimeoutSec 10
    if (@($afterDelete.items).id -contains $sessionId) {
        throw "The deleted session remained visible."
    }

    # ── Document upload / confirm / delete ────────────────────────────────
    $docContent = "当事人身份证 440524188001010014，联系电话 13800138000。"
    $docBytes = [System.Text.Encoding]::UTF8.GetBytes($docContent)
    $docBoundary = "formdata-$([guid]::NewGuid().ToString('N'))"
    $CRLF = "`r`n"
    $docPart = "--$docBoundary$CRLF" +
        "Content-Disposition: form-data; name=`"file`"; filename=`"smoke.txt`"$CRLF" +
        "Content-Type: text/plain; charset=utf-8$CRLF" + $CRLF
    $docTail = "$CRLF--$docBoundary--$CRLF"
    $docBody = ([System.Text.Encoding]::UTF8.GetBytes($docPart)) + $docBytes +
        ([System.Text.Encoding]::UTF8.GetBytes($docTail))
    $docCT = "multipart/form-data; boundary=$docBoundary"

    $docDenied = $null
    try {
        Invoke-WebRequest -UseBasicParsing `
            -Uri "$baseUrl/api/v1/documents" -Method Post `
            -WebSession $webSession -ContentType $docCT -Body $docBody `
            -TimeoutSec 15 | Out-Null
    }
    catch {
        if ($null -eq $_.Exception.Response) { throw }
        $docDenied = [int]$_.Exception.Response.StatusCode
    }
    if ($docDenied -ne 403) {
        throw "Document upload without CSRF was not rejected with HTTP 403."
    }

    $docUploaded = Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/documents" -Method Post `
        -WebSession $webSession -Headers $csrfHeaders `
        -ContentType $docCT -Body $docBody -TimeoutSec 30
    $documentId = $docUploaded.id
    if (-not $documentId -or $docUploaded.status -ne "awaiting_confirmation") {
        throw "Document upload did not reach awaiting_confirmation. Got: $($docUploaded.status)"
    }
    if ($docUploaded.redaction_count -lt 2) {
        throw "Expected at least 2 PII redactions. Got: $($docUploaded.redaction_count)"
    }

    $docList = Invoke-RestMethod -Uri "$baseUrl/api/v1/documents" -WebSession $webSession -TimeoutSec 10
    if (-not (@($docList.items).id -contains $documentId)) {
        throw "Uploaded document was absent from the document list."
    }

    $docConfirmed = Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/documents/$documentId/confirm" -Method Post `
        -WebSession $webSession -Headers $csrfHeaders -TimeoutSec 10
    if ($docConfirmed.status -ne "confirmed") {
        throw "Document confirmation did not return confirmed status. Got: $($docConfirmed.status)"
    }

    $docDelDenied = $null
    try {
        Invoke-WebRequest -UseBasicParsing `
            -Uri "$baseUrl/api/v1/documents/$documentId" -Method Delete `
            -WebSession $webSession -TimeoutSec 10 | Out-Null
    }
    catch {
        if ($null -eq $_.Exception.Response) { throw }
        $docDelDenied = [int]$_.Exception.Response.StatusCode
    }
    if ($docDelDenied -ne 403) {
        throw "Document delete without CSRF was not rejected with HTTP 403."
    }

    Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/documents/$documentId" -Method Delete `
        -WebSession $webSession -Headers $csrfHeaders -TimeoutSec 10 | Out-Null
    $afterDocDelete = Invoke-RestMethod -Uri "$baseUrl/api/v1/documents" -WebSession $webSession -TimeoutSec 10
    if (@($afterDocDelete.items).id -contains $documentId) {
        throw "Deleted document remained visible in document list."
    }

    Invoke-RestMethod `
        -Uri "$baseUrl/api/v1/auth/logout" `
        -Method Post `
        -WebSession $webSession `
        -Headers $csrfHeaders `
        -TimeoutSec 10 | Out-Null

    $runtimeLogs = (docker compose --project-name $projectName logs --no-color api web) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw "Runtime logs could not be read." }
    if ($runtimeLogs -notmatch 'GET /api/v1/health') {
        throw "API access logging is not enabled."
    }
    $leakedCredentialTypes = @()
    if ($runtimeLogs.Contains($adminEmail)) { $leakedCredentialTypes += "email" }
    if ($runtimeLogs.Contains($adminPassword)) { $leakedCredentialTypes += "password" }
    if ($runtimeLogs.Contains($accessCookie.Value)) { $leakedCredentialTypes += "access-token" }
    if ($runtimeLogs.Contains($refreshCookie.Value)) { $leakedCredentialTypes += "refresh-token" }
    if ($runtimeLogs.Contains($csrfValue)) {
        $csrfLocations = @()
        foreach ($line in ($runtimeLogs -split "`n" | Where-Object { $_.Contains($csrfValue) })) {
            $source = (($_ -split "\|", 2)[0]).Trim()
            $sanitized = $line.Replace($csrfValue, "<redacted>")
            $field = "unknown-field"
            $logger = "unknown-logger"
            if ($sanitized -match '"([^"]+)"\s*:\s*\[?\s*"<redacted>"') {
                $field = $Matches[1]
            }
            if ($sanitized -match '"logger"\s*:\s*"([^"]+)"') {
                $logger = $Matches[1]
            }
            $csrfLocations += "$source`:$logger`:$field"
        }
        $leakedCredentialTypes += "csrf($((@($csrfLocations | Sort-Object -Unique)) -join '+'))"
    }
    if ($leakedCredentialTypes.Count -gt 0) {
        throw "Runtime logs exposed credential types: $($leakedCredentialTypes -join ', ')."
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
    if ($null -eq $previousAdminEmail) {
        Remove-Item Env:LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_EMAIL -ErrorAction SilentlyContinue
    }
    else {
        $env:LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_EMAIL = $previousAdminEmail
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
