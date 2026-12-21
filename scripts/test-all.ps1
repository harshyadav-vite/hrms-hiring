<#
.SYNOPSIS
  Server and client checks plus "no model change without a migration" for the current checkout.
#>
[CmdletBinding()]
param()
. (Join-Path $PSScriptRoot "_common.ps1")
Assert-Venv

# The server tests need PostgreSQL, and anything that builds a Celery producer needs Redis: without
# Redis a connection retry never ends and the run hangs, so stop here with a clear message instead.
foreach ($service in @(@{ Name = "PostgreSQL"; Port = 5432 }, @{ Name = "Redis"; Port = 6379 })) {
    if (-not (Test-Port $service.Port)) {
        Write-Host ("{0} is not listening on 127.0.0.1:{1}. Start the local stack first (scripts\dev-up.ps1), then run test-all again." -f $service.Name, $service.Port) -ForegroundColor Red
        exit 1
    }
}

& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "test-server.ps1")
if ($LASTEXITCODE -ne 0) { exit 1 }
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "test-client.ps1")
if ($LASTEXITCODE -ne 0) { exit 1 }

Push-Location (Join-Path $script:RepoRoot "server")
try {
    Write-Host "== makemigrations --check --dry-run"
    Invoke-Native $script:VenvPython @("manage.py", "makemigrations", "--check", "--dry-run")
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally { Pop-Location }
Write-Host "All checks passed." -ForegroundColor Green
