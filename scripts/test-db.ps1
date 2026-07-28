$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $projectRoot "docker-compose.test.yml"
$projectName = "legal-assistant-db-test-$PID"

$savedEnvironment = @{
    LEGAL_ASSISTANT_TEST_POSTGRES_BOOTSTRAP_PASSWORD = $env:LEGAL_ASSISTANT_TEST_POSTGRES_BOOTSTRAP_PASSWORD
    LEGAL_ASSISTANT_TEST_POSTGRES_OWNER_PASSWORD = $env:LEGAL_ASSISTANT_TEST_POSTGRES_OWNER_PASSWORD
    LEGAL_ASSISTANT_TEST_POSTGRES_APP_PASSWORD = $env:LEGAL_ASSISTANT_TEST_POSTGRES_APP_PASSWORD
    LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL = $env:LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL
    LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL = $env:LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL
    LEGAL_ASSISTANT_TEST_DATABASE_URL = $env:LEGAL_ASSISTANT_TEST_DATABASE_URL
}

$bootstrapPassword = [guid]::NewGuid().ToString("N")
$ownerPassword = [guid]::NewGuid().ToString("N")
$appPassword = [guid]::NewGuid().ToString("N")
$env:LEGAL_ASSISTANT_TEST_POSTGRES_BOOTSTRAP_PASSWORD = $bootstrapPassword
$env:LEGAL_ASSISTANT_TEST_POSTGRES_OWNER_PASSWORD = $ownerPassword
$env:LEGAL_ASSISTANT_TEST_POSTGRES_APP_PASSWORD = $appPassword
$primaryError = $null
$cleanupExitCode = 0
$cleanupError = $null

Push-Location $projectRoot
try {
    docker compose -f $composeFile --project-name $projectName up -d --wait db-test
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL test service did not become ready." }

    docker compose -f $composeFile --project-name $projectName up --no-deps roles-test
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL role coordination failed." }

    $ownerPassword = [guid]::NewGuid().ToString("N")
    $appPassword = [guid]::NewGuid().ToString("N")
    $env:LEGAL_ASSISTANT_TEST_POSTGRES_OWNER_PASSWORD = $ownerPassword
    $env:LEGAL_ASSISTANT_TEST_POSTGRES_APP_PASSWORD = $appPassword
    docker compose -f $composeFile --project-name $projectName up --no-deps --force-recreate roles-test
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL role credential synchronization failed." }

    $binding = docker compose -f $composeFile --project-name $projectName port db-test 5432
    if ($LASTEXITCODE -ne 0 -or -not $binding) {
        throw "PostgreSQL test port could not be resolved."
    }
    $postgresPort = ($binding.Trim() -split ":")[-1]
    $env:LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL = "postgresql+psycopg://postgres:$bootstrapPassword@127.0.0.1:$postgresPort/legal_assistant_test"
    $env:LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL = "postgresql+psycopg://legal_owner:$ownerPassword@127.0.0.1:$postgresPort/legal_assistant_test"
    $env:LEGAL_ASSISTANT_TEST_DATABASE_URL = "postgresql+psycopg://legal_app:$appPassword@127.0.0.1:$postgresPort/legal_assistant_test"

    & "backend\.venv\Scripts\python.exe" -m pytest `
        backend\tests\test_database_integration.py `
        backend\tests\test_auth_api_integration.py `
        backend\tests\test_session_api_integration.py `
        backend\tests\test_document_api_integration.py `
        -q
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL integration tests failed with exit code $LASTEXITCODE." }
}
catch {
    $primaryError = $_
}
finally {
    try {
        docker compose -f $composeFile --project-name $projectName down --volumes --remove-orphans
        $cleanupExitCode = $LASTEXITCODE
    }
    catch {
        $cleanupExitCode = 1
        $cleanupError = $_
    }
    foreach ($name in $savedEnvironment.Keys) {
        $value = $savedEnvironment[$name]
        if ($null -eq $value) {
            Remove-Item "Env:$name" -ErrorAction SilentlyContinue
        }
        else {
            Set-Item "Env:$name" $value
        }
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
