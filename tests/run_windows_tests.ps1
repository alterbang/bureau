$ErrorActionPreference = "Continue"

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $repo ".venv\Scripts\python.exe"
$powershell = (Get-Command powershell.exe -ErrorAction SilentlyContinue).Source
$node = (Get-Command node -ErrorAction SilentlyContinue).Source
$git = (Get-Command git -ErrorAction SilentlyContinue).Source

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Virtualenv Windows non trovato: $python"
}
foreach ($tool in @(
    @{ Name = "powershell.exe"; Path = $powershell },
    @{ Name = "node"; Path = $node },
    @{ Name = "git"; Path = $git }
)) {
    if (-not $tool.Path) {
        throw "Comando richiesto non trovato: $($tool.Name)"
    }
}

$results = New-Object System.Collections.Generic.List[object]

function Invoke-Check {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Executable,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )

    Write-Host "`n=== $Name ==="
    try {
        & $Executable @Arguments 2>&1 | ForEach-Object { Write-Host "$_" }
        $code = $LASTEXITCODE
        if ($null -eq $code) { $code = 0 }
    } catch {
        Write-Host "Errore durante l'esecuzione: $_"
        $code = 1
    }

    $script:results.Add([pscustomobject]@{
        Name = $Name
        ExitCode = $code
    })
    if ($code -eq 0) {
        Write-Host "ESITO: OK"
    } else {
        Write-Host "ESITO: FALLITO (codice $code)"
    }
}

$previousLocation = Get-Location
try {
    Set-Location -LiteralPath $repo

    Invoke-Check "Dipendenze suite Python" $python @(
        "-m", "pip", "install", "-r", "requirements/test.txt",
        "-c", "constraints.txt"
    )
    Invoke-Check "Suite Python completa" $python @(
        "-m", "unittest", "discover", "-s", "tests"
    )
    Invoke-Check "Suite JavaScript" $node @(
        "tests/run_js_tests.js"
    )
    Invoke-Check "Sintassi JavaScript" $node @(
        "--check", "static/app.js"
    )
    Invoke-Check "Whitespace Git (CRLF)" $git @(
        "-c", "core.whitespace=cr-at-eol", "diff", "--check"
    )

    foreach ($test in @(
        "test_windows_install.ps1",
        "test_windows_installer_prompts.ps1",
        "test_windows_uninstall.ps1",
        "test_windows_migrate_data.ps1",
        "test_windows_cleanup_data.ps1"
    )) {
        Invoke-Check $test $powershell @(
            "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", (Join-Path $repo "tests\$test")
        )
    }
} finally {
    Set-Location -LiteralPath $previousLocation
}

Write-Host "`n=== Riepilogo verifiche Windows ==="
$results | ForEach-Object {
    $status = if ($_.ExitCode -eq 0) { "OK" } else { "FALLITO" }
    Write-Host ("{0}: {1}" -f $_.Name, $status)
}

$failed = @($results | Where-Object { $_.ExitCode -ne 0 })
Write-Host ("`nVerifiche superate: {0}/{1}" -f ($results.Count - $failed.Count), $results.Count)
if ($failed.Count -gt 0) { exit 1 }
exit 0
