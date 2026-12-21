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
# Ports come from the environment, then this checkout's .env (DB_PORT, the port of CELERY_BROKER_URL);
# the defaults are 5432 and 6379.
$envMap = Get-DotEnv (Join-Path $script:RepoRoot ".env")
function Get-ServicePort([string]$Name, [int]$Default) {
    $raw = [Environment]::GetEnvironmentVariable($Name)
    if (-not $raw) { $raw = $envMap[$Name] }
    $port = 0
    if ($raw -and [int]::TryParse($raw.Trim(), [ref]$port) -and $port -gt 0) { return $port }
    return $Default
}
$redisPort = 6379
$brokerUrl = [Environment]::GetEnvironmentVariable("CELERY_BROKER_URL")
if (-not $brokerUrl) { $brokerUrl = $envMap["CELERY_BROKER_URL"] }
if ($brokerUrl -match '^redis://(?:[^/@]*@)?[^/:]*:(\d+)') { $redisPort = [int]$Matches[1] }
foreach ($service in @(@{ Name = "PostgreSQL"; Port = (Get-ServicePort "DB_PORT" 5432) }, @{ Name = "Redis"; Port = $redisPort })) {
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
