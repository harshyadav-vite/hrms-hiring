<#
.SYNOPSIS
  Start the dev stack for this checkout: PostgreSQL and Redis (shared, started once), then Django,
  Celery worker, Celery beat and Vite as minimised background processes (PID files and logs in
  <ROOT>\local-stack\run). Already-running services are left alone.
.PARAMETER NoClient
  Skip Vite.
#>
[CmdletBinding()]
param([switch]$NoClient)
. (Join-Path $PSScriptRoot "_common.ps1")
Assert-Venv

$envMap = Get-DotEnv (Join-Path $script:RepoRoot ".env")
if (-not $envMap.ContainsKey("DB_NAME")) { throw ".env not found or incomplete: run scripts\make-env.ps1 first." }
$djangoPort = if ($envMap["DJANGO_PORT"]) { [int]$envMap["DJANGO_PORT"] } else { 8000 }
$dbPort = if ($envMap["DB_PORT"]) { [int]$envMap["DB_PORT"] } else { 5432 }
$dbName = $envMap["DB_NAME"]
$serverDir = Join-Path $script:RepoRoot "server"
$clientDir = Join-Path $script:RepoRoot "client"
$unit = $script:UnitName
New-Item -ItemType Directory -Force -Path $script:RunDir | Out-Null

Write-Host "Shared services"
# PostgreSQL
if (Test-Port $dbPort) { Write-Host "  postgres already running (port $dbPort)" }
else {
    $pgCtl = Join-Path $script:PgBin "pg_ctl.exe"
    Invoke-Native $pgCtl @("start", "-D", $script:PgData, "-l", (Join-Path $script:RunDir "postgres.log"),
        "-o", "-p $dbPort -c listen_addresses=localhost", "-w", "-t", "30")
    Write-Host "  postgres started"
}
# Redis (Celery broker only)
if (Test-Port 6379) { Write-Host "  redis already running (port 6379)" }
else {
    # The msys2 build reads an absolute Windows path (D:\...) as /D:/... and fails: pass the file name
    # relative to local-stack (the working directory), which is also what its `dir ./redis-data` needs.
    Start-Bg "redis" (Get-RedisServerExe) @((Split-Path -Leaf $script:RedisConf)) $script:LocalStack
    if (-not (Wait-Port 6379 20)) { throw "Redis did not start; see $script:RunDir\redis.err" }
}

# The database must exist (a worktree never creates or migrates the shared 'hrms').
$password = $envMap["DB_PASSWORD"]
$env:PGPASSWORD = $password
try {
    $exists = & (Join-Path $script:PgBin "psql.exe") -h localhost -p $dbPort -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$dbName'"
} finally { Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue }
if (-not "$exists".Trim()) {
    Write-Host "Database '$dbName' does not exist. Run scripts\reset-db.ps1 -Name $dbName first." -ForegroundColor Yellow
    exit 1
}

Write-Host "Application services ($unit)"
$commands = Get-ManagementCommands $script:VenvPython $serverDir
if ($commands -contains "sync_beat_schedules") {
    Push-Location $serverDir
    try { Invoke-Native $script:VenvPython @("manage.py", "sync_beat_schedules") } finally { Pop-Location }
}
Start-Bg "$unit-django" $script:VenvPython @("manage.py", "runserver", "127.0.0.1:$djangoPort") $serverDir
Start-Bg "$unit-worker" $script:VenvPython @("-m", "celery", "-A", "config", "worker", "-Q", "default,heavy,beat", "--pool=solo", "-l", "info") $serverDir
Start-Bg "$unit-beat" $script:VenvPython @("-m", "celery", "-A", "config", "beat", "-l", "info", "--scheduler", "django_celery_beat.schedulers:DatabaseScheduler") $serverDir
if (-not $NoClient) {
    # client\.env (git-ignored) tells the SPA where the API is. The API must be on the same host name as
    # the SPA (PUBLIC_URL): the candidate device cookie is SameSite=Strict, and localhost and 127.0.0.1 are
    # different sites. Written only when missing; an existing file is never touched.
    $clientEnv = Join-Path $clientDir ".env"
    if (-not (Test-Path -LiteralPath $clientEnv)) {
        $spaHost = "localhost"
        $publicUri = $null
        if ($envMap["PUBLIC_URL"] -and [Uri]::TryCreate($envMap["PUBLIC_URL"], [UriKind]::Absolute, [ref]$publicUri)) { $spaHost = $publicUri.Host }
        [System.IO.File]::WriteAllText($clientEnv, "VITE_API_URL=http://${spaHost}:$djangoPort`n", (New-Object System.Text.UTF8Encoding($false)))
        Write-Host "  client\.env written: VITE_API_URL=http://${spaHost}:$djangoPort (same host as PUBLIC_URL)"
    }
    if (-not (Test-Path (Join-Path $clientDir "node_modules"))) { Write-Host "  client\node_modules missing: run 'npm ci' in client\ first." -ForegroundColor Yellow }
    else { Start-Bg "$unit-vite" "npm.cmd" @("run", "dev") $clientDir }
}

$vitePort = if ($envMap["VITE_PORT"]) { $envMap["VITE_PORT"] } else { "5173" }
Write-Host ""
Write-Host "API:    http://127.0.0.1:$djangoPort  (health: /healthz)"
if (-not $NoClient) { Write-Host "Client: $(if ($envMap['PUBLIC_URL']) { $envMap['PUBLIC_URL'] } else { "http://localhost:$vitePort" })  (open it on the host name of PUBLIC_URL, which client\.env VITE_API_URL shares)" }
Write-Host "Logs:   $script:RunDir\$unit-*.out / .err      Stop: scripts\dev-down.ps1"
