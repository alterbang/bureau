param(
    [switch]$Full
)

$ErrorActionPreference = "Continue"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Virtualenv Windows non trovato: $python"
}

$tests = @(
    "test_async_host.py",
    "test_async_db.py",
    "test_app_factory.py",
    "test_provider_module.py",
    "test_sdk_runner.py",
    "test_sdk_interactions.py",
    "test_sdk_streams_async.py",
    "test_rewind_service.py",
    "test_claude_provider.py",
    "test_codex_provider.py",
    "test_antigravity_provider.py",
    "test_copilot_studio.py",
    "test_directline_settings.py",
    "test_async_chat.py",
    "test_job_runtime.py",
    "test_http_behavior.py"
)

$results = New-Object System.Collections.Generic.List[object]
function Invoke-Check {
    param([string]$Name, [string]$Executable, [string[]]$Arguments)
    Write-Host "`n=== $Name ==="
    try {
        & $Executable @Arguments 2>&1 | ForEach-Object { Write-Host "$_" }
        $code = $LASTEXITCODE
        if ($null -eq $code) { $code = 1 }
    } catch {
        Write-Host "Errore durante l'esecuzione: $_"
        $code = 1
    }
    $script:results.Add([pscustomobject]@{ Name = $Name; ExitCode = $code })
    Write-Host "Codice uscita: $code"
}

Push-Location -LiteralPath $repo
try {
    foreach ($test in $tests) {
        Invoke-Check $test $python @("-m", "unittest", "discover", "-s", "tests", "-p", $test)
    }
    if ($Full) {
        Invoke-Check "Suite Python completa" $python @("-m", "unittest", "discover", "-s", "tests")
        $node = Get-Command node -ErrorAction Stop
        $git = Get-Command git -ErrorAction Stop
        Invoke-Check "Suite JavaScript" $node.Source @("tests/run_js_tests.js")
        Invoke-Check "Sintassi JavaScript" $node.Source @("--check", "static/app.js")
        Invoke-Check "Whitespace Git" $git.Source @("-c", "core.whitespace=cr-at-eol", "diff", "--check")
    }
} finally {
    Pop-Location
}

Write-Host "`n=== Riepilogo fase 3 ==="
foreach ($result in $results) {
    Write-Host ("{0}: {1}" -f $result.Name, $(if ($result.ExitCode -eq 0) { "OK" } else { "FALLITO" }))
}
if (@($results | Where-Object { $_.ExitCode -ne 0 }).Count -gt 0) { exit 1 }
exit 0
