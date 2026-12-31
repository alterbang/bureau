$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Import-Module ScheduledTasks
. (Join-Path $PSScriptRoot "_service.ps1")
$task = Get-BureauTask -Repo $repo
if (-not $task) { throw "No Bureau task registered for this checkout." }
$httpsPort = Get-BureauPort

function Stop-BureauCapturedProcess {
    param($Target)

    $current = Get-CimInstance Win32_Process -Filter "ProcessId = $($Target.ProcessId)"
    if (-not $current -or $current.CreationDate -ne $Target.CreationDate) { return }
    try {
        Stop-Process -Id $Target.ProcessId -Force -ErrorAction Stop
    } catch {
        if ($_.FullyQualifiedErrorId -notlike "NoProcessFoundForGivenId,*") { throw }
        $current = Get-CimInstance Win32_Process -Filter "ProcessId = $($Target.ProcessId)"
        if ($current -and $current.CreationDate -eq $Target.CreationDate) { throw }
    }
}

# The elevated helper cannot be stopped from here: ask it to exit first.
if (Test-Path -LiteralPath (Join-Path $env:LOCALAPPDATA "Bureau\root_helper.json")) {
    & (Join-Path $repo ".venv\Scripts\python.exe") -I (Join-Path $repo "bureau\services\root_helper.py") stop
    if ($LASTEXITCODE -ne 0) { throw "Could not stop the root access helper." }
    Start-Sleep -Seconds 1
}

$launcherArgument = Get-BureauArgumentPattern "-File" (Join-Path $repo "deploy\windows\run-bureau.ps1")
$repoArgument = Get-BureauArgumentPattern "-RepoPath" $repo
$processes = @(Get-CimInstance Win32_Process)
$userSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$targets = [System.Collections.Generic.List[object]]::new()
foreach ($process in $processes) {
    if ($process.Name -notin @("powershell.exe", "pwsh.exe") -or
        $process.CommandLine -notmatch $launcherArgument -or
        $process.CommandLine -notmatch $repoArgument) { continue }
    $owner = Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
    if ($owner.ReturnValue -ne 0) { throw "Could not verify supervisor PID $($process.ProcessId)." }
    if ($owner.Sid -eq $userSid) { $targets.Add($process) }
}

# Capture descendants before Task Scheduler can orphan them.
for ($index = 0; $index -lt $targets.Count; $index++) {
    $parent = $targets[$index]
    foreach ($child in $processes | Where-Object {
        $_.ParentProcessId -eq $parent.ProcessId -and
        $_.CreationDate -ge $parent.CreationDate -and
        $_.ProcessId -notin $targets.ProcessId
    }) {
        $targets.Add($child)
    }
}
if ($task.State -in @("Running", "Queued")) {
    Stop-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath
}
foreach ($target in $targets) {
    Stop-BureauCapturedProcess -Target $target
}

$deadline = (Get-Date).AddSeconds(10)
do {
    $remaining = @(foreach ($target in $targets) {
        $current = Get-CimInstance Win32_Process -Filter "ProcessId = $($target.ProcessId)"
        if ($current -and $current.CreationDate -eq $target.CreationDate) { $current }
    })
    $task = Get-BureauTask -Repo $repo
    if (-not $remaining.Count -and $task -and $task.State -in @("Ready", "Disabled")) { break }
    Start-Sleep -Milliseconds 250
} while ((Get-Date) -lt $deadline)
if ($remaining.Count) { throw "Bureau processes did not stop: $($remaining.ProcessId -join ', ')" }
if (-not $task -or $task.State -notin @("Ready", "Disabled")) {
    throw "Could not confirm that the Bureau task stopped."
}
Assert-BureauPortFree -Port $httpsPort
Write-Host "Bureau is stopped. Automatic startup settings are unchanged."
