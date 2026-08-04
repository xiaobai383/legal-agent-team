$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $projectRoot "docker-compose.test.yml"
$projectName = "legal-assistant-orch-test-$PID"

# PowerShell 5.1 treats native stderr as an ErrorRecord under $ErrorActionPreference = "Stop".
# docker compose writes progress to stderr, so route every invocation through this helper.
$script:DOCKER_EXIT = 0
function Invoke-DockerCompose {
    param([Parameter(Mandatory = $true)][string[]]$Args)
    $oldEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = docker compose @Args 2>&1 | Out-String
        $script:DOCKER_EXIT = $LASTEXITCODE
        return $output.TrimEnd("`r", "`n")
    }
    finally {
        $ErrorActionPreference = $oldEap
    }
}

$savedEnvironment = @{
    LEGAL_ASSISTANT_TEST_POSTGRES_BOOTSTRAP_PASSWORD = $env:LEGAL_ASSISTANT_TEST_POSTGRES_BOOTSTRAP_PASSWORD
    LEGAL_ASSISTANT_TEST_POSTGRES_OWNER_PASSWORD = $env:LEGAL_ASSISTANT_TEST_POSTGRES_OWNER_PASSWORD
    LEGAL_ASSISTANT_TEST_POSTGRES_APP_PASSWORD = $env:LEGAL_ASSISTANT_TEST_POSTGRES_APP_PASSWORD
    LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL = $env:LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL
    LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL = $env:LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL
    LEGAL_ASSISTANT_TEST_DATABASE_URL = $env:LEGAL_ASSISTANT_TEST_DATABASE_URL
    LEGAL_ASSISTANT_TEST_REDIS_URL = $env:LEGAL_ASSISTANT_TEST_REDIS_URL
    LEGAL_ASSISTANT_FAKE_FAILPOINTS_FILE = $env:LEGAL_ASSISTANT_FAKE_FAILPOINTS_FILE
    LEGAL_ASSISTANT_CELERY_BROKER_URL = $env:LEGAL_ASSISTANT_CELERY_BROKER_URL
    LEGAL_ASSISTANT_CELERY_TASK_ALWAYS_EAGER = $env:LEGAL_ASSISTANT_CELERY_TASK_ALWAYS_EAGER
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
$failpointsFile = Join-Path $env:TEMP "legal-assistant-fake-failpoints-$PID.json"
$env:LEGAL_ASSISTANT_FAKE_FAILPOINTS_FILE = $failpointsFile

Push-Location $projectRoot
try {
    $null = Invoke-DockerCompose @("-f", $composeFile, "--project-name", $projectName, "up", "-d", "--wait", "db-test")
    if ($script:DOCKER_EXIT -ne 0) { throw "PostgreSQL test service did not become ready." }

    $null = Invoke-DockerCompose @("-f", $composeFile, "--project-name", $projectName, "up", "-d", "--wait", "redis-test")
    if ($script:DOCKER_EXIT -ne 0) { throw "Redis test service did not become ready." }

    $null = Invoke-DockerCompose @("-f", $composeFile, "--project-name", $projectName, "up", "--no-deps", "roles-test")
    if ($script:DOCKER_EXIT -ne 0) { throw "PostgreSQL role coordination failed." }

    $ownerPassword = [guid]::NewGuid().ToString("N")
    $appPassword = [guid]::NewGuid().ToString("N")
    $env:LEGAL_ASSISTANT_TEST_POSTGRES_OWNER_PASSWORD = $ownerPassword
    $env:LEGAL_ASSISTANT_TEST_POSTGRES_APP_PASSWORD = $appPassword
    $null = Invoke-DockerCompose @("-f", $composeFile, "--project-name", $projectName, "up", "--no-deps", "--force-recreate", "roles-test")
    if ($script:DOCKER_EXIT -ne 0) { throw "PostgreSQL role credential synchronization failed." }

    $binding = Invoke-DockerCompose @("-f", $composeFile, "--project-name", $projectName, "port", "db-test", "5432")
    if ($script:DOCKER_EXIT -ne 0 -or -not $binding) {
        throw "PostgreSQL test port could not be resolved."
    }
    $postgresPort = ($binding.Trim() -split ":")[-1]
    $env:LEGAL_ASSISTANT_TEST_BOOTSTRAP_DATABASE_URL = "postgresql+psycopg://postgres:$bootstrapPassword@127.0.0.1:$postgresPort/legal_assistant_test"
    $env:LEGAL_ASSISTANT_TEST_MIGRATION_DATABASE_URL = "postgresql+psycopg://legal_owner:$ownerPassword@127.0.0.1:$postgresPort/legal_assistant_test"
    $env:LEGAL_ASSISTANT_TEST_DATABASE_URL = "postgresql+psycopg://legal_app:$appPassword@127.0.0.1:$postgresPort/legal_assistant_test"

    $redisBinding = Invoke-DockerCompose @("-f", $composeFile, "--project-name", $projectName, "port", "redis-test", "6379")
    if ($script:DOCKER_EXIT -ne 0 -or -not $redisBinding) {
        throw "Redis test port could not be resolved."
    }
    $redisPort = ($redisBinding.Trim() -split ":")[-1]
    $env:LEGAL_ASSISTANT_TEST_REDIS_URL = "redis://127.0.0.1:$redisPort/0"
    # The pytest process itself dispatches through Celery; point its broker at
    # the disposable Redis and disable eager mode so real broker delivery is
    # exercised end to end.
    $env:LEGAL_ASSISTANT_CELERY_BROKER_URL = $env:LEGAL_ASSISTANT_TEST_REDIS_URL
    $env:LEGAL_ASSISTANT_CELERY_TASK_ALWAYS_EAGER = "false"

    & "backend\.venv\Scripts\python.exe" -m pytest `
        backend\tests\test_orchestrator_worker_integration.py `
        -q
    if ($LASTEXITCODE -ne 0) { throw "Orchestrator worker integration tests failed with exit code $LASTEXITCODE." }
}
catch {
    $primaryError = $_
}
finally {
    try {
        $null = Invoke-DockerCompose @("-f", $composeFile, "--project-name", $projectName, "down", "--volumes", "--remove-orphans")
        $cleanupExitCode = $script:DOCKER_EXIT
    }
    catch {
        $cleanupExitCode = 1
        $cleanupError = $_
    }
    if (Test-Path -LiteralPath $failpointsFile) {
        Remove-Item -LiteralPath $failpointsFile -Force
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
