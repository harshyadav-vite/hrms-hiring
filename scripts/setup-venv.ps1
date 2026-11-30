<#
.SYNOPSIS
  Create or update the shared Python venv at <ROOT>\hrms\server\.venv from requirements-dev.txt.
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
Write-Host "Venv ready: $script:VenvPython"
