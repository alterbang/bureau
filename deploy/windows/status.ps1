$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$python = Join-Path $repo ".venv\Scripts\python.exe"
Import-Module ScheduledTasks
. (Join-Path $PSScriptRoot "_service.ps1")
$task = Get-BureauTask -Repo $repo
if (-not $task) { throw "No Bureau task registered for this checkout." }
Write-Host ("Startup: " + $(if ($task.State -eq "Disabled") { "disabled" } else { "automatic at user logon" }))
Write-Host "Service: $($task.State)"
Write-Host "URL: https://localhost:$(Get-BureauPort)"
$git = Get-Command git.exe -ErrorAction SilentlyContinue
if ($git) {
    $revision = & $git.Source -C $repo describe --tags --always
    if ($LASTEXITCODE -eq 0) { Write-Host "Revision: $revision" }
}
if (Test-Path -LiteralPath $python -PathType Leaf) {
    & $python (Join-Path $repo "utilities\provider_readiness.py")
    if ($LASTEXITCODE -ne 0) { throw "Provider detection failed." }
}
Write-Host "Logs: $env:LOCALAPPDATA\Bureau\bureau-service.log"
if ($task.State -eq "Running") { Wait-BureauHttps -Repo $repo -Timeout 5 }
