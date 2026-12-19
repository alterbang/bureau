<#
.SYNOPSIS
Installs and starts Bureau on Windows.

.DESCRIPTION
Installs missing prerequisites and base dependencies, preserves or configures
the login password, registers automatic startup, and verifies HTTPS readiness.
#>
param(
    [string]$RepoPath = "",
    [string]$TaskName = "Bureau",
    [string[]]$Providers = @()
)

$ErrorActionPreference = "Stop"
if ([string]::IsNullOrWhiteSpace($RepoPath)) {
    if ($PSScriptRoot) { $RepoPath = Join-Path $PSScriptRoot "..\.." }
    else { $RepoPath = $env:TEMP }
}
$RepoPath = (Resolve-Path -LiteralPath $RepoPath).Path
if (-not $env:LOCALAPPDATA) {
    throw "LOCALAPPDATA is not set for the current user."
}

function Read-BureauInstallPort {
    param([int]$DefaultPort)
    while ($true) {
        $value = Read-Host "HTTPS port (Enter for $DefaultPort)"
        if ($null -eq $value) { throw "HTTPS port input was closed." }
        if ($value -eq "") { return $DefaultPort }
        if ($value -cmatch '\A[0-9]{1,5}\z' -and [int]$value -ge 1 -and [int]$value -le 65535) {
            return [int]$value
        }
        Write-Host "Enter an integer from 1 to 65535."
    }
}

function Read-BureauInstallDirectory {
    param([string]$DefaultDirectory, [string]$CurrentDirectory)
    while ($true) {
        Write-Host "Installation directory:"
        Write-Host "  1. $DefaultDirectory (default)"
        Write-Host "  2. $(Join-Path $CurrentDirectory 'bureau')"
        Write-Host "  3. Choose a directory"
        $choice = Read-Host "Choose 1, 2, or 3 (Enter for 1)"
        if ($null -eq $choice) { throw "Installation directory input was closed." }
        switch ($choice) {
            { $_ -eq "" -or $_ -eq "1" } { return $DefaultDirectory }
            "2" { return (Join-Path $CurrentDirectory "bureau") }
            "3" {
                $path = Read-Host "Installation directory path"
                if ($null -eq $path) { throw "Installation directory input was closed." }
                if ([string]::IsNullOrWhiteSpace($path)) {
                    Write-Host "Enter a directory path."
                    break
                }
                if (-not [IO.Path]::IsPathRooted($path)) {
                    $path = Join-Path $CurrentDirectory $path
                }
                return [IO.Path]::GetFullPath($path)
            }
            default { Write-Host "Choose 1, 2, or 3." }
        }
    }
}

function Invoke-BureauClonedInstaller {
    param([string]$Installer, [hashtable]$Arguments, [int]$SelectedPort)
    if ((Get-Command -Name $Installer).Parameters.ContainsKey("Port")) {
        $Arguments.Port = [string]$SelectedPort
        & $Installer @Arguments
    } else {
        $previousHandoffPort = $env:BUREAU_INSTALL_SELECTED_PORT
        try {
            $env:BUREAU_INSTALL_SELECTED_PORT = [string]$SelectedPort
            & $Installer @Arguments
        } finally {
            $env:BUREAU_INSTALL_SELECTED_PORT = $previousHandoffPort
        }
    }
}

$configDirectory = Join-Path $env:LOCALAPPDATA "Bureau"
$savedPortPath = Join-Path $configDirectory "bureau_tls_port"
$savedPort = 7891
if (Test-Path -LiteralPath $savedPortPath) {
    $savedPortValue = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($savedPortPath)).TrimEnd([char[]]"`r`n")
    if ($savedPortValue -cnotmatch '\A[0-9]{1,5}\z' -or [int]$savedPortValue -lt 1 -or [int]$savedPortValue -gt 65535) {
        throw "Invalid HTTPS port in $savedPortPath (expected 1 to 65535)."
    }
    $savedPort = [int]$savedPortValue
}
$handoffPort = $env:BUREAU_INSTALL_SELECTED_PORT
if ($handoffPort) {
    if ($handoffPort -cnotmatch '\A[0-9]{1,5}\z' -or [int]$handoffPort -lt 1 -or [int]$handoffPort -gt 65535) {
        throw "Invalid installer port handoff."
    }
    $httpsPort = [int]$handoffPort
} else {
    $httpsPort = Read-BureauInstallPort -DefaultPort $savedPort
}

