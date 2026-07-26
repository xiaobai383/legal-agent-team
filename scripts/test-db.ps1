$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $projectRoot "docker-compose.test.yml"
$projectName = "legal-assistant-db-test-$PID"

$savedEnvironment = @{
    LEGAL_ASSISTANT_TEST_POSTGRES_OWNER_PASSWORD = $env:LEGAL_ASSISTANT_TEST_POSTGRES_OWNER_PASSWORD
    LEGAL_ASSISTANT_TEST_POSTGRES_APP_PASSWORD = $env:LEGAL_ASSISTANT_TEST_POSTGRES_APP_PASSWORD
    LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL = $env:LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL
    LEGAL_ASSISTANT_TEST_DATABASE_URL = $env:LEGAL_ASSISTANT_TEST_DATABASE_URL
}

$ownerPassword = [guid]::NewGuid().ToString("N")
$appPassword = [guid]::NewGuid().ToString("N")
$env:LEGAL_ASSISTANT_TEST_POSTGRES_OWNER_PASSWORD = $ownerPassword
$env:LEGAL_ASSISTANT_TEST_POSTGRES_APP_PASSWORD = $appPassword

Push-Location $projectRoot
try {
    docker compose -f $composeFile --project-name $projectName up -d --wait db-test
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL test service did not become ready." }

    $binding = docker compose -f $composeFile --project-name $projectName port db-test 5432
    if ($LASTEXITCODE -ne 0 -or -not $binding) {
        throw "PostgreSQL test port could not be resolved."
    }
    $postgresPort = ($binding.Trim() -split ":")[-1]
    $env:LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL = "postgresql+psycopg://legal_owner:$ownerPassword@127.0.0.1:$postgresPort/legal_assistant_test"
    $env:LEGAL_ASSISTANT_TEST_DATABASE_URL = "postgresql+psycopg://legal_app:$appPassword@127.0.0.1:$postgresPort/legal_assistant_test"

    & "backend\.venv\Scripts\python.exe" -m pytest backend\tests\test_database_integration.py -q
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    docker compose -f $composeFile --project-name $projectName down --volumes --remove-orphans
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
