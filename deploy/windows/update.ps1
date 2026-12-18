$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$python = Join-Path $repo ".venv\Scripts\python.exe"
Import-Module ScheduledTasks
. (Join-Path $PSScriptRoot "_service.ps1")
$task = Get-BureauTask -Repo $repo
if (-not $task) { throw "No Bureau task registered for this checkout." }
if ($task.State -notin @("Ready", "Disabled")) {
    throw "Bureau task is $($task.State). Use Settings for a supervised update, or stop Bureau explicitly before updating offline."
}
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "Bureau is not installed." }
Assert-BureauPortFree -Port (Get-BureauPort)
& $python (Join-Path $repo "utilities\update_release.py")
$result = $LASTEXITCODE
if ($result -notin @(0, 2)) { throw "Release update failed with exit code $result." }
exit 0
