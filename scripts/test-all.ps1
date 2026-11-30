<#
.SYNOPSIS
  Server and client checks plus "no model change without a migration" for the current checkout.
#>
[CmdletBinding()]
param()
. (Join-Path $PSScriptRoot "_common.ps1")
Assert-Venv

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