$hasCheckout = Test-Path -LiteralPath (Join-Path $RepoPath "app.py") -PathType Leaf
if (-not $hasCheckout) {
    $location = Get-Location
    if ($location.Provider.Name -ne "FileSystem") {
        throw "Choose a filesystem location before running the installer."
    }
    $defaultDirectory = if ($env:BUREAU_INSTALL_DIR) {
        $env:BUREAU_INSTALL_DIR
    } else {
        Join-Path $env:LOCALAPPDATA "Programs\Bureau"
    }
    $target = Read-BureauInstallDirectory -DefaultDirectory $defaultDirectory -CurrentDirectory $location.Path
    if (-not [IO.Path]::IsPathRooted($target)) { $target = Join-Path $location.Path $target }
    $target = [IO.Path]::GetFullPath($target)
}

function Refresh-UserPath {
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $env:Path = "$env:Path;$userPath;$machinePath"
}

function Find-BureauPython {
    foreach ($name in @("py.exe", "python.exe")) {
        $arguments = @()
        if ($name -eq "py.exe") { $arguments += "-3" }
        foreach ($command in (Get-Command $name -All -CommandType Application -ErrorAction SilentlyContinue)) {
            if ($command.Source -like "*\Microsoft\WindowsApps\*") { continue }
            & $command.Source @arguments -c 'import sys; sys.exit(sys.version_info < (3, 11))'
            if ($LASTEXITCODE -eq 0) { return $command }
        }
    }
}

function Get-BureauSdkRequirements {
    param([string[]]$SelectedSdks, [bool]$AutoSdks, [string]$PythonExe, [string]$RepoPath)
    if ($AutoSdks) {
        $detectedSdks = @(& $PythonExe (Join-Path $RepoPath "utilities\provider_readiness.py") --detect-sdk-clis)
        if ($LASTEXITCODE -ne 0) { throw "Provider CLI detection failed." }
        foreach ($sdk in $detectedSdks) {
            if ($sdk -notin @("copilot", "claude")) { throw "Unexpected detected SDK: $sdk" }
            Write-Host "Detected $sdk CLI; including its SDK."
            $SelectedSdks += $sdk
        }
    }
    foreach ($sdk in ($SelectedSdks | Select-Object -Unique)) {
        $sdkReq = Join-Path $RepoPath "requirements\$sdk.txt"
        if (-not (Test-Path -LiteralPath $sdkReq -PathType Leaf)) {
            throw "Requirements file not found: $sdkReq"
        }
        $sdkReq
    }
}

$pythonLauncher = Find-BureauPython
if (-not $pythonLauncher) {
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) { throw "Python 3.11+ is missing and winget is unavailable. Install Python and retry." }
    & $winget.Source install --id Python.Python.3.13 --exact --silent `
        --accept-package-agreements --accept-source-agreements --scope user
    if ($LASTEXITCODE -ne 0) { throw "Python installation failed." }
    Refresh-UserPath
    $pythonLauncher = Find-BureauPython
}
if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) {
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) { throw "Git is missing and winget is unavailable. Install Git and retry." }
    & $winget.Source install --id Git.Git --exact --silent `
        --accept-package-agreements --accept-source-agreements --scope user
    if ($LASTEXITCODE -ne 0) { throw "Git installation failed." }
    Refresh-UserPath
}
if (-not $pythonLauncher) { throw "Python 3.11+ was not found after installation." }
if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) {
    throw "Git was not found after installation."
}

