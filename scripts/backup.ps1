<#
.SYNOPSIS
  Take an encrypted backup of this checkout's database now (the same code as the nightly Celery job).
  The file goes to BACKUP_DIR from .env (D:\HRMS-backups by default). The passphrase is read from .env.
#>
[CmdletBinding()]
param()
. (Join-Path $PSScriptRoot "_common.ps1")
Assert-Venv
Push-Location (Join-Path $script:RepoRoot "server")
try { Invoke-Native $script:VenvPython @("manage.py", "backup_now") }
catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
finally { Pop-Location }
