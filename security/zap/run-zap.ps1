<#
.SYNOPSIS
  C2: ZAP baseline (SPA origin) and API scan (dev OpenAPI, authenticated pass + public pass) against the
  running localhost dev stack of this checkout. Assumes ZAP is already running in daemon mode on 127.0.0.1:8090
  and that the stack is up (scripts\dev-up.ps1) with demo data (security\zap\seed_u32.py).
  The staff token is fetched into an environment variable for this process only and cleared afterwards.
.NOTES
  Start ZAP:  see security/README.md (zap.bat -daemon -port 8090 -host 127.0.0.1 -dir <zap-home> -config api.disablekey=true)
  Stop ZAP:   python -I security\zap\zap_run.py shutdown
#>
[CmdletBinding()]
param([switch]$SkipBaseline)
$ErrorActionPreference = "Stop"
$repo = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$serverPy = "D:\HRMS-Hiring_module\hrms\server\.venv\Scripts\python.exe"
$envFile = Join-Path $repo ".env"
$map = @{}
Get-Content $envFile | ForEach-Object {
    if ($_ -match '^\s*([A-Z_]+)=(.*)$') { $map[$matches[1]] = $matches[2].Trim() }
}
$djangoPort = if ($map["DJANGO_PORT"]) { $map["DJANGO_PORT"] } else { "8000" }
$vitePort = if ($map["VITE_PORT"]) { $map["VITE_PORT"] } else { "5173" }
$apiBase = "http://localhost:$djangoPort"
$spaBase = "http://localhost:$vitePort"
Push-Location $repo
try {
    if (-not $SkipBaseline) {
        Write-Host "== baseline (SPA $spaBase)"
        & $serverPy -I security\zap\zap_run.py baseline --target $spaBase
        if ($LASTEXITCODE -ne 0) { throw "baseline failed" }
    }

    Write-Host "== fetch staff token (kept in env var only)"
    $env:HRMS_U32_TOKEN = (& $serverPy -I security\zap\fetch_token.py $apiBase)
    if ($LASTEXITCODE -ne 0 -or -not $env:HRMS_U32_TOKEN) { throw "token fetch failed" }
    Write-Host "== api scan ($apiBase)"
    & $serverPy -I security\zap\zap_run.py api --target $apiBase --api-prefix "/api/v1" --schema "$apiBase/api/schema"
    if ($LASTEXITCODE -ne 0) { throw "api scan failed" }
} finally {
    Remove-Item Env:\HRMS_U32_TOKEN -ErrorAction SilentlyContinue
    Pop-Location
}
