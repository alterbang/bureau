$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$venv = [IO.Path]::GetFullPath((Join-Path $repo ".venv"))
Import-Module ScheduledTasks
. (Join-Path $PSScriptRoot "_service.ps1")
$task = Get-BureauTask -Repo $repo
if (-not $task) { throw "No Bureau task registered for this checkout." }
Write-Host "This removes the Bureau scheduled task and virtual environment."
Write-Host "The repository, chat data, credentials, certificates, and settings are kept."
$answer = Read-Host "Type UNINSTALL to continue"
if ($answer -cne "UNINSTALL") { Write-Host "Uninstall cancelled."; exit 0 }

if ((Test-Path -LiteralPath $venv -PathType Container) -and
    ((Get-Item -LiteralPath $venv -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw "Refusing to remove a virtual environment reparse point: $venv"
}
& (Join-Path $PSScriptRoot "stop.ps1")
$task = Get-BureauTask -Repo $repo
if (-not $task) { throw "Could not verify task ownership after stopping Bureau." }
Unregister-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath -Confirm:$false
if (Test-Path -LiteralPath $venv -PathType Container) {
    Remove-Item -LiteralPath $venv -Recurse -Force
}
Write-Host "Bureau service and virtual environment removed; data and repository preserved."
