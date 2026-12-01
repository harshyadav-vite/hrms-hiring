<#
.SYNOPSIS
  Restore an encrypted backup into a SCRATCH database (restore drill). Refuses the live database
  unless -IKnow and -Replace are both given.
.EXAMPLE
  scripts\restore.ps1 -File D:\HRMS-backups\hrms-2026-12-01-0200.dump.enc -TargetDb hrms_restore_check
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$File,
    [Parameter(Mandatory = $true)][string]$TargetDb,
    [switch]$IKnow,
    [switch]$Replace
)
. (Join-Path $PSScriptRoot "_common.ps1")
Assert-Venv
$extra = @()
if ($IKnow) { $extra += "--i-know" }
if ($Replace) { $extra += "--replace" }
Push-Location (Join-Path $script:RepoRoot "server")
try { Invoke-Native $script:VenvPython (@("manage.py", "restore_backup", $File, "--target-db", $TargetDb) + $extra) }
catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
finally { Pop-Location }
