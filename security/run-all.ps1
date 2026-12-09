<#
.SYNOPSIS
  Re-run every U32 security scan in this checkout and rebuild security/reports/tools-summary.json.
.DESCRIPTION
  1. security\run-static.ps1  (C1: bandit, semgrep, pip-audit, npm audit, gitleaks)
  2. Dev stack for ZAP: reset-db hrms_u32, dev-up, demo seed, ZAP daemon on 127.0.0.1:8090,
     security\zap\run-zap.ps1 (C2: baseline + API scan), ZAP shutdown, dev-down.
  3. security\summarize.py builds tools-summary.json (C3).
  Logs go to local-stack\run\u32-*.log. Only processes started by this script are stopped.
  Prerequisite: the semgrep rules in security\semgrep\rules already exist (committed). Network is not needed
  for scanning; pip-audit and npm audit query their advisory services.
.PARAMETER SkipZap
  Run only the static scans and the summary (C1 and C3).
#>
[CmdletBinding()]
param([switch]$SkipZap)
$ErrorActionPreference = "Continue"
$repo = Resolve-Path (Join-Path $PSScriptRoot "..")
$stack = if ($env:HRMS_LOCAL_STACK) { $env:HRMS_LOCAL_STACK } else { "D:\HRMS-Hiring_module\local-stack" }
$logs = Join-Path $stack "run"
$serverPy = "D:\HRMS-Hiring_module\hrms\server\.venv\Scripts\python.exe"
Push-Location $repo
try {
    Write-Host "== C1 static and dependency scans"
    powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "run-static.ps1") *> (Join-Path $logs "u32-static.log")

    if (-not $SkipZap) {
        Write-Host "== C2 dev stack, demo seed, ZAP"
        powershell -ExecutionPolicy Bypass -File (Join-Path $repo "scripts\reset-db.ps1") -Name hrms_u32 *> (Join-Path $logs "u32-resetdb.log")
        powershell -ExecutionPolicy Bypass -File (Join-Path $repo "scripts\dev-up.ps1") *> (Join-Path $logs "u32-devup.log")
        Push-Location (Join-Path $repo "server")
        & $serverPy -I ..\security\zap\seed_u32.py *> (Join-Path $logs "u32-seed.log")
        Pop-Location

        $zapDir = Join-Path $stack "tools\zap\ZAP_2.17.1"
        $jre = Join-Path $stack "tools\jre\jdk-25.0.5.1+2-jre"
        $env:JAVA_HOME = $jre
        $env:PATH = "$jre\bin;" + $env:PATH
        $zap = Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "`"$zapDir\zap.bat`" -daemon -port 8090 -host 127.0.0.1 -dir `"$stack\tools\zap\zap-home`" -config api.disablekey=true" `
            -WorkingDirectory $zapDir -WindowStyle Minimized -PassThru `
            -RedirectStandardOutput (Join-Path $logs "u32-zap.log") -RedirectStandardError (Join-Path $logs "u32-zap.err.log")
        $up = $false
        for ($i = 0; $i -lt 120 -and -not $up; $i++) {
            Start-Sleep -Seconds 5
            try { if ((Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8090/JSON/core/view/version/" -TimeoutSec 5).Content -match "version") { $up = $true } } catch { }
        }
        try {
            if (-not $up) { throw "ZAP did not start (see u32-zap.err.log)" }
            powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "zap\run-zap.ps1") *> (Join-Path $logs "u32-zap-run.log")
        } finally {
            & $serverPy -I (Join-Path $PSScriptRoot "zap\zap_run.py") shutdown *> $null
            powershell -ExecutionPolicy Bypass -File (Join-Path $repo "scripts\dev-down.ps1") *> (Join-Path $logs "u32-devdown.log")
        }
    }

    Write-Host "== C3 summary"
    & $serverPy -I (Join-Path $PSScriptRoot "summarize.py")
} finally {
    Pop-Location
}
