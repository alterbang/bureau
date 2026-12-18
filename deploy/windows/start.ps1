$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$python = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Bureau is not installed; run deploy\windows\install.ps1."
}
Import-Module ScheduledTasks
. (Join-Path $PSScriptRoot "_service.ps1")
$task = Get-BureauTask -Repo $repo
if (-not $task) { throw "No Bureau task registered for this checkout." }
if ($task.State -eq "Ready") {
    Assert-BureauPortFree -Port (Get-BureauPort)
    Start-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath
} elseif ($task.State -notin @("Queued", "Running")) {
    throw "Cannot start while the Bureau task is $($task.State)."
}
Wait-BureauHttps -Repo $repo
$task = Get-BureauTask -Repo $repo
if (-not $task -or $task.State -ne "Running") {
    throw "Could not confirm that the Bureau task is running."
}
