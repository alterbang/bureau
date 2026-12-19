$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if (-not $env:LOCALAPPDATA -or -not $env:USERPROFILE) {
    throw "LOCALAPPDATA and USERPROFILE must be set."
}
$config = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA "Bureau"))
Import-Module ScheduledTasks
. (Join-Path $PSScriptRoot "_service.ps1")
$task = Get-BureauTask -Repo $repo
if (-not $task) { throw "No Bureau task registered for this checkout." }

function Test-BureauPathInside {
    param([string]$Path, [string]$Parent)
    $pathFull = [IO.Path]::GetFullPath($Path).TrimEnd([char[]]"\/")
    $parentFull = [IO.Path]::GetFullPath($Parent).TrimEnd([char[]]"\/")
    return $pathFull.Equals($parentFull, [StringComparison]::OrdinalIgnoreCase) -or
        $pathFull.StartsWith($parentFull + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)
}

function Assert-BureauRemovalPath {
    param([string]$Path)
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    if (-not $item.PSIsContainer) { throw "Not a directory: $Path" }
    $current = $item
    while ($null -ne $current) {
        if ($current.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing to remove a path containing a link: $($current.FullName)"
        }
        $current = $current.Parent
    }
    if (@(Get-ChildItem -LiteralPath $Path -Force -Recurse |
        Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }).Count) {
        throw "Refusing to remove a directory containing links: $Path"
    }
}

foreach ($protected in @($env:USERPROFILE, $env:LOCALAPPDATA, $config)) {
    if (Test-BureauPathInside -Path $protected -Parent $repo) {
        throw "Refusing to remove installation directory containing protected path: $protected"
    }
}
if (Test-BureauPathInside -Path $repo -Parent $config) {
    throw "Installation directory must not be inside the Bureau data directory: $config"
}
if (-not (Test-Path -LiteralPath (Join-Path $repo "app.py") -PathType Leaf)) {
    throw "Bureau installation marker not found in $repo."
}

Write-Host "This permanently removes the scheduled task and the entire installation directory:"
Write-Host "  $repo"
Write-Host "All files in that directory, including personal files and Git changes, will be deleted."
if ((Read-Host "Type UNINSTALL to continue") -cne "UNINSTALL") {
    Write-Host "Uninstall cancelled."
    return
}
$deleteConfig = $false
if (Test-Path -LiteralPath $config) {
    Write-Host "Bureau data, including passwords, settings, uploads and certificates: $config"
    $deleteConfig = (Read-Host "Type DELETE to also permanently delete Bureau data (Enter to keep)") -ceq "DELETE"
}

Assert-BureauRemovalPath -Path $repo
if ($deleteConfig) { Assert-BureauRemovalPath -Path $config }
& (Join-Path $PSScriptRoot "stop.ps1")
$task = Get-BureauTask -Repo $repo
if (-not $task) { throw "Could not verify task ownership after stopping Bureau." }
Unregister-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath -Confirm:$false

$location = Get-Location
if ($location.Provider.Name -eq "FileSystem") {
    if (Test-BureauPathInside -Path $location.Path -Parent $repo) {
        Set-Location -LiteralPath (Split-Path -Parent $repo)
    } elseif ($deleteConfig -and (Test-BureauPathInside -Path $location.Path -Parent $config)) {
        Set-Location -LiteralPath (Split-Path -Parent $config)
    }
}
if (Test-BureauPathInside -Path ([Environment]::CurrentDirectory) -Parent $repo) {
    [Environment]::CurrentDirectory = Split-Path -Parent $repo
} elseif ($deleteConfig -and (Test-BureauPathInside -Path ([Environment]::CurrentDirectory) -Parent $config)) {
    [Environment]::CurrentDirectory = Split-Path -Parent $config
}
try {
    Remove-Item -LiteralPath $repo -Recurse -Force -ErrorAction Stop
} catch {
    throw "The task was removed, but installation cleanup failed at ${repo}: $_"
}
if ($deleteConfig) {
    try {
        Remove-Item -LiteralPath $config -Recurse -Force -ErrorAction Stop
    } catch {
        throw "The installation was removed, but data cleanup failed at ${config}: $_"
    }
    Write-Host "Bureau installation and data removed."
} else {
    Write-Host "Bureau installation removed; data preserved in $config."
}
Write-Host "Native provider sessions and credentials were not removed."
