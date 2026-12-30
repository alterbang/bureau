<#
.SYNOPSIS
Starts Bureau and restarts it after an unexpected exit.

.DESCRIPTION
Launched by the scheduled task registered in install.ps1. Sets
BUREAU_SUPERVISOR_PID so the Restart service control can verify its parent.
Exit code 0 stops the supervisor; other exit codes restart app.py. Logs are
written to %LOCALAPPDATA%\Bureau\bureau-service.log.
#>
param(
    [string]$RepoPath = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path,
    # Compatibility with already-registered tasks; the value is unused.
    [Parameter(DontShow)][string]$Runner,
    [string]$PythonExe = (Join-Path $RepoPath ".venv\Scripts\python.exe")
)

$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
$env:PYTHONUNBUFFERED = "1"
$env:BUREAU_SUPERVISOR_PID = $PID

$logFile = Join-Path $env:LOCALAPPDATA "Bureau\bureau-service.log"
New-Item -ItemType Directory -Force (Split-Path $logFile) | Out-Null
Set-Location $RepoPath

while ($true) {
    # Simple rotation: keep a single previous log file.
    if ((Test-Path $logFile) -and (Get-Item $logFile).Length -gt 5MB) {
        Move-Item $logFile "$logFile.1" -Force
    }
    $started = Get-Date
    $pythonw = Join-Path $RepoPath ".venv\Scripts\pythonw.exe"
    $appArguments = @((Join-Path $PSScriptRoot "run-hidden.py"), "--app", $PythonExe, "app.py")
    $quoted = foreach ($argument in $appArguments) { '"' + $argument + '"' }
    # -Wait would also wait for every descendant, such as a browser opened from a chat.
    $process = Start-Process -FilePath $pythonw -ArgumentList ($quoted -join " ") -PassThru
    # Windows PowerShell loses ExitCode unless the handle is cached while running.
    $null = $process.Handle
    $process.WaitForExit()
    $code = $process.ExitCode
    if ($code -eq 0) { break }
    # Wait longer if the process exits immediately to avoid a tight restart loop.
    $pause = if (((Get-Date) - $started).TotalSeconds -lt 10) { 30 } else { 3 }
    Add-Content -Path $logFile -Encoding UTF8 -Value "[$(Get-Date -Format s)] app.py terminated with code $code, restarting in $pause s"
    Start-Sleep -Seconds $pause
}
