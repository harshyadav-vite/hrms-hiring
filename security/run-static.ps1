<#
.SYNOPSIS
  C1 static and dependency scans: bandit, semgrep (local rules), pip-audit, npm audit (client, e2e), gitleaks.
  Raw outputs go to security/reports/<tool>.json. Triage is manual, in security/reports/triage.md.
.NOTES
  Tools live in the local-stack folder (see local-stack/TOOLS.md). Override with $env:HRMS_LOCAL_STACK.
  Non-zero exit codes from scanners mean "findings exist", so they are recorded, not treated as script errors.
  Semgrep rules are stored in security/semgrep/rules (fetched once from the semgrep registry, see security/README.md).
#>
[CmdletBinding()]
param()
$ErrorActionPreference = "Continue"
$repo = Resolve-Path (Join-Path $PSScriptRoot "..")
$stack = if ($env:HRMS_LOCAL_STACK) { $env:HRMS_LOCAL_STACK } else { "D:\HRMS-Hiring_module\local-stack" }
$tools = Join-Path $stack "tools"
$venv = Join-Path $tools "venv\Scripts"
$bandit = Join-Path $venv "bandit.exe"
$semgrep = Join-Path $venv "semgrep.exe"
$pipAudit = Join-Path $venv "pip-audit.exe"
$gitleaks = Join-Path $tools "gitleaks\gitleaks.exe"
$reports = Join-Path $repo "security\reports"
New-Item -ItemType Directory -Force -Path $reports | Out-Null
Push-Location $repo
$results = [ordered]@{}
function Invoke-NpmAudit([string]$flags, [string]$outFile) {
    cmd /c "npm audit $flags --json > `"$outFile`""
    return $LASTEXITCODE
}
try {
    Write-Host "== bandit"
    & $bandit -r server -x "*/tests/*,*/migrations/*" -f json -o (Join-Path $reports "bandit.json") --quiet
    $results.bandit = $LASTEXITCODE

    Write-Host "== semgrep (local rules)"
    & $semgrep scan --metrics=off --disable-version-check --config (Join-Path $repo "security\semgrep\rules") `
        --json -o (Join-Path $reports "semgrep.json") --quiet server client/src
    $results.semgrep = $LASTEXITCODE

    Write-Host "== pip-audit (server/requirements.txt)"
    & $pipAudit -r (Join-Path $repo "server\requirements.txt") -f json -o (Join-Path $reports "pip-audit.json")
    $results.pip_audit = $LASTEXITCODE

    # django-celery-beat is pinned in its own file (its metadata caps Django below 6.1, so pip cannot resolve it
    # next to Django 6.1); its dependencies are already in requirements.txt, so no resolution is needed (U40).
    Write-Host "== pip-audit (server/requirements-beat.txt, --no-deps)"
    & $pipAudit -r (Join-Path $repo "server\requirements-beat.txt") --no-deps --disable-pip -f json -o (Join-Path $reports "pip-audit-beat.json")
    $results.pip_audit_beat = $LASTEXITCODE

    Write-Host "== npm audit --omit=dev (client)"
    Push-Location (Join-Path $repo "client")
    $results.npm_audit_client_prod = Invoke-NpmAudit "--omit=dev" (Join-Path $reports "npm-audit-client-prod.json")
    Write-Host "== npm audit (client, full)"
    $results.npm_audit_client = Invoke-NpmAudit "" (Join-Path $reports "npm-audit-client.json")
    Pop-Location

    Write-Host "== npm audit --omit=dev (e2e)"
    Push-Location (Join-Path $repo "e2e")
    $results.npm_audit_e2e_prod = Invoke-NpmAudit "--omit=dev" (Join-Path $reports "npm-audit-e2e-prod.json")
    Write-Host "== npm audit (e2e, full)"
    $results.npm_audit_e2e = Invoke-NpmAudit "" (Join-Path $reports "npm-audit-e2e.json")
    Pop-Location

    Write-Host "== gitleaks (full git history, redacted)"
    & $gitleaks detect --source $repo --redact --report-format json --report-path (Join-Path $reports "gitleaks.json") `
        --config (Join-Path $repo ".gitleaks.toml") --no-banner --exit-code 0
    $results.gitleaks = $LASTEXITCODE
} finally {
    Pop-Location
}
$results.GetEnumerator() | ForEach-Object { Write-Host ("exit {0}: {1}" -f $_.Key, $_.Value) }
