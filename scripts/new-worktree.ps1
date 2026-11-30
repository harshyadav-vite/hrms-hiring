<#
.SYNOPSIS
  Create (or reuse) a unit worktree with its own .env: DB, Celery key prefix, ports and mail folder.
.EXAMPLE
  scripts\new-worktree.ps1 -Unit U07 -Slug requisitions
.PARAMETER SkipNpm
  Do not run 'npm ci' in client\.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][ValidatePattern('^U\d{2}$')][string]$Unit,
    [Parameter(Mandatory = $true)][ValidatePattern('^[a-z0-9][a-z0-9-]*$')][string]$Slug,
    [switch]$SkipNpm
)
. (Join-Path $PSScriptRoot "_common.ps1")

$nn = [int]$Unit.Substring(1)
$branch = "unit/$Unit-$Slug"
$worktree = Join-Path (Join-Path $script:Root ".worktrees") $Unit
$mainEnv = Join-Path $script:MainRepo ".env"
if (-not (Test-Path $mainEnv)) { throw "Main .env not found at $mainEnv. Run scripts\make-env.ps1 in the main checkout first." }

if (Test-Path $worktree) {
    Write-Host "Worktree exists, reusing: $worktree"
} else {
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $worktree) | Out-Null
    $exists = & git -C $script:MainRepo branch --list $branch
    if ("$exists".Trim()) { Invoke-Native "git" @("-C", $script:MainRepo, "worktree", "add", $worktree, $branch) }
    else { Invoke-Native "git" @("-C", $script:MainRepo, "worktree", "add", $worktree, "-b", $branch) }
}

# Worktree .env = main .env with the isolation overrides (CONTRACTS section 1.1). Values are never printed.
$overrides = @{
    "DB_NAME"           = ("hrms_u{0:00}" -f $nn)
    "CELERY_KEY_PREFIX" = ("u{0:00}" -f $nn)
    "DJANGO_PORT"       = [string](8100 + $nn)
    "VITE_PORT"         = [string](5200 + $nn)
    "MAIL_TRANSPORT"    = "file"
    "MAIL_FILE_DIR"     = (Join-Path $worktree ".mail")
    "PUBLIC_URL"        = ("http://localhost:{0}" -f (5200 + $nn))
}
$seen = @{}
$out = foreach ($line in Get-Content -LiteralPath $mainEnv) {
    if ($line -match '^([A-Z0-9_]+)=') {
        $key = $Matches[1]
        if ($overrides.ContainsKey($key)) { $seen[$key] = $true; "$key=$($overrides[$key])"; continue }
    }
    $line
}
foreach ($k in $overrides.Keys) { if (-not $seen.ContainsKey($k)) { $out += "$k=$($overrides[$k])" } }
[System.IO.File]::WriteAllLines((Join-Path $worktree ".env"), [string[]]$out, (New-Object System.Text.UTF8Encoding($false)))
Write-Host (".env written for $Unit (DB hrms_u{0:00}, API port {1}, client port {2})" -f $nn, (8100 + $nn), (5200 + $nn))

if (-not $SkipNpm) {
    $client = Join-Path $worktree "client"
    if (Test-Path (Join-Path $client "package-lock.json")) {
        Push-Location $client
        try { Invoke-Native "npm.cmd" @("ci", "--no-audit", "--no-fund") } finally { Pop-Location }
    } else { Write-Host "client\package-lock.json not found in this branch; skipping npm ci." }
}
Write-Host "Ready: $worktree  (branch $branch)"
Write-Host "Next: cd $worktree ; scripts\reset-db.ps1 -Name hrms_u$('{0:00}' -f $nn)   (only if you need a dev database)"
