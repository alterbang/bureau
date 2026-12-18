$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$script = Join-Path $repo "deploy\windows\cleanup-old-data.ps1"
$python = Join-Path $repo ".venv\Scripts\python.exe"
$temp = Join-Path ([System.IO.Path]::GetTempPath()) ("bureau-cleanup-test-" + [guid]::NewGuid())
$oldProfile = $env:USERPROFILE
$oldLocalAppData = $env:LOCALAPPDATA
$global:BureauCleanupState = @{ Running = $false; Confirmation = "NO" }

function Assert($condition, $message) {
    if (-not $condition) { throw $message }
}
function Get-ScheduledTask {
    param($TaskPath)
    if ($global:BureauCleanupState.Running) {
        [pscustomobject]@{ TaskName = "Bureau"; State = "Running" }
    }
}
function Get-NetTCPConnection {
    param($State)
    if ($global:BureauCleanupState.Listening) { [pscustomobject]@{ LocalPort = 8443 } }
}
function Get-CimInstance { param($ClassName) }
function Read-Host { param($Prompt) return $global:BureauCleanupState.Confirmation }

try {
    $env:USERPROFILE = Join-Path $temp "profile"
    $env:LOCALAPPDATA = Join-Path $temp "local"
    $source = Join-Path $env:USERPROFILE ".copilot"
    $destination = Join-Path $env:LOCALAPPDATA "Bureau"
    New-Item -ItemType Directory -Path $source, $destination -Force | Out-Null
    foreach ($directory in @($source, $destination)) {
        Set-Content -LiteralPath (Join-Path $directory "bureau_auth") -Value "hash"
        Set-Content -LiteralPath (Join-Path $directory "bureau_secret") -Value "secret"
        New-Item -ItemType Directory -Path (Join-Path $directory "bureau_tls") | Out-Null
        Set-Content -LiteralPath (Join-Path $directory "bureau_tls\ca.crt") -Value "cert"
        & $python -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('create table prova (value text)'); c.commit(); c.close()" (Join-Path $directory "bureau.db")
        Assert ($LASTEXITCODE -eq 0) "Creazione database di prova fallita"
    }
    New-Item -ItemType Directory -Path (Join-Path $source "session-state") | Out-Null
    Set-Content -LiteralPath (Join-Path $source "bureau-sdk.lock") -Value "lock"
    Set-Content -LiteralPath (Join-Path $source "bureau.db-wal") -Value "journal"

    $global:BureauCleanupState.Running = $true
    $rejected = $false
    try { & $script } catch { $rejected = $true }
    Assert $rejected "Task attivo non rilevato"
    $global:BureauCleanupState.Running = $false

    Set-Content -LiteralPath (Join-Path $destination "bureau_tls_port") -Value "8443" -Encoding Ascii
    $global:BureauCleanupState.Listening = $true
    $rejected = $false
    try { & $script } catch { $rejected = $_.Exception.Message -like "*8443*" }
    Assert $rejected "Porta personalizzata in uso non rilevata"
    $global:BureauCleanupState.Listening = $false

    Remove-Item -LiteralPath (Join-Path $destination "bureau_tls") -Recurse
    $rejected = $false
    try { & $script } catch { $rejected = $true }
    Assert $rejected "Copia mancante non rilevata"
    Assert (Test-Path -LiteralPath (Join-Path $source "bureau.db")) "Database eliminato prematuramente"
    New-Item -ItemType Directory -Path (Join-Path $destination "bureau_tls") | Out-Null

    & $script
    Assert (Test-Path -LiteralPath (Join-Path $source "bureau.db")) "Annullamento ignorato"
    $global:BureauCleanupState.Confirmation = "ELIMINA"
    & $script
    foreach ($name in @("bureau.db", "bureau.db-wal", "bureau_auth", "bureau_secret", "bureau_tls")) {
        Assert (-not (Test-Path -LiteralPath (Join-Path $source $name))) "Dato precedente non eliminato: $name"
    }
    Assert (Test-Path -LiteralPath (Join-Path $source "session-state")) "Sessioni native eliminate"
    Assert (Test-Path -LiteralPath (Join-Path $source "bureau-sdk.lock")) "Lock Copilot eliminato"
    Assert (Test-Path -LiteralPath (Join-Path $destination "bureau.db")) "Database migrato eliminato"
    Write-Host "OK: controlli, conferma e conservazione dati nativi Copilot."
} finally {
    $env:USERPROFILE = $oldProfile
    $env:LOCALAPPDATA = $oldLocalAppData
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Recurse -Force }
    Remove-Variable -Name BureauCleanupState -Scope Global
}
