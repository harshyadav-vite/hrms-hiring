<#
.SYNOPSIS
  Create .env from .env.example and generate the secrets. Never prints a secret, except the one-time
  ENCRYPTION_KEYS notice (C13).
.PARAMETER DbPassword
  PostgreSQL password. Falls back to the HRMS_DB_PASSWORD environment variable.
.PARAMETER Force
  Regenerate secrets in an existing .env (DANGEROUS: old ENCRYPTION_KEYS are lost unless you kept them).
.PARAMETER RepoRoot
  Checkout to write .env into (default: the checkout this script lives in).
.PARAMETER NoKeyNotice
  Do not display ENCRYPTION_KEYS (use when output is captured by an agent or a log). The key is only in .env.
#>
[CmdletBinding()]
param(
    [string]$DbPassword,
    [switch]$Force,
    [string]$RepoRoot,
    [switch]$NoKeyNotice
)
$ErrorActionPreference = "Stop"

if (-not $RepoRoot) { $RepoRoot = Split-Path -Parent $PSScriptRoot }
$Root = Split-Path -Parent $RepoRoot
# When this repo is a worktree (<ROOT>\.worktrees\Unn) the local-stack is two levels up.
if ((Split-Path -Leaf (Split-Path -Parent $RepoRoot)) -eq ".worktrees") { $Root = Split-Path -Parent (Split-Path -Parent $RepoRoot) }
$EnvFile = Join-Path $RepoRoot ".env"
$Example = Join-Path (Split-Path -Parent $PSScriptRoot) ".env.example"

if ((Test-Path $EnvFile) -and -not $Force) {
    Write-Host ".env already exists. Nothing changed (use -Force to regenerate secrets)."
    return
}
if (-not (Test-Path $Example)) { throw ".env.example not found at $Example" }

function New-RandomBytes([int]$n) {
    $b = New-Object byte[] $n
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($b)
    $rng.Dispose()
    return , $b
}
function ConvertTo-UrlSafeBase64([byte[]]$bytes) {
    return [Convert]::ToBase64String($bytes).Replace("+", "-").Replace("/", "_")
}
function New-Token([int]$n) {
    return (ConvertTo-UrlSafeBase64 (New-RandomBytes $n)).TrimEnd("=")
}

$password = $DbPassword
if (-not $password) { $password = $env:HRMS_DB_PASSWORD }
if (-not $password) { Write-Warning "DB_PASSWORD left empty: pass -DbPassword or set HRMS_DB_PASSWORD, then edit .env." }

$fernet = ConvertTo-UrlSafeBase64 (New-RandomBytes 32)   # a Fernet key is 32 urlsafe-base64 bytes (with padding)
$values = @{
    "DJANGO_SECRET_KEY"            = (New-Token 64)
    "JWT_SIGNING_KEY"              = (New-Token 48)
    "HMAC_KEY"                     = (ConvertTo-UrlSafeBase64 (New-RandomBytes 32))
    "ENCRYPTION_KEYS"              = $fernet
    "BACKUP_ENCRYPTION_PASSPHRASE" = (New-Token 32)
    "DB_PASSWORD"                  = $password
    "SOFFICE_PATH"                 = (Join-Path $Root "local-stack\libreoffice\program\soffice.com")
    "PG_DUMP_PATH"                 = (Join-Path $Root "local-stack\pgsql\bin\pg_dump.exe")
    "PG_RESTORE_PATH"              = (Join-Path $Root "local-stack\pgsql\bin\pg_restore.exe")
    "LOG_FILE_DIR"                 = (Join-Path $Root "local-stack\logs")
    "BACKUP_DIR"                   = "D:\HRMS-backups"
}

$lines = Get-Content -LiteralPath $Example
$out = foreach ($line in $lines) {
    if ($line -match '^([A-Z0-9_]+)=(.*)$' -and $values.ContainsKey($Matches[1])) {
        "$($Matches[1])=$($values[$Matches[1]])"
    } else { $line }
}
# UTF-8 without BOM so python-dotenv reads the first key cleanly
[System.IO.File]::WriteAllLines($EnvFile, [string[]]$out, (New-Object System.Text.UTF8Encoding($false)))

Write-Host ".env created at $EnvFile"
Write-Host ""
Write-Host "IMPORTANT (C13): ENCRYPTION_KEYS was generated into .env. Store a copy somewhere separate."
Write-Host "If it is lost, encrypted data (SMTP passwords, restricted details) cannot be recovered."
if ($NoKeyNotice) {
    Write-Host "The key was not displayed (-NoKeyNotice). Copy the ENCRYPTION_KEYS line out of .env and store it separately."
} else {
    Write-Host "  ENCRYPTION_KEYS=$fernet"
    Write-Host "This is shown only once."
}
