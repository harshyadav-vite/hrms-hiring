<#
.SYNOPSIS
  tsc -b, eslint and vitest run for client/ of the current checkout.
.EXAMPLE
  scripts\test-client.ps1 requisitions
#>
[CmdletBinding()]
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Pattern)
. (Join-Path $PSScriptRoot "_common.ps1")
$client = Join-Path $script:RepoRoot "client"
if (-not (Test-Path (Join-Path $client "node_modules"))) {
    Write-Host "client\node_modules is missing: run 'npm ci' in client\ first." -ForegroundColor Red
    exit 1
}
Push-Location $client
try {
    Write-Host "== tsc -b"
    Invoke-Native "npx.cmd" @("tsc", "-b")
    Write-Host "== eslint"
    Invoke-Native "npx.cmd" @("eslint", ".")
    Write-Host "== vitest run $($Pattern -join ' ')"
    Invoke-Native "npx.cmd" (@("vitest", "run") + @($Pattern | Where-Object { $_ }))
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally { Pop-Location }
