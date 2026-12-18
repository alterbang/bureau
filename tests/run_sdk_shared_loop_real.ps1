[CmdletBinding()]
param(
    [string]$ProfilePath,
    [string]$CopilotPath,
    [string]$ClaudePath,
    [switch]$Calibrate,
    [ValidateRange(1, 120)]
    [int]$CalibrationSeconds = 10,
    [ValidateRange(100, 30000)]
    [int]$ThresholdMs
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $repo ".venv\Scripts\python.exe"
$test = Join-Path $repo "tests\sdk_shared_loop_real.py"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Virtualenv Windows non trovato: $python"
}

if (-not $Calibrate) {
    foreach ($parameter in @(
        @{ Name = "ProfilePath"; Value = $ProfilePath },
        @{ Name = "CopilotPath"; Value = $CopilotPath },
        @{ Name = "ClaudePath"; Value = $ClaudePath }
    )) {
        if ([string]::IsNullOrWhiteSpace($parameter.Value)) {
            throw "Specificare -$($parameter.Name) per la prova reale."
        }
    }
    if ($ThresholdMs -eq 0) {
        throw "Specificare -ThresholdMs con la soglia calibrata per questo host."
    }

    $profile = (Resolve-Path -LiteralPath $ProfilePath).Path
    $trimSeparators = [char[]]@([char]92, [char]47)
    $profileFullPath = [System.IO.Path]::GetFullPath($profile).TrimEnd($trimSeparators)
    $userHomes = @(
        $HOME,
        [Environment]::GetFolderPath([Environment+SpecialFolder]::UserProfile)
    )
    foreach ($userHome in $userHomes) {
        if (
            -not [string]::IsNullOrWhiteSpace($userHome) -and
            [string]::Equals(
                $profileFullPath,
                [System.IO.Path]::GetFullPath($userHome).TrimEnd($trimSeparators),
                [System.StringComparison]::OrdinalIgnoreCase
            )
        ) {
            throw "Usare un profilo temporaneo dedicato, mai il profilo Windows personale."
        }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $profile ".bureau-test-profile") -PathType Leaf)) {
        throw "Creare .bureau-test-profile nel profilo temporaneo già autenticato."
    }
    foreach ($path in @(
        @{ Name = "CopilotPath"; Value = $CopilotPath },
        @{ Name = "ClaudePath"; Value = $ClaudePath }
    )) {
        if (-not (Test-Path -LiteralPath $path.Value -PathType Leaf)) {
            throw "$($path.Name) non trovato: $($path.Value)"
        }
    }
}

$environmentNames = @(
    "BUREAU_TEST_SHARED_SDK",
    "BUREAU_TEST_SHARED_LOOP_HOME",
    "BUREAU_TEST_COPILOT_BIN",
    "BUREAU_TEST_CLAUDE_BIN"
)
$previousEnvironment = @{}
foreach ($name in $environmentNames) {
    $previousEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
}
$previousLocation = Get-Location

try {
    Set-Location -LiteralPath $repo
    if ($Calibrate) {
        & $python $test --calibrate --calibration-seconds $CalibrationSeconds
    } else {
        Write-Warning "La prova reale usa SDK e CLI autenticati e può consumare quota."
        Write-Host "Verrà usato solo il profilo temporaneo indicato; non copiare qui credenziali personali."

        $env:BUREAU_TEST_SHARED_SDK = "1"
        $env:BUREAU_TEST_SHARED_LOOP_HOME = $profile
        $env:BUREAU_TEST_COPILOT_BIN = (Resolve-Path -LiteralPath $CopilotPath).Path
        $env:BUREAU_TEST_CLAUDE_BIN = (Resolve-Path -LiteralPath $ClaudePath).Path
        & $python $test --threshold-ms $ThresholdMs
    }
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) {
        throw "La prova è terminata con codice $exitCode."
    }
} finally {
    Set-Location -LiteralPath $previousLocation
    foreach ($name in $environmentNames) {
        [Environment]::SetEnvironmentVariable($name, $previousEnvironment[$name], "Process")
    }
}
