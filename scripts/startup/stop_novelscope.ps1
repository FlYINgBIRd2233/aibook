$ErrorActionPreference = 'Continue'
$stateFile = Join-Path $env:TEMP 'novelscope-started-services.json'
$defaultApiPort = if ($env:NOVELSCOPE_API_PORT) { [int]$env:NOVELSCOPE_API_PORT } else { 8000 }
$defaultUiPort = if ($env:NOVELSCOPE_UI_PORT) { [int]$env:NOVELSCOPE_UI_PORT } else { 5173 }
$state = $null
if (Test-Path -LiteralPath $stateFile) {
    try { $state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json } catch { Write-Host "Could not read launcher state: $stateFile"; exit 2 }
}
if (-not $state) {
    Write-Host 'No NovelScope launcher state was found. No processes were stopped.'
} else {
    function Get-ProcessInfo([int]$processId) {
        if ($processId -le 0) { return $null }
        Get-CimInstance Win32_Process -Filter "ProcessId = $processId" -ErrorAction SilentlyContinue
    }
    function Test-OwnedCommand($proc, [string]$kind, [int]$port, [bool]$isLauncherParent) {
        if (-not $proc) { return $false }
        $cmd = [string]$proc.CommandLine
        if (-not $cmd) { return $false }
        if ($kind -eq 'api') {
            return ($cmd -match '(?i)(-m\s+uvicorn\s+webapp\.app:app|uvicorn(?:\.exe)?\s+webapp\.app:app)' -and $cmd -match "--port\s+$port\b")
        }
        if ($isLauncherParent -and $cmd -match '(?i)(npm-cli\.js|npm\.cmd).*\brun\s+dev\b') { return $true }
        return ($cmd -match '(?i)(vite(\.js)?|vite\s+--host)' -and $cmd -match "--port\s+$port\b")
    }
    function Stop-VerifiedPid([int]$processId, [string]$kind, [int]$port, [string]$label, [bool]$isLauncherParent) {
        $proc = Get-ProcessInfo $processId
        if (-not $proc) { return $false }
        if (-not (Test-OwnedCommand $proc $kind $port $isLauncherParent)) {
            Write-Host "Skipped PID $processId ($label): command line did not match the recorded NovelScope service."
            return $false
        }
        Write-Host "Stopping $label (PID $processId) gracefully..."
        & taskkill.exe /PID $processId /T 2>$null | Out-Null
        Start-Sleep -Seconds 2
        $still = Get-ProcessInfo $processId
        if ($still -and (Test-OwnedCommand $still $kind $port $isLauncherParent)) {
            Write-Host "Service did not exit; forcing only the verified process tree for PID $processId."
            & taskkill.exe /F /PID $processId /T 2>$null | Out-Null
            Start-Sleep -Seconds 1
        }
        return (-not (Get-ProcessInfo $processId))
    }
    foreach ($kind in @('ui','api')) {
        $entry = $state.$kind
        if (-not $entry) { continue }
        $port = if ($entry.port) { [int]$entry.port } elseif ($kind -eq 'api') { $defaultApiPort } else { $defaultUiPort }
        $ids = @()
        if ($entry.childPids) { $ids += @($entry.childPids | ForEach-Object { [int]$_ }) }
        if ($entry.pid) { $ids += [int]$entry.pid }
        $ids = @($ids | Where-Object { $_ -gt 0 } | Select-Object -Unique)
        $label = if ($kind -eq 'api') { 'backend' } else { 'frontend' }
        foreach ($processId in $ids) { [void](Stop-VerifiedPid $processId $kind $port $label ($processId -eq [int]$entry.pid)) }
    }
}
$ports = @($defaultApiPort, $defaultUiPort)
if ($state) {
    if ($state.api.port) { $ports[0] = [int]$state.api.port }
    if ($state.ui.port) { $ports[1] = [int]$state.ui.port }
}
$remaining = @()
foreach ($port in $ports) {
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
    if ($listeners.Count) {
        $remaining += $port
        foreach ($listener in $listeners) { Write-Host "Port $port remains in use by PID $($listener.OwningProcess); it was not stopped unless verified as NovelScope." }
    } else { Write-Host "Port $port is free." }
}
if (-not $remaining.Count -and (Test-Path -LiteralPath $stateFile)) {
    Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
    Write-Host 'NovelScope services are stopped.'
} elseif (-not $state -and -not $remaining.Count) {
    Write-Host 'NovelScope is already stopped.'
}
