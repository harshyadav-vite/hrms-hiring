<#
.SYNOPSIS
  Stop this checkout's Django, Celery worker, beat and Vite (started by dev-up.ps1).
.PARAMETER IncludeInfra
  Also stop the shared Redis and PostgreSQL (other worktrees may be using them).
#>
[CmdletBinding()]
param([switch]$IncludeInfra)
. (Join-Path $PSScriptRoot "_common.ps1")

$unit = $script:UnitName
Write-Host "Stopping application services ($unit)"
foreach ($svc in @("vite", "beat", "worker", "django")) { Stop-Bg "$unit-$svc" }

if ($IncludeInfra) {
    Write-Host "Stopping shared services"
    Stop-Bg "redis"
    $pgCtl = Join-Path $script:PgBin "pg_ctl.exe"
    if (Test-Path (Join-Path $script:PgData "postmaster.pid")) {
        & $pgCtl stop -D $script:PgData -m fast -w -t 30
        Write-Host "  postgres stopped"
    } else { Write-Host "  postgres not running" }
}
