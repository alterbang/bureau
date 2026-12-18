<#
.SYNOPSIS
Copia i dati Bureau dalla precedente directory Copilot alla directory Windows.

.DESCRIPTION
Eseguire con Bureau e il suo lanciatore completamente fermi. La destinazione
non deve esistere. I dati originali e le sessioni native Copilot restano intatti.
#>
$ErrorActionPreference = "Stop"

if (-not $env:USERPROFILE -or -not $env:LOCALAPPDATA) {
    throw "USERPROFILE e LOCALAPPDATA devono essere disponibili."
}

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$python = Join-Path $repo ".venv\Scripts\python.exe"
$source = Join-Path $env:USERPROFILE ".copilot"
$destination = Join-Path $env:LOCALAPPDATA "Bureau"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Virtualenv non trovato: $python"
}
foreach ($name in @("bureau.db", "bureau_auth", "bureau_secret")) {
    if (-not (Test-Path -LiteralPath (Join-Path $source $name) -PathType Leaf)) {
        throw "File precedente mancante: $(Join-Path $source $name)"
    }
}
if (Test-Path -LiteralPath $destination) {
    throw "La destinazione $destination esiste gia: non e stata modificata. Verifica e conserva i dati attuali prima di rinominarla."
}

$task = @(Get-ScheduledTask -TaskPath "\" | Where-Object { $_.TaskName -eq "Bureau" })
if ($task | Where-Object { $_.State -eq "Running" }) {
    throw "L'attivita pianificata Bureau e ancora in esecuzione. Arrestala prima di migrare."
}
. (Join-Path $PSScriptRoot "_service.ps1")
$httpsPort = Get-BureauPort -ConfigDirectory $source
$listeners = @(Get-NetTCPConnection -State Listen -ErrorAction Stop |
    Where-Object { $_.LocalPort -eq $httpsPort })
if ($listeners.Count) {
    throw "La porta Bureau ($httpsPort) e ancora occupata. Arresta Bureau e verifica i processi."
}
$processes = @(Get-CimInstance Win32_Process -ErrorAction Stop)
$running = @($processes | Where-Object {
    $_.CommandLine -and (
        ($_.Name -match '(?i)^python(?:w|[0-9.]*)?\.exe$' -and
            $_.CommandLine -match '(?i)(?:^|[\\/\s"''])app\.py(?:["''\s]|$)') -or
        ($_.Name -match '(?i)^(?:powershell|pwsh)\.exe$' -and
            $_.CommandLine -match '(?i)run-bureau\.ps1(?:["''\s]|$)')
    )
})
if ($running.Count) {
    throw "Un processo Bureau o il suo lanciatore risulta ancora attivo. Arrestalo prima di migrare."
}

$staging = Join-Path $env:LOCALAPPDATA ("Bureau-migrazione-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $staging -ErrorAction Stop | Out-Null
Write-Host "Copia temporanea: $staging"

$backupCode = @'
from pathlib import Path
import sqlite3
import sys

source = Path(sys.argv[1])
destination = Path(sys.argv[2])
with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as src:
    with sqlite3.connect(destination) as dst:
        src.backup(dst)
        result = dst.execute("PRAGMA quick_check").fetchall()
        if result != [("ok",)]:
            raise RuntimeError("Verifica del database fallita: " + repr(result))
'@

try {
    $backupCode | & $python - (Join-Path $source "bureau.db") (Join-Path $staging "bureau.db")
    if ($LASTEXITCODE -ne 0) {
        throw "Copia o verifica del database non riuscita."
    }
    foreach ($name in @(
        "bureau_auth", "bureau_secret", "bureau_tls", "bureau_tls_port", "bureau_directline",
        "bureau_chat_transfer", "bureau_push", "bureau_uploads"
    )) {
        $item = Join-Path $source $name
        if (Test-Path -LiteralPath $item) {
            Copy-Item -LiteralPath $item -Destination $staging -Recurse -Force -ErrorAction Stop
        }
    }
    [System.IO.Directory]::Move($staging, $destination)
} catch {
    throw "Migrazione non completata. I dati originali sono invariati; controlla la copia temporanea $staging. Dettaglio: $_"
}

Write-Host "Dati copiati in $destination. Gli originali rimangono in $source."
Write-Host "Avvia Bureau e verifica accesso, impostazioni e chat prima di eliminare le vecchie copie."
