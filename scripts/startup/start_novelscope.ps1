$ErrorActionPreference = 'Stop'
$global:novelscopeNewApi = $false
$global:novelscopeNewUi = $false
if (-not $env:NOVELSCOPE_PROJECT_ROOT) { $env:NOVELSCOPE_PROJECT_ROOT = Split-Path -Parent (Split-Path -Parent $PSScriptRoot) }
$root = [IO.Path]::GetFullPath($env:NOVELSCOPE_PROJECT_ROOT)
$backendPythonPath = Join-Path $root 'backend'
$pythonPathEntries = @($backendPythonPath, $root)
if ($env:PYTHONPATH) { $pythonPathEntries += $env:PYTHONPATH -split ';' | Where-Object { $_ } }
$pythonPath = $pythonPathEntries -join ';'
$log = Join-Path $env:TEMP 'novelscope-startup.log'
$apiPort = [int]$env:NOVELSCOPE_API_PORT
$uiPort = if ($env:NOVELSCOPE_UI_PORT) { [int]$env:NOVELSCOPE_UI_PORT } else { 5173 }
$stateFile = Join-Path $env:TEMP 'novelscope-started-services.json'
$python = $env:NOVELSCOPE_PYTHON
if (-not $python) {
    foreach ($candidate in @((Join-Path $root '.venv\Scripts\python.exe'), (Join-Path $root '..\.venv\Scripts\python.exe'))) {
        if (Test-Path -LiteralPath $candidate) { $python = $candidate; break }
    }
}
Write-Host '[1/7] Checking environment...'
if (-not $python -or -not (Test-Path -LiteralPath $python)) { throw 'Python interpreter not found. Set NOVELSCOPE_PYTHON or create project .venv.' }
if (-not (Get-Command node.exe -ErrorAction SilentlyContinue)) { throw 'Node.js is required but was not found on PATH.' }
if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { throw 'npm is required but was not found on PATH.' }
if (-not (Test-Path -LiteralPath (Join-Path $root 'frontend\node_modules\vite\bin\vite.js'))) { throw 'Frontend dependencies are missing. Install once with npm install in frontend.' }
$db = $env:NOVELSCOPE_CLASSIFICATION_DB
if (-not $db) { $db = Join-Path $root 'data\classification.sqlite3'; $env:NOVELSCOPE_CLASSIFICATION_DB = $db }
if (-not (Test-Path -LiteralPath $db -PathType Leaf)) { throw "SQLite database not found: $db" }
Write-Host "Python: $python"
Write-Host "Database: $db"
Write-Host "Log: $log"

function Test-Url([string]$url) {
    try { $r = Invoke-WebRequest -UseBasicParsing $url -TimeoutSec 2; return ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) } catch { return $false }
}
function Test-Port([int]$port) {
    $match = netstat.exe -ano -p tcp | Select-String -Pattern ":$port\s+.*LISTENING"
    return [bool]$match
}
function Get-PortProcess([int]$port) {
    $line = netstat.exe -ano -p tcp | Select-String -Pattern ":$port\s+.*LISTENING" | Select-Object -First 1
    if ($line) { return [int](($line.ToString().Trim() -split '\s+')[-1]) }
    return $null
}
function Test-OwnedService([int]$port, [string]$kind) {
    if (-not (Test-Path $stateFile)) { return $false }
    try {
        $state = Get-Content $stateFile -Raw | ConvertFrom-Json
        $entry = $state.$kind
        $owner = Get-PortProcess $port
        $recorded = @([int]$entry.pid) + @($entry.childPids | ForEach-Object { [int]$_ })
        $uri = if ($kind -eq 'api') { "http://127.0.0.1:$port/api/v1/health" } else { "http://127.0.0.1:$port/" }
        if ($entry -and ($recorded -contains $owner) -and (Test-Url $uri)) {
            if ($kind -eq 'api' -and $entry.database -ne [IO.Path]::GetFullPath($db)) { return $false }
            return $true
        }
    } catch {}
    return $false
}
Write-Host '[2/7] Checking ports...'
$apiOwned = Test-OwnedService $apiPort 'api'
$uiOwned = Test-OwnedService $uiPort 'ui'
if ((Test-Port $apiPort) -and -not $apiOwned) { throw "API port $apiPort is occupied by a service not recorded by this launcher. No process was stopped." }
if ((Test-Port $uiPort) -and -not $uiOwned) { throw "UI port $uiPort is occupied by a service not recorded by this launcher. No process was stopped." }

