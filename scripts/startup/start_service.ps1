param(
    [Parameter(Mandatory=$true)][string]$ProjectRoot,
    [Parameter(Mandatory=$true)][string]$Kind,
    [Parameter(Mandatory=$true)][int]$Port,
    [string]$PythonExe,
    [string]$DatabasePath,
    [string]$ReportPath,
    [int]$ApiPort = 8000,
    [string]$LogPath = "$env:TEMP\novelscope-startup.log"
)
$ErrorActionPreference = 'Stop'
$ProjectRoot = [IO.Path]::GetFullPath($ProjectRoot)
$script = if ($Kind -eq 'api') { 'api' } elseif ($Kind -eq 'ui') { 'ui' } else { throw "Unknown service kind: $Kind" }
$startInfo = [Diagnostics.ProcessStartInfo]::new()
$startInfo.FileName = if ($script -eq 'api') { $PythonExe } else { (Get-Command npm.cmd -ErrorAction Stop).Source }
$startInfo.WorkingDirectory = if ($script -eq 'api') { $ProjectRoot } else { Join-Path $ProjectRoot 'frontend' }
$startInfo.UseShellExecute = $false
$startInfo.CreateNoWindow = $true
$startInfo.RedirectStandardOutput = $false
$startInfo.RedirectStandardError = $false
if ($script -eq 'api') {
    $startInfo.Arguments = "-m uvicorn webapp.app:app --host 127.0.0.1 --port $Port"
    $startInfo.Environment['NOVELSCOPE_CLASSIFICATION_DB'] = $DatabasePath
    $startInfo.Environment['NOVELSCOPE_REPORT_DIR'] = $ReportPath
    $pythonPathEntries = @((Join-Path $ProjectRoot 'backend'), $ProjectRoot)
    if ($env:PYTHONPATH) { $pythonPathEntries += $env:PYTHONPATH -split ';' | Where-Object { $_ } }
    $startInfo.Environment['PYTHONPATH'] = $pythonPathEntries -join ';'
} else {
    $startInfo.Arguments = "run dev -- --host 127.0.0.1 --port $Port --strictPort"
    $startInfo.Environment['VITE_API_PROXY_TARGET'] = "http://127.0.0.1:$ApiPort"
    $startInfo.Environment['NOVELSCOPE_UI_PORT'] = [string]$Port
}
$process = [Diagnostics.Process]::Start($startInfo)
if (-not $process) { throw "Process start returned no handle ($Kind)." }
Write-Output "Started $Kind service, PID $($process.Id), port $Port. Log: $LogPath"
