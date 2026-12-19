$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$scripts = @(
    "deploy\windows\install.ps1",
    "deploy\windows\start.ps1",
    "deploy\windows\stop.ps1",
    "deploy\windows\status.ps1",
    "deploy\windows\update.ps1",
    "deploy\windows\uninstall.ps1",
    "deploy\windows\run-bureau.ps1",
    "deploy\windows\_service.ps1"
)

function Assert($condition, $message) {
    if (-not $condition) { throw $message }
}

$sources = @{}
foreach ($relative in $scripts) {
    $path = Join-Path $repo $relative
    $tokens = $null
    $errors = $null
    [System.Management.Automation.Language.Parser]::ParseFile(
        $path, [ref]$tokens, [ref]$errors
    ) | Out-Null
    Assert ($errors.Count -eq 0) "PowerShell parse error in $relative`: $errors"
    $sources[$relative] = Get-Content -LiteralPath $path -Raw
}
$installer = $sources["deploy\windows\install.ps1"]
Assert ($installer -match 'refs/tags/\$tag' -and $installer -match 'checkout --detach') `
    "The bootstrap must fetch an exact tag, not a branch."

$installerAst = [System.Management.Automation.Language.Parser]::ParseFile(
    (Join-Path $repo "deploy\windows\install.ps1"), [ref]$null, [ref]$null
)
$pythonFinder = $installerAst.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -eq "Find-BureauPython"
}, $true)
Assert $pythonFinder "Python discovery function not found"
. ([scriptblock]::Create($pythonFinder.Extent.Text))
$sdkFinder = $installerAst.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -eq "Get-BureauSdkRequirements"
}, $true)
Assert $sdkFinder "SDK selection function not found"
. ([scriptblock]::Create($sdkFinder.Extent.Text))

$probeDirectory = Join-Path ([IO.Path]::GetTempPath()) ("bureau-python-test-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $probeDirectory | Out-Null
$previousSdkFail = $env:BUREAU_TEST_SDK_FAIL
try {
    $env:BUREAU_TEST_SDK_FAIL = "0"
    $launcherProbe = Join-Path $probeDirectory "launcher.cmd"
    $pythonProbe = Join-Path $probeDirectory "python.cmd"
    $sdkProbe = Join-Path $probeDirectory "sdk.cmd"
    Set-Content -LiteralPath $launcherProbe -Encoding Ascii -Value @'
@echo off
if not "%~1"=="-3" exit /b 1
if not "%~2"=="-c" exit /b 1
if "%~3"=="" exit /b 1
exit /b 0
'@
    Set-Content -LiteralPath $sdkProbe -Encoding Ascii -Value @'
@echo off
if not "%~2"=="--detect-sdk-clis" exit /b 2
if "%BUREAU_TEST_SDK_FAIL%"=="1" exit /b 1
echo copilot
echo claude
'@
    Set-Content -LiteralPath $pythonProbe -Encoding Ascii -Value @'
@echo off
if not "%~1"=="-c" exit /b 1
if "%~2"=="" exit /b 1
exit /b 0
'@
    $script:pythonCandidates = @{
        "py.exe" = @([pscustomobject]@{ Name = "py.exe"; Source = $launcherProbe })
        "python.exe" = @([pscustomobject]@{ Name = "python.exe"; Source = $pythonProbe })
    }
    function Get-Command {
        param($Name, [switch]$All, $CommandType, $ErrorAction)
        $script:pythonCandidates[$Name]
    }
    $foundPython = Find-BureauPython
    Assert ($foundPython.Name -eq "py.exe") "Python launcher must receive -3 as one argument"
    $script:pythonCandidates["py.exe"] = @()
    $foundPython = Find-BureauPython
    Assert ($foundPython.Name -eq "python.exe") "Python discovery must fall back to python.exe"
    $sdks = @(Get-BureauSdkRequirements -SelectedSdks @("copilot") -AutoSdks $true `
        -PythonExe $sdkProbe -RepoPath $repo)
    Assert ($sdks.Count -eq 2) "Detected SDKs must be added without duplicates"
    Assert ($sdks -contains (Join-Path $repo "requirements\copilot.txt")) "Copilot SDK missing"
    Assert ($sdks -contains (Join-Path $repo "requirements\claude.txt")) "Claude SDK missing"
    $env:BUREAU_TEST_SDK_FAIL = "1"
    $sdks = @(Get-BureauSdkRequirements -SelectedSdks @() -AutoSdks $false `
        -PythonExe $sdkProbe -RepoPath $repo)
    Assert ($sdks.Count -eq 0) "Disabled detection must not include SDKs"
    $detectionFailed = $false
    try {
        Get-BureauSdkRequirements -SelectedSdks @() -AutoSdks $true `
            -PythonExe $sdkProbe -RepoPath $repo
    } catch {
        if ($_.Exception.Message -like "*Provider CLI detection failed*") { $detectionFailed = $true }
        else { throw }
    }
    Assert $detectionFailed "Detection failures must stop installation"
} finally {
    $env:BUREAU_TEST_SDK_FAIL = $previousSdkFail
    Remove-Item -LiteralPath $launcherProbe, $pythonProbe, $sdkProbe -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $probeDirectory
    Remove-Item Function:\Get-Command -ErrorAction SilentlyContinue
}