function Start-Logged([string]$file, [string]$arguments, [string]$cwd, [hashtable]$environment) {
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $file; $info.Arguments = $arguments; $info.WorkingDirectory = $cwd
    $info.UseShellExecute = $false; $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $false; $info.RedirectStandardError = $false
    foreach ($key in $environment.Keys) { $info.Environment[$key] = $environment[$key] }
    $proc = [Diagnostics.Process]::new(); $proc.StartInfo = $info
    [void]$proc.Start()
    Start-Sleep -Milliseconds 500
    $port = if ($arguments -match '--port\s+(\d+)') { [int]$Matches[1] } else { $null }
    $children = @()
    if ($port) {
        $line = netstat.exe -ano -p tcp | Select-String -Pattern ":$port\s+.*LISTENING" | Select-Object -First 1
        if ($line) { $children = @([int](($line.ToString().Trim() -split '\s+')[-1])) }
    }
    for ($attempt=0; $attempt -lt 20 -and $children.Count -eq 0; $attempt++) {
        Start-Sleep -Milliseconds 250
        if ($port) {
            $line = netstat.exe -ano -p tcp | Select-String -Pattern ":$port\s+.*LISTENING" | Select-Object -First 1
            if ($line) { $children = @([int](($line.ToString().Trim() -split '\s+')[-1])) }
        }
    }
    $proc | Add-Member -NotePropertyName ChildPids -NotePropertyValue $children -Force
    $global:novelscopeStarted += @($proc)

    # Persist each owned service as soon as it starts so stop.bat can clean up
    # even if a later startup check fails.
    $state = @{}
    if (Test-Path -LiteralPath $stateFile) {
        try { $state = @{} + (Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json -AsHashtable) } catch {}
    }
    if ($port -eq $apiPort) {
        $state.api = @{pid=$proc.Id; childPids=$children; port=$port; database=[IO.Path]::GetFullPath($db)}
    } elseif ($port -eq $uiPort) {
        $state.ui = @{pid=$proc.Id; childPids=$children; port=$port}
    }
    $state | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $stateFile -Encoding UTF8
    return $proc
}
$global:novelscopeStarted = @()
if (-not $apiOwned) {
    Write-Host '[3/7] Starting backend...'
    $api = Start-Logged $python "-m uvicorn webapp.app:app --host 127.0.0.1 --port $apiPort" $root @{NOVELSCOPE_CLASSIFICATION_DB=$db; NOVELSCOPE_REPORT_DIR=$env:NOVELSCOPE_REPORT_DIR; NOVELSCOPE_UI_PORT=[string]$uiPort; PYTHONPATH=$pythonPath}
    $global:novelscopeNewApi = $true
} else { $api = $null; Write-Host '[3/7] Backend is already running.' }
Write-Host '[4/7] Waiting for backend...'
$ready = $false
for ($i=0; $i -lt 30; $i++) { if (Test-Url "http://127.0.0.1:$apiPort/api/v1/health") { $ready=$true; break }; Start-Sleep -Seconds 1 }
if (-not $ready) { throw "Backend did not become ready within 30 seconds. Log: $log" }
if (-not $uiOwned) {
    Write-Host '[5/7] Starting frontend...'
    $npm = (Get-Command npm.cmd).Source
    $ui = Start-Logged $npm "run dev -- --host 127.0.0.1 --port $uiPort --strictPort" (Join-Path $root 'frontend') @{VITE_API_PROXY_TARGET="http://127.0.0.1:$apiPort"; NOVELSCOPE_UI_PORT=[string]$uiPort}
    $global:novelscopeNewUi = $true
} else { $ui=$null; Write-Host '[5/7] Frontend is already running.' }
Write-Host '[6/7] Waiting for frontend and API proxy...'
$ready = $false
for ($i=0; $i -lt 30; $i++) { if ((Test-Url "http://127.0.0.1:$uiPort/") -and (Test-Url "http://127.0.0.1:$uiPort/api/v1/health")) { $ready=$true; break }; Start-Sleep -Seconds 1 }
if (-not $ready) { throw "Frontend or API proxy did not become ready within 30 seconds. Log: $log" }
if ($env:NOVELSCOPE_NO_BROWSER -ne '1') {
    Write-Host '[7/7] Opening browser...'
    try { Start-Process "http://127.0.0.1:$uiPort/" -ErrorAction Stop }
    catch { Write-Host "Browser could not be opened automatically in this environment. Open manually: http://127.0.0.1:$uiPort/" }
} else { Write-Host '[7/7] Browser launch suppressed by NOVELSCOPE_NO_BROWSER.' }
$state = @{}
if ($api) { $state.api = @{pid=$api.Id; childPids=$api.ChildPids; port=$apiPort; database=[IO.Path]::GetFullPath($db)} } elseif (Test-Path $stateFile) { $state.api = (Get-Content $stateFile -Raw | ConvertFrom-Json).api }
if ($ui) { $state.ui = @{pid=$ui.Id; childPids=$ui.ChildPids; port=$uiPort} } elseif (Test-Path $stateFile) { $state.ui = (Get-Content $stateFile -Raw | ConvertFrom-Json).ui }
$state | ConvertTo-Json | Set-Content -LiteralPath $stateFile -Encoding UTF8
Write-Host "Launcher state: $stateFile"
Write-Host "NovelScope is ready: http://127.0.0.1:$uiPort/"
Write-Host "Startup log: $log"
if ($global:novelscopeNewApi) { Write-Host "Backend child PID(s): $($api.ChildPids -join ', ')" }
if ($global:novelscopeNewUi) { Write-Host "Frontend child PID(s): $($ui.ChildPids -join ', ')" }



