<#
.SYNOPSIS
  Create or update the shared Python venv at <ROOT>\hrms\server\.venv from requirements-dev.txt
  plus requirements-beat.txt (installed with --no-deps).
  All worktrees use this one venv.
#>
[CmdletBinding()]
param()
. (Join-Path $PSScriptRoot "_common.ps1")

if (-not (Test-Path $script:VenvPython)) {
    Write-Host "Creating venv at $script:VenvDir"
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) { Invoke-Native $py.Source @("-3.12", "-m", "venv", $script:VenvDir) }
    else { Invoke-Native "python" @("-m", "venv", $script:VenvDir) }
}
Invoke-Native $script:VenvPython @("-m", "pip", "install", "--quiet", "--upgrade", "pip")
$req = Join-Path $script:RepoRoot "server\requirements-dev.txt"
Invoke-Native $script:VenvPython @("-m", "pip", "install", "--quiet", "-r", $req)
# django-celery-beat is pinned in its own file: its metadata caps Django below 6.1, so pip would refuse to
# resolve it with Django 6.1 (see server\requirements-beat.txt). Its dependencies are in requirements.txt.
$beat = Join-Path $script:RepoRoot "server\requirements-beat.txt"
Invoke-Native $script:VenvPython @("-m", "pip", "install", "--quiet", "--no-deps", "-r", $beat)
Write-Host "Venv ready: $script:VenvPython"