function Import-Module { param($Name) }
function Get-ScheduledTask { param($TaskPath); $script:simulatedTask }
function Start-ScheduledTask { throw "Unexpected real service dispatch" }
function Stop-ScheduledTask { throw "Unexpected real service dispatch" }
function Unregister-ScheduledTask { throw "Unexpected real service dispatch" }
function Get-NetTCPConnection { throw "Unexpected host port inspection" }
function Get-CimInstance { throw "Unexpected host process inspection" }

function Assert-Rejected($action, $expected) {
    try { & $action } catch {
        Assert ($_.Exception.Message -like $expected) "Unexpected error: $_"
        return
    }
    throw "Expected error: $expected"
}

$stopAst = [System.Management.Automation.Language.Parser]::ParseFile(
    (Join-Path $repo "deploy\windows\stop.ps1"), [ref]$null, [ref]$null
)
$stopProcess = $stopAst.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -eq "Stop-BureauCapturedProcess"
}, $true)
Assert $stopProcess "Captured process stop function not found"
. ([scriptblock]::Create($stopProcess.Extent.Text))
$capturedProcess = [pscustomobject]@{ ProcessId = 987654; CreationDate = [datetime]"2025-01-01" }
$script:processQueries = 0
$script:stopCalls = 0
$script:processScenario = ""
function Get-CimInstance {
    param($ClassName, $Filter)
    $script:processQueries++
    if ($script:processScenario -eq "already-gone") { return }
    if ($script:processScenario -eq "already-reused") {
        return [pscustomobject]@{ ProcessId = 987654; CreationDate = [datetime]"2025-01-02" }
    }
    if ($script:processScenario -eq "gone" -and $script:processQueries -gt 1) { return }
    if ($script:processScenario -eq "reused" -and $script:processQueries -gt 1) {
        return [pscustomobject]@{ ProcessId = 987654; CreationDate = [datetime]"2025-01-02" }
    }
    return $capturedProcess
}
function Stop-Process {
    param($Id, [switch]$Force, $ErrorAction)
    $script:stopCalls++
    if ($script:processScenario -eq "success") { return }
    if ($script:processScenario -eq "denied") {
        throw "Access denied"
    }
    $errorRecord = [Management.Automation.ErrorRecord]::new(
        [InvalidOperationException]::new("Process not found"),
        "NoProcessFoundForGivenId,Microsoft.PowerShell.Commands.StopProcessCommand",
        [Management.Automation.ErrorCategory]::ObjectNotFound,
        $Id
    )
    throw $errorRecord
}
foreach ($scenario in @("already-gone", "already-reused")) {
    $script:stopCalls = 0
    $script:processScenario = $scenario
    Stop-BureauCapturedProcess -Target $capturedProcess
    Assert ($script:stopCalls -eq 0) "Missing or reused PIDs must not be stopped"
}
$script:processScenario = "success"
$script:stopCalls = 0
Stop-BureauCapturedProcess -Target $capturedProcess
Assert ($script:stopCalls -eq 1) "Captured process must be stopped"
foreach ($scenario in @("gone", "reused")) {
    $script:processQueries = 0
    $script:processScenario = $scenario
    Stop-BureauCapturedProcess -Target $capturedProcess
    Assert ($script:processQueries -eq 2) "Process disappearance must be verified"
}
$script:processQueries = 0
$script:processScenario = "still-running"
Assert-Rejected { Stop-BureauCapturedProcess -Target $capturedProcess } "*Process not found*"
$script:processQueries = 0
$script:processScenario = "denied"
Assert-Rejected { Stop-BureauCapturedProcess -Target $capturedProcess } "*Access denied*"
Remove-Item Function:\Stop-Process
function Get-CimInstance { throw "Unexpected host process inspection" }

