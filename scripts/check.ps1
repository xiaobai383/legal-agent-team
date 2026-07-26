$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot

Push-Location $projectRoot
try {
    & "backend\.venv\Scripts\python.exe" -m pytest backend\tests -q
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    & "$PSScriptRoot\test-db.ps1"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Push-Location frontend
    try {
        npm test
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        npm run build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        npm audit
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    finally {
        Pop-Location
    }

    & "backend\.venv\Scripts\python.exe" -m pytest legal_agent_team\test_blackboard.py legal_agent_team\test_e2e_blackboard.py -q
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    & "$PSScriptRoot\smoke.ps1"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    Pop-Location
}