if (-not $hasCheckout) {
    $repository = if ($env:BUREAU_REPOSITORY) { $env:BUREAU_REPOSITORY } else { "alterbang/bureau" }
    if ($repository -notmatch '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$') {
        throw "BUREAU_REPOSITORY must be an owner/name GitHub repository."
    }
    if (Test-Path -LiteralPath (Join-Path $target "app.py") -PathType Leaf) {
        $RepoPath = (Resolve-Path -LiteralPath $target).Path
    } else {
        if (Test-Path -LiteralPath $target) {
            throw "Install directory already exists and is not Bureau: $target"
        }
        Write-Host "Resolving the latest stable release of $repository..."
        $tag = $null
        $gh = Get-Command gh.exe -ErrorAction SilentlyContinue
        if ($gh) {
            $tag = & $gh.Source api "repos/$repository/releases/latest" --jq .tag_name 2>$null
            if ($LASTEXITCODE -ne 0) { $tag = $null }
        }
        if (-not $tag) {
            try {
                [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
                $release = Invoke-RestMethod -Uri "https://api.github.com/repos/$repository/releases/latest" `
                    -Headers @{ "User-Agent" = "Bureau-installer"; "Accept" = "application/vnd.github+json" }
                $tag = $release.tag_name
            } catch {
                throw "Could not read the latest stable GitHub Release. Check network and repository access. $_"
            }
        }
        if ($tag -cnotmatch '^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$') {
            throw "GitHub returned an unsupported stable release tag: $tag"
        }
        $gitExe = (Get-Command git.exe).Source
        $target = [IO.Path]::GetFullPath($target)
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        New-Item -ItemType Directory -Path $target | Out-Null
        function Invoke-InstallGit {
            & $gitExe -C $target @args
            if ($LASTEXITCODE -ne 0) { throw "Could not clone $repository at $tag (git $($args[0]))." }
        }
        Invoke-InstallGit init -q
        Invoke-InstallGit remote add origin "https://github.com/$repository.git"
        $tagRef = "refs/tags/$tag"
        Invoke-InstallGit fetch --no-tags origin "${tagRef}:$tagRef"
        Invoke-InstallGit checkout --detach $tagRef
        $RepoPath = (Resolve-Path -LiteralPath $target).Path
    }
    $clonedInstaller = Join-Path $RepoPath "deploy\windows\install.ps1"
    if (-not (Test-Path -LiteralPath (Join-Path $RepoPath "deploy\windows\_service.ps1") -PathType Leaf)) {
        throw "The selected revision predates the supervised installer. Use a release that includes it."
    }
    $installArguments = @{ RepoPath = $RepoPath; TaskName = $TaskName; Providers = $Providers }
    Invoke-BureauClonedInstaller -Installer $clonedInstaller -Arguments $installArguments -SelectedPort $httpsPort
    return
}

$requiredFiles = @(
    "app.py",
    "requirements\base.txt",
    "constraints.txt"
)
foreach ($relativePath in $requiredFiles) {
    $path = Join-Path $RepoPath $relativePath
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Required file not found: $path"
    }
}

$requirementFiles = @((Join-Path $RepoPath "requirements\base.txt"))
$selectedSdks = @()
$autoSdks = $true
foreach ($entry in $Providers) {
    foreach ($raw in ($entry -split ",")) {
        $item = $raw.Trim().ToLowerInvariant()
        if (-not $item) { continue }
        if ($item -eq "none" -or $item -eq "base") {
            $autoSdks = $false
            continue
        }
        if ($item -eq "all") {
            $selectedSdks += @("copilot", "claude")
        } elseif ($item -in @("copilot", "claude")) {
            $selectedSdks += $item
        } else {
            throw "Unsupported provider SDK '$item'. Valid values: none, copilot, claude, all."
        }
    }
}
if (-not $autoSdks -and $selectedSdks.Count) {
    throw "Provider SDK 'none' cannot be combined with other SDKs."
}

Import-Module ScheduledTasks
. (Join-Path $RepoPath "deploy\windows\_service.ps1")
$existingTask = Get-BureauTask -Repo $RepoPath -Name $TaskName
$pythonExe = Join-Path $RepoPath ".venv\Scripts\python.exe"
$savedPort = Get-BureauPort
if ($existingTask -and $existingTask.State -eq "Running") {
    if ($httpsPort -ne $savedPort) { throw "Stop Bureau before changing its HTTPS port." }
    if ($selectedSdks.Count) { throw "Stop Bureau before modifying its installed SDKs." }
    Wait-BureauHttps -Repo $RepoPath
    & $pythonExe (Join-Path $RepoPath "utilities\provider_readiness.py")
    if ($LASTEXITCODE -ne 0) { throw "Provider detection failed." }
    Write-Host "HTTPS URL: https://localhost:$httpsPort"
    Write-Host "Bureau is already running; dependencies and task settings were left unchanged."
    if ($autoSdks) { Write-Host "Stop Bureau and rerun the installer to detect and install SDKs." }
    return
}
if ($existingTask -and $existingTask.State -notin @("Ready", "Disabled")) {
    throw "Cannot install while the Bureau task is $($existingTask.State)."
}
Assert-BureauPortFree -Port $httpsPort
if (-not (Test-Path -LiteralPath $pythonExe -PathType Leaf)) {
    if ($pythonLauncher.Name -eq "py.exe") {
        $pythonArguments = @("-3", "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)")
        & $pythonLauncher.Source @pythonArguments
        if ($LASTEXITCODE -ne 0) {
            throw "Python Launcher cannot find Python 3.11 or newer."
        }
        $pythonArguments = @("-3", "-m", "venv", (Join-Path $RepoPath ".venv"))
    } else {
        & $pythonLauncher.Source -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
        if ($LASTEXITCODE -ne 0) {
            throw "Python 3.11 or newer is not available in PATH."
        }
        $pythonArguments = @("-m", "venv", (Join-Path $RepoPath ".venv"))
    }
    & $pythonLauncher.Source @pythonArguments
    if ($LASTEXITCODE -ne 0) {
        throw "Virtualenv creation failed. Install Python 3.11 or newer."
    }
}
if (-not (Test-Path -LiteralPath $pythonExe -PathType Leaf)) {
    throw "Virtualenv does not contain the expected Windows interpreter: $pythonExe"
}

$pythonVersionCheck = "import sys; print('Python', sys.version.split()[0]); raise SystemExit(0 if sys.version_info >= (3, 11) else 'Bureau requires Python 3.11 or newer')"
& $pythonExe -c $pythonVersionCheck
if ($LASTEXITCODE -ne 0) {
    throw "The virtualenv Python version is not supported."
}

$requirementFiles += @(Get-BureauSdkRequirements -SelectedSdks $selectedSdks -AutoSdks $autoSdks `
    -PythonExe $pythonExe -RepoPath $RepoPath)

$pipArgs = @("-m", "pip", "install")
foreach ($req in $requirementFiles) {
    $pipArgs += @("-r", $req)
}
$pipArgs += @("-c", (Join-Path $RepoPath "constraints.txt"))

Write-Host "`nInstalling Bureau dependencies..."
& $pythonExe @pipArgs
if ($LASTEXITCODE -ne 0) {
    throw "Dependency installation failed."
}

$authFile = Join-Path $configDirectory "bureau_auth"
New-Item -ItemType Directory -Path $configDirectory -Force | Out-Null
if (Test-Path -LiteralPath $authFile -PathType Leaf) {
    if ((Get-Item -LiteralPath $authFile).Length -eq 0) {
        throw "Password file exists but is empty: $authFile. It was not overwritten."
    }
    Write-Host "Existing password preserved: $authFile"
} else {
    Write-Host "`nCreate the Bureau login password. Input will not be echoed."
    $passwordSetup = @'
from getpass import getpass
from pathlib import Path
import os
from werkzeug.security import generate_password_hash

auth_file = Path(os.environ["LOCALAPPDATA"]) / "Bureau" / "bureau_auth"
password = getpass("New Bureau password: ")
confirmation = getpass("Repeat password: ")
if not password:
    raise SystemExit("Password cannot be empty.")
if password != confirmation:
    raise SystemExit("Passwords do not match.")
try:
    with auth_file.open("x", encoding="utf-8") as auth:
        auth.write(generate_password_hash(password))
        auth.write("\n")
except FileExistsError:
    raise SystemExit("Password file already exists; not overwritten.")
print("Password hash saved.")
'@
    $passwordSetup | & $pythonExe -
    if ($LASTEXITCODE -ne 0) {
        throw "Password setup failed."
    }
}

$launcher = Join-Path $RepoPath "deploy\windows\run-bureau.ps1"
if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) {
    throw "Service launcher not found: $launcher"
}
$wrapper = Join-Path $RepoPath "deploy\windows\run-hidden.py"
$pythonw = Join-Path $RepoPath ".venv\Scripts\pythonw.exe"
foreach ($path in @($wrapper, $pythonw)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Hidden service launcher not found: $path"
    }
}
$existingTask = Get-BureauTask -Repo $RepoPath -Name $TaskName
Assert-BureauPortFree -Port $httpsPort
$arguments = @(
    $wrapper, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
    "-ExecutionPolicy", "RemoteSigned", "-File", $launcher,
    "-RepoPath", $RepoPath, "-PythonExe", $pythonExe
)
$quoted = foreach ($argument in $arguments) {
    if ($argument.Contains('"')) { throw "Invalid task argument: $argument" }
    '"' + $argument + '"'
}
$action = New-ScheduledTaskAction -Execute $pythonw -WorkingDirectory $RepoPath `
    -Argument ($quoted -join " ")
if (-not $existingTask) {
    $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $TaskName -TaskPath "\" `
        -Description "Bureau (interactive user, hidden supervisor)" `
        -Action $action -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
} elseif ($existingTask.Actions[0].Execute -ne $pythonw) {
    Set-ScheduledTask -TaskName $existingTask.TaskName -TaskPath $existingTask.TaskPath `
        -Action $action | Out-Null
}
if ($existingTask -and $existingTask.State -eq "Disabled") {
    Enable-ScheduledTask -TaskName $existingTask.TaskName -TaskPath $existingTask.TaskPath | Out-Null
}
if ($httpsPort -ne $savedPort) {
    Set-BureauPort -ConfigDirectory $configDirectory -Port $httpsPort
}
& (Join-Path $RepoPath "deploy\windows\start.ps1")

Write-Host "`nUsing the checked-out Git revision; installation does not fetch updates."
Write-Host "HTTPS URL: https://localhost:$httpsPort"
$caCert = Join-Path $configDirectory "bureau_tls\ca.crt"
if (Test-Path -LiteralPath $caCert -PathType Leaf) {
    $fpScript = "import base64, hashlib, pathlib, sys; pem=pathlib.Path(sys.argv[1]).read_bytes(); der=base64.b64decode(b''.join(pem.splitlines()[1:-1])); print(':'.join(f'{b:02X}' for b in hashlib.sha256(der).digest()))"
    $fingerprint = & $pythonExe -c $fpScript $caCert 2>$null
    if ($LASTEXITCODE -eq 0 -and $fingerprint) {
        Write-Host "Local CA SHA-256 fingerprint: $fingerprint"
    }
} else {
    Write-Host "No local CA file at $caCert; use the issuer of the configured TLS certificate."
}
Write-Host "Service: running; automatic startup at user logon."
Write-Host "Logs: $(Join-Path $configDirectory 'bureau-service.log')"
Write-Host "Service management: deploy\windows\{start,stop,status,update,uninstall}.ps1"
& $pythonExe (Join-Path $RepoPath "utilities\provider_readiness.py")
if ($LASTEXITCODE -ne 0) { throw "Provider detection failed." }
Write-Host "Bureau installation complete."
