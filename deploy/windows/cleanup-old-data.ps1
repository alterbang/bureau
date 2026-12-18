<#
.SYNOPSIS
Elimina le copie precedenti dei dati Bureau dopo la migrazione verificata.

.DESCRIPTION
Eseguire con Bureau e il lanciatore fermi, dopo aver verificato la migrazione.
Le sessioni e la configurazione native Copilot non vengono eliminate.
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
foreach ($directory in @($source, $destination)) {
    if (-not (Test-Path -LiteralPath $directory -PathType Container)) {
        throw "Directory non trovata: $directory"
    }
    if ((Get-Item -LiteralPath $directory -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Directory collegata non supportata: $directory"
    }
}
foreach ($directory in @($source, $destination)) {
    $current = Get-Item -LiteralPath $directory -Force
    while ($null -ne $current) {
        if ($current.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Percorso con collegamento non supportato: $($current.FullName)"
        }
        $current = $current.Parent
    }
}

$task = @(Get-ScheduledTask -TaskPath "\" | Where-Object { $_.TaskName -eq "Bureau" })
if ($task | Where-Object { $_.State -eq "Running" }) {
    throw "L'attivita pianificata Bureau e ancora in esecuzione. Arrestala prima della pulizia."
}
. (Join-Path $PSScriptRoot "_service.ps1")
$httpsPort = Get-BureauPort -ConfigDirectory $destination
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
    throw "Un processo Bureau o il suo lanciatore risulta ancora attivo. Arrestalo prima della pulizia."
}

foreach ($name in @("bureau.db", "bureau_auth", "bureau_secret")) {
    $path = Join-Path $destination $name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "File migrato mancante: $path"
    }
    if ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "File migrato collegato non supportato: $path"
    }
}
$verifyCode = @'
from pathlib import Path
import sqlite3
import sys

path = Path(sys.argv[1])
with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
    result = db.execute("PRAGMA quick_check").fetchall()
    if result != [("ok",)]:
        raise RuntimeError("Verifica del database fallita: " + repr(result))
'@
$verifyCode | & $python - (Join-Path $destination "bureau.db")
if ($LASTEXITCODE -ne 0) {
    throw "Verifica del database migrato non riuscita: nessun file eliminato."
}

$names = @(
    "bureau.db", "bureau.db-wal", "bureau.db-shm", "bureau.db-journal",
    "bureau_auth", "bureau_secret", "bureau_tls", "bureau_tls_port", "bureau_directline",
    "bureau_chat_transfer", "bureau_push", "bureau_uploads"
)
$items = @()
foreach ($name in $names) {
    $item = Join-Path $source $name
    if (-not (Test-Path -LiteralPath $item)) { continue }
    $oldItem = Get-Item -LiteralPath $item -Force
    if ($oldItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Collegamento non supportato: $item. Nessun file eliminato."
    }
    if ($oldItem.PSIsContainer -and @(Get-ChildItem -LiteralPath $item -Force -Recurse |
        Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }).Count) {
        throw "La directory $item contiene collegamenti non supportati. Nessun file eliminato."
    }
    if ($name -notin @("bureau.db-wal", "bureau.db-shm", "bureau.db-journal")) {
        $newItemPath = Join-Path $destination $name
        if (-not (Test-Path -LiteralPath $newItemPath)) {
            throw "Copia migrata mancante: $newItemPath. Nessun file eliminato."
        }
        $newItem = Get-Item -LiteralPath $newItemPath -Force
        if (($newItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            ($oldItem.PSIsContainer -ne $newItem.PSIsContainer)) {
            throw "Copia migrata non valida: $newItemPath. Nessun file eliminato."
        }
    }
    $items += $item
}
if (-not $items.Count) {
    Write-Host "Nessun dato Bureau precedente da eliminare."
    return
}
Write-Host "Verranno eliminati definitivamente questi dati precedenti:"
$items | ForEach-Object { Write-Host "  $_" }
if ((Read-Host "Digita ELIMINA per confermare") -cne "ELIMINA") {
    Write-Host "Pulizia annullata; nessun file eliminato."
    return
}
foreach ($item in $items) {
    try {
        Remove-Item -LiteralPath $item -Recurse -Force -ErrorAction Stop
    } catch {
        throw "Pulizia parziale: impossibile eliminare $item. Dettaglio: $_"
    }
    Write-Host "Eliminato: $item"
}
Write-Host "Pulizia completata. Le sessioni e i dati nativi Copilot restano in $source."
