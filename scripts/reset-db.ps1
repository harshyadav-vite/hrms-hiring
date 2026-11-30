<#
.SYNOPSIS
  Drop and recreate a database, then migrate and seed it. Seed commands run only if they exist yet.
.PARAMETER Name
  Database name (default: DB_NAME from this checkout's .env). 'hrms' is refused from a worktree.
#>
[CmdletBinding()]
param([string]$Name)
. (Join-Path $PSScriptRoot "_common.ps1")
Assert-Venv

$envMap = Get-DotEnv (Join-Path $script:RepoRoot ".env")
if (-not $Name) { $Name = if ($envMap["DB_NAME"]) { $envMap["DB_NAME"] } else { "hrms" } }
if ($Name -notmatch '^[a-z][a-z0-9_]*$') { throw "Database name must be lower-case letters, digits and underscores." }
if ($Name -eq "hrms" -and $script:IsWorktree) {
    throw "Refusing to reset the shared 'hrms' database from a worktree. Use -Name hrms_<unit> (see DB_NAME in .env)."
}
$password = $envMap["DB_PASSWORD"]
if (-not $password) { $password = $env:HRMS_DB_PASSWORD }
if (-not $password) { throw "DB_PASSWORD is not set in .env (and HRMS_DB_PASSWORD is empty)." }
$dbHost = if ($envMap["DB_HOST"]) { $envMap["DB_HOST"] } else { "localhost" }
$dbPort = if ($envMap["DB_PORT"]) { $envMap["DB_PORT"] } else { "5432" }
$psql = Join-Path $script:PgBin "psql.exe"

$env:PGPASSWORD = $password
try {
    Write-Host "Recreating database '$Name' on ${dbHost}:$dbPort"
    Invoke-Native $psql @("-h", $dbHost, "-p", $dbPort, "-U", "postgres", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-q",
        "-c", "DROP DATABASE IF EXISTS $Name WITH (FORCE)", "-c", "CREATE DATABASE $Name ENCODING 'UTF8'")
} finally { Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue }

# Point Django at that database for this run (process environment wins over .env).
$env:DB_NAME = $Name
$serverDir = Join-Path $script:RepoRoot "server"
try {
    $commands = Get-ManagementCommands $script:VenvPython $serverDir
    Push-Location $serverDir
    try {
        Invoke-Native $script:VenvPython @("manage.py", "migrate", "--noinput")
        Invoke-Native $script:VenvPython @("manage.py", "createcachetable")
        # Order from CONTRACTS section 12.6; each is run only if it exists.
        foreach ($cmd in @("sync_beat_schedules", "seed_companies", "seed_employment_types",
                           "seed_email_templates", "seed_offer_templates", "bootstrap_technical_admin")) {
            if ($commands -contains $cmd) {
                Write-Host "== $cmd"
                Invoke-Native $script:VenvPython @("manage.py", $cmd)
            } else {
                Write-Host "== $cmd (not available yet, skipped)"
            }
        }
    } finally { Pop-Location }
} finally {
    Remove-Item Env:\DB_NAME -ErrorAction SilentlyContinue
}
Write-Host "Database '$Name' is ready." -ForegroundColor Green
