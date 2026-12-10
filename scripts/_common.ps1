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
$script:PgData = Join-Path $script:LocalStack "pgdata"
$script:RedisConf = Join-Path $script:LocalStack "redis.conf"
$script:RunDir = Join-Path $script:LocalStack "run"
$script:UnitName = if ($script:IsWorktree) { Split-Path -Leaf $script:RepoRoot } else { "main" }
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

# --- Local-stack helpers ------------------------------------------------------------------------
function Get-RedisServerExe {
    $hit = Get-ChildItem -Path (Join-Path $script:LocalStack "redis") -Recurse -Filter "redis-server.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $hit) { throw "redis-server.exe not found under $script:LocalStack\redis" }
    return $hit.FullName
}

function Test-Port([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        return ($iar.AsyncWaitHandle.WaitOne(500) -and $client.Connected)
    } catch { return $false } finally { $client.Close() }
}

function Wait-Port([int]$Port, [int]$Seconds = 30) {
    $until = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $until) {
        if (Test-Port $Port) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Get-PidFile([string]$Name) { return (Join-Path $script:RunDir "$Name.pid") }

function Test-BgRunning([string]$Name) {
    $file = Get-PidFile $Name
    if (-not (Test-Path $file)) { return $false }
    $procId = [int](Get-Content -LiteralPath $file -TotalCount 1)
    return [bool](Get-Process -Id $procId -ErrorAction SilentlyContinue)
}

function Start-Bg([string]$Name, [string]$Exe, [string[]]$Arguments, [string]$WorkDir) {
    # Minimised background process; writes <run>\<Name>.pid and <Name>.out / .err logs.
    if (Test-BgRunning $Name) { Write-Host "  $Name already running"; return }
    New-Item -ItemType Directory -Force -Path $script:RunDir | Out-Null
    $p = Start-Process -FilePath $Exe -ArgumentList $Arguments -WorkingDirectory $WorkDir `
        -WindowStyle Minimized -PassThru `
        -RedirectStandardOutput (Join-Path $script:RunDir "$Name.out") `
        -RedirectStandardError (Join-Path $script:RunDir "$Name.err")
    Set-Content -LiteralPath (Get-PidFile $Name) -Value $p.Id
    Write-Host "  $Name started (pid $($p.Id))"
}

function Stop-Bg([string]$Name) {
    $file = Get-PidFile $Name
    if (-not (Test-Path $file)) { Write-Host "  ${Name}: no pid file (not started by dev-up)"; return }
    $procId = [int](Get-Content -LiteralPath $file -TotalCount 1)
    if (Get-Process -Id $procId -ErrorAction SilentlyContinue) {
        # whole tree (runserver reloader, vite); through cmd so a child that already exited cannot
        # raise a NativeCommandError record in Windows PowerShell
        & cmd.exe /c "taskkill.exe /PID $procId /T /F >nul 2>&1"
        Write-Host "  $Name stopped"
    } else { Write-Host "  $Name was not running" }
    Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
}

function Get-ManagementCommands([string]$Python, [string]$ServerDir) {
    # Names of the manage.py commands that exist right now (seed commands arrive in W0-W2).
    Push-Location $ServerDir
    try {
        $out = & $Python manage.py help --commands 2>$null
        return @($out | ForEach-Object { "$_".Trim() })
    } finally { Pop-Location }
}
