$ErrorActionPreference = "Stop"
$sourceRepo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$uninstallSource = Join-Path $sourceRepo "deploy\windows\uninstall.ps1"
$temp = Join-Path ([IO.Path]::GetTempPath()) ("bureau-uninstall-test-" + [guid]::NewGuid())
$oldLocalAppData = $env:LOCALAPPDATA
$oldUserProfile = $env:USERPROFILE
$oldTemp = $env:TEMP
$oldHandoff = $env:BUREAU_INSTALL_SELECTED_PORT
$oldLocation = Get-Location
$global:BureauUninstallTest = @{
    Responses = [System.Collections.Generic.Queue[string]]::new()
    Prompts = [System.Collections.Generic.List[string]]::new()
    Unregistered = 0
    Stopped = 0
}

function Assert($condition, $message) {
    if (-not $condition) { throw $message }
}
function Import-Module { param($Name) }
function Read-Host {
    param($Prompt)
    $global:BureauUninstallTest.Prompts.Add($Prompt)
    if (-not $global:BureauUninstallTest.Responses.Count) { throw "Unexpected prompt: $Prompt" }
    return $global:BureauUninstallTest.Responses.Dequeue()
}
function Unregister-ScheduledTask {
    param($TaskName, $TaskPath, $Confirm)
    $global:BureauUninstallTest.Unregistered++
}
function New-TestInstallation {
    param([string]$Path)
    $scripts = Join-Path $Path "deploy\windows"
    New-Item -ItemType Directory -Path $scripts -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $Path "app.py") -Value "# marker"
    Set-Content -LiteralPath (Join-Path $Path "personal.txt") -Value "personal"
    Copy-Item -LiteralPath $uninstallSource -Destination (Join-Path $scripts "uninstall.ps1")
    Set-Content -LiteralPath (Join-Path $scripts "_service.ps1") -Value @'
function Get-BureauTask {
    param($Repo)
    [pscustomobject]@{ TaskName = "Bureau"; TaskPath = "\" }
}
'@
    Set-Content -LiteralPath (Join-Path $scripts "stop.ps1") -Value '$global:BureauUninstallTest.Stopped++'
}
function Set-TestResponses([string[]]$Values) {
    $global:BureauUninstallTest.Responses.Clear()
    $global:BureauUninstallTest.Prompts.Clear()
    foreach ($value in $Values) { $global:BureauUninstallTest.Responses.Enqueue($value) }
}

try {
    $env:USERPROFILE = Join-Path $temp "profile"
    $env:LOCALAPPDATA = Join-Path $env:USERPROFILE "local"
    $env:TEMP = $temp
    $env:BUREAU_INSTALL_SELECTED_PORT = $null
    $config = Join-Path $env:LOCALAPPDATA "Bureau"
    $installation = Join-Path $temp "installation"
    New-Item -ItemType Directory -Path $config -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $config "bureau_auth") -Value "hash"
    Set-Content -LiteralPath (Join-Path $config "bureau_tls_port") -Value "8444"
    New-TestInstallation $installation
    $uninstall = Join-Path $installation "deploy\windows\uninstall.ps1"

    Set-TestResponses @("")
    & $uninstall
    Assert (Test-Path -LiteralPath $installation) "Cancellation removed installation"
    Assert ($global:BureauUninstallTest.Stopped -eq 0) "Cancellation stopped service"

    Set-TestResponses @("UNINSTALL", "")
    Push-Location $installation
    try { & $uninstall } finally { Pop-Location }
    Assert (-not (Test-Path -LiteralPath $installation)) "Installation was not removed"
    Assert (Test-Path -LiteralPath (Join-Path $config "bureau_auth")) "Data was not preserved"
    Assert ($global:BureauUninstallTest.Unregistered -eq 1) "Task was not removed"

    $downloadDirectory = Join-Path $temp "download"
    New-Item -ItemType Directory -Path $downloadDirectory | Out-Null
    $localInstaller = Join-Path $downloadDirectory "install.ps1"
    Copy-Item -LiteralPath (Join-Path $sourceRepo "deploy\windows\install.ps1") -Destination $localInstaller
    $installerSource = Get-Content -LiteralPath $localInstaller -Raw
    function Get-Command { throw "Prerequisite lookup reached" }
    foreach ($mode in @("local", "remote")) {
        Set-TestResponses @("", "")
        try {
            if ($mode -eq "local") {
                & $localInstaller
            } else {
                & ([scriptblock]::Create($installerSource))
            }
            throw "Installer did not reach prerequisite lookup"
        } catch {
            Assert ($_.Exception.Message -like "*Prerequisite lookup reached*") "Unexpected reinstall error: $_"
        }
        Assert ($global:BureauUninstallTest.Prompts.Count -eq 2) "$mode reinstall did not request port and directory"
        Assert ($global:BureauUninstallTest.Prompts[0] -like "*8444*") "$mode reinstall did not offer saved port"
    }
    Remove-Item Function:\Get-Command

    New-TestInstallation $installation
    Set-TestResponses @("UNINSTALL", "DELETE")
    & $uninstall
    Assert (-not (Test-Path -LiteralPath $installation)) "Second installation was not removed"
    Assert (-not (Test-Path -LiteralPath $config)) "Confirmed data deletion did not occur"
    Assert ($global:BureauUninstallTest.Stopped -eq 2) "Service was not stopped"
    Assert ($global:BureauUninstallTest.Unregistered -eq 2) "Task was not unregistered"

    $nested = Join-Path $env:USERPROFILE "dangerous-install"
    $env:LOCALAPPDATA = $nested
    New-TestInstallation $nested
    $nestedScript = Join-Path $nested "deploy\windows\uninstall.ps1"
    try {
        & $nestedScript
        throw "Unsafe data overlap was accepted"
    } catch {
        Assert ($_.Exception.Message -like "*protected path*") "Unexpected overlap error: $_"
    }
    Assert (Test-Path -LiteralPath $nested) "Unsafe installation was removed"
    Write-Host "OK: uninstall confirmation, data choice, and path safety."
} finally {
    Remove-Item Function:\Get-Command -ErrorAction SilentlyContinue
    Set-Location -LiteralPath $oldLocation
    $env:LOCALAPPDATA = $oldLocalAppData
    $env:USERPROFILE = $oldUserProfile
    $env:TEMP = $oldTemp
    $env:BUREAU_INSTALL_SELECTED_PORT = $oldHandoff
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Recurse -Force }
    Remove-Variable -Name BureauUninstallTest -Scope Global
}
