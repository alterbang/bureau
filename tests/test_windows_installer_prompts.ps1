$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$install = Join-Path $repo "deploy\windows\install.ps1"
$source = Get-Content -LiteralPath $install -Raw
$ast = [System.Management.Automation.Language.Parser]::ParseFile($install, [ref]$null, [ref]$null)

function Assert($condition, $message) {
    if (-not $condition) { throw $message }
}

foreach ($name in @("Read-BureauInstallPort", "Read-BureauInstallDirectory", "Invoke-BureauClonedInstaller")) {
    $definition = $ast.Find({
        param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name
    }, $true)
    Assert $definition "Missing function: $name"
    . ([scriptblock]::Create($definition.Extent.Text))
}

$responses = [System.Collections.Generic.Queue[string]]::new()
$prompts = [System.Collections.Generic.List[string]]::new()
function Read-Host {
    param($Prompt)
    $prompts.Add($Prompt)
    if ($responses.Count -eq 0) { throw "Unexpected prompt: $Prompt" }
    return $responses.Dequeue()
}
function Set-Responses([string[]]$Values) {
    $responses.Clear()
    $prompts.Clear()
    foreach ($value in $Values) { $responses.Enqueue($value) }
}

Set-Responses @("")
Assert ((Read-BureauInstallPort 8444) -eq 8444) "Enter must preserve the saved port"
Set-Responses @("0", "65536", "8443.5", "8443")
Assert ((Read-BureauInstallPort 7891) -eq 8443) "Invalid ports must be rejected"
Set-Responses @("")
$default = Join-Path $repo "default-bureau"
Assert ((Read-BureauInstallDirectory $default $repo) -eq $default) "Enter must select the default directory"
Set-Responses @("2")
Assert ((Read-BureauInstallDirectory $default $repo) -eq (Join-Path $repo "bureau")) "Wrong current-directory choice"
Set-Responses @("invalid", "3", "", "3", "custom")
Assert ((Read-BureauInstallDirectory $default $repo) -eq (Join-Path $repo "custom")) "Wrong custom-directory choice"
Set-Responses @("3", $default)
Assert ((Read-BureauInstallDirectory $default $repo) -eq $default) "Wrong absolute custom directory"

$probe = Join-Path ([IO.Path]::GetTempPath()) ("bureau-handoff-test-" + [guid]::NewGuid())
$legacyInstaller = Join-Path $probe "legacy.ps1"
$currentInstaller = Join-Path $probe "current.ps1"
$failingInstaller = Join-Path $probe "failing.ps1"
$originalHandoff = $env:BUREAU_INSTALL_SELECTED_PORT
New-Item -ItemType Directory -Path $probe | Out-Null
try {
    Set-Content -LiteralPath $legacyInstaller -Value 'param([ValidatePattern("\A[0-9]{1,5}\z")][string]$Port) $Port'
    Set-Content -LiteralPath $currentInstaller -Value '$env:BUREAU_INSTALL_SELECTED_PORT'
    Set-Content -LiteralPath $failingInstaller -Value 'throw "handoff failure"'
    $env:BUREAU_INSTALL_SELECTED_PORT = "existing"
    Assert ((Invoke-BureauClonedInstaller $legacyInstaller @{} 8443) -eq "8443") "Legacy release must receive its port parameter"
    Assert ((Invoke-BureauClonedInstaller $currentInstaller @{} 8444) -eq "8444") "Current release must receive the selected port"
    try {
        Invoke-BureauClonedInstaller $failingInstaller @{} 8445
        throw "Expected handoff failure"
    } catch {
        Assert ($_.Exception.Message -eq "handoff failure") "Unexpected handoff error: $_"
    }
    Assert ($env:BUREAU_INSTALL_SELECTED_PORT -eq "existing") "Handoff environment must be restored after failure"
} finally {
    $env:BUREAU_INSTALL_SELECTED_PORT = $originalHandoff
    Remove-Item -LiteralPath $legacyInstaller, $currentInstaller, $failingInstaller -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $probe
}

$priorTemp = $env:TEMP
$priorLocalAppData = $env:LOCALAPPDATA
$priorHandoff = $env:BUREAU_INSTALL_SELECTED_PORT
$priorInstallDirectory = $env:BUREAU_INSTALL_DIR
$testConfigDirectory = $null
$testPortFile = $null
try {
    $env:TEMP = [IO.Path]::GetTempPath()
    $env:LOCALAPPDATA = Join-Path $env:TEMP ("bureau-prompt-test-" + [guid]::NewGuid())
    $env:BUREAU_INSTALL_SELECTED_PORT = $null
    $env:BUREAU_INSTALL_DIR = $null
    $testConfigDirectory = Join-Path $env:LOCALAPPDATA "Bureau"
    $testPortFile = Join-Path $testConfigDirectory "bureau_tls_port"
    New-Item -ItemType Directory -Path $testConfigDirectory -Force | Out-Null
    [IO.File]::WriteAllText($testPortFile, "8444`n")
    function Get-Command { throw "Prerequisite lookup reached" }
    foreach ($initialPort in @($null, "", "not-a-port", "8443")) {
        Set-Responses @("", "")
        try {
            & {
                param($initialPort, $source)
                $Port = $initialPort
                Invoke-Expression $source
            } $initialPort $source
            throw "Installer did not reach prerequisite lookup"
        } catch {
            Assert ($_.Exception.Message -like "*Prerequisite lookup reached*") "Unexpected installer error: $_"
        }
        Assert ($responses.Count -eq 0) "Installer must ask for port and directory"
    }
    Set-Responses @("")
    try {
        & $install -RepoPath $repo
        throw "Installer did not reach prerequisite lookup"
    } catch {
        Assert ($_.Exception.Message -like "*Prerequisite lookup reached*") "Unexpected checkout error: $_"
    }
    Assert ($responses.Count -eq 0) "Existing checkout must only ask for the port"
    Assert ($prompts[0] -like "*8444*") "Existing checkout must offer the saved port"
} finally {
    Remove-Item Function:\Get-Command -ErrorAction SilentlyContinue
    if ($testPortFile) { Remove-Item -LiteralPath $testPortFile -ErrorAction SilentlyContinue }
    if ($testConfigDirectory) { Remove-Item -LiteralPath $testConfigDirectory -ErrorAction SilentlyContinue }
    if ($env:LOCALAPPDATA -ne $priorLocalAppData) { Remove-Item -LiteralPath $env:LOCALAPPDATA -ErrorAction SilentlyContinue }
    $env:TEMP = $priorTemp
    $env:LOCALAPPDATA = $priorLocalAppData
    $env:BUREAU_INSTALL_SELECTED_PORT = $priorHandoff
    $env:BUREAU_INSTALL_DIR = $priorInstallDirectory
}

Write-Host "OK: Windows installer prompts and Invoke-Expression."