. (Join-Path $repo "deploy\windows\_service.ps1")
$account = [Security.Principal.WindowsIdentity]::GetCurrent()
$launcher = Join-Path $repo "deploy\windows\run-bureau.ps1"
$action = [pscustomobject]@{
    Execute = "wscript.exe"
    WorkingDirectory = $repo
    Arguments = "//B //Nologo `"-File`" `"$launcher`" `"-RepoPath`" `"$repo`""
}
$script:simulatedTask = [pscustomobject]@{
    TaskName = "Bureau"
    State = "Running"
    Principal = [pscustomobject]@{ UserId = $account.User.Value }
    Actions = @($action)
}
$update = Join-Path $repo "deploy\windows\update.ps1"
Assert (Get-BureauTask -Repo $repo) "The legacy launcher must keep working"
$action.Execute = Join-Path $repo ".venv\Scripts\pythonw.exe"
$action.Arguments = "`"$(Join-Path $repo 'deploy\windows\run-hidden.py')`" " +
    "`"-File`" `"$launcher`" `"-RepoPath`" `"$repo`""
Assert (Get-BureauTask -Repo $repo -Name "Bureau") "The hidden launcher must be recognized"
$action.Arguments = "`"$(Join-Path $repo 'deploy\windows\run-hidden.py.backup')`" " +
    "`"-File`" `"$launcher`" `"-RepoPath`" `"$repo`""
Assert-Rejected { Get-BureauTask -Repo $repo -Name "Bureau" } "*another checkout or user*"
$action.Execute = "wscript.exe"
$action.Arguments = "//B //Nologo `"-File`" `"$launcher`" `"-RepoPath`" `"$repo`""
$resolvedIdentity = [pscustomobject]@{ Name = "unmatched\name"; User = $account.User }
Assert (Test-BureauTaskOwner -UserId $account.Name -Identity $resolvedIdentity) `
    "Account names must be resolved to their SID"
Assert (-not (Test-BureauTaskOwner -UserId "bureau-test-nonexistent-$([guid]::NewGuid())" -Identity $account)) `
    "Unmapped account names must not match"
$shortName = ($account.Name -split '\\')[-1]
try {
    $shortSid = ([Security.Principal.NTAccount]::new($shortName)).Translate(
        [Security.Principal.SecurityIdentifier]
    )
    if ($shortSid.Value -eq $account.User.Value) {
        $script:simulatedTask.Principal.UserId = $shortName
        Assert (Get-BureauTask -Repo $repo -Name "Bureau") "The shortened task owner must match by SID"
    }
} catch [Security.Principal.IdentityNotMappedException] {}
$script:simulatedTask.Principal.UserId = $account.User.Value
Assert-Rejected { & $update } "*Use Settings*"
$action.Arguments = "-File `"$launcher.backup`" -RepoPath `"$repo`""
Assert-Rejected { Get-BureauTask -Repo $repo -Name "Bureau" } "*another checkout or user*"
Assert-Rejected { & $update } "*No Bureau task registered for this checkout*"
$action.Arguments = "-File `"$launcher`" -RepoPath `"$repo-other`""
Assert-Rejected { Get-BureauTask -Repo $repo -Name "Bureau" } "*another checkout or user*"
$action.Arguments = "-File `"$launcher`" -RepoPath `"$repo`""
$script:simulatedTask.Principal.UserId = "S-1-5-18"
Assert-Rejected { Get-BureauTask -Repo $repo -Name "Bureau" } "*another checkout or user*"

function Get-NetTCPConnection {
    [pscustomobject]@{ State = "Listen"; LocalPort = 8443 }
}
function Get-Command { throw "Unexpected host prerequisite lookup" }
$install = Join-Path $repo "deploy\windows\install.ps1"
Assert-Rejected { & $install -Port 65536 } "*from 1 to 65535*"
Assert-Rejected { & $install -Port "8443.5" } "*Port*8443.5*"
Assert-Rejected { & $install -Port "" } "*from 1 to 65535*"
foreach ($initialPort in @($null, "", "not-a-port", "8443")) {
    Assert-Rejected {
        & {
            param($initialPort)
            $Port = $initialPort
            Invoke-Expression $installer
        } $initialPort
    } "*Unexpected host prerequisite lookup*"
}

$config = Join-Path ([IO.Path]::GetTempPath()) ("bureau-port-test-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $config | Out-Null
try {
    Assert ((Get-BureauPort -ConfigDirectory $config) -eq 7891) "Wrong legacy default"
    Set-BureauPort -ConfigDirectory $config -Port 8444
    Assert ((Get-BureauPort -ConfigDirectory $config) -eq 8444) "Custom port not persisted"
    Set-BureauPort -ConfigDirectory $config -Port 8445
    Assert ((Get-BureauPort -ConfigDirectory $config) -eq 8445) "Custom port not replaced"
    Assert-BureauPortFree -Port 8445
    Assert-Rejected { Assert-BureauPortFree -Port 8443 } "*Port 8443 is already in use*"
    Set-Content -LiteralPath (Join-Path $config "bureau_tls_port") -Value "invalid" -Encoding Ascii
    Assert-Rejected { Get-BureauPort -ConfigDirectory $config } "*Invalid HTTPS port*"
} finally {
    Remove-Item -LiteralPath (Join-Path $config "bureau_tls_port") -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $config
}

Write-Host "OK: PowerShell syntax, task ownership, offline update guard, and HTTPS port configuration."
