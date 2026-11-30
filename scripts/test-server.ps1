<#
.SYNOPSIS
  ruff check, lint-imports and pytest for server/ of the current checkout.
.EXAMPLE
  scripts\test-server.ps1 apps\requisitions
#>
[CmdletBinding()]
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Path)
. (Join-Path $PSScriptRoot "_common.ps1")
Assert-Venv
$scripts = Join-Path $script:VenvDir "Scripts"
Push-Location (Join-Path $script:RepoRoot "server")
try {
    Write-Host "== ruff check"
    Invoke-Native (Join-Path $scripts "ruff.exe") @("check", ".")
    Write-Host "== lint-imports"
    Invoke-Native (Join-Path $scripts "lint-imports.exe") @()
    Write-Host "== pytest $($Path -join ' ')"
    Invoke-Native $script:VenvPython (@("-m", "pytest") + @($Path | Where-Object { $_ }))
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally { Pop-Location }
