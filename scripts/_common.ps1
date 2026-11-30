# Shared helpers, dot-sourced by the other scripts. PowerShell 5.1 compatible.
$ErrorActionPreference = "Stop"

# The checkout this script lives in (main checkout or a worktree).
$script:RepoRoot = Split-Path -Parent $PSScriptRoot
$parent = Split-Path -Parent $script:RepoRoot
if ((Split-Path -Leaf $parent) -eq ".worktrees") {
    $script:IsWorktree = $true
    $script:Root = Split-Path -Parent $parent                 # D:\HRMS-Hiring_module
    $script:MainRepo = Join-Path $script:Root "hrms"
} else {
    $script:IsWorktree = $false
    $script:Root = $parent
    $script:MainRepo = $script:RepoRoot
}
$script:LocalStack = Join-Path $script:Root "local-stack"
$script:PgBin = Join-Path $script:LocalStack "pgsql\bin"
# One Python venv shared by every worktree.
$script:VenvDir = Join-Path $script:MainRepo "server\.venv"
$script:VenvPython = Join-Path $script:VenvDir "Scripts\python.exe"

function Get-DotEnv([string]$Path) {
    $map = @{}
    if (Test-Path -LiteralPath $Path) {
        foreach ($line in Get-Content -LiteralPath $Path) {
            if ($line -match '^\s*([A-Za-z0-9_]+)\s*=(.*)$') { $map[$Matches[1]] = $Matches[2].Trim() }
        }
    }
    return $map
}

function Assert-Venv {
    if (-not (Test-Path $script:VenvPython)) {
        throw "Python venv not found at $script:VenvDir. Run scripts\setup-venv.ps1 first."
    }
}

function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    # Runs a native command, lets its output through, and throws on a non-zero exit code.
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "'$([IO.Path]::GetFileName($Exe)) $($Arguments -join ' ')' failed with exit code $LASTEXITCODE" }
}
