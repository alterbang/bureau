param(
    [int]$Port = 7891
)

$ErrorActionPreference = "Stop"

function Get-ListenerId {
    $connections = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction Stop)
    $owners = @($connections | Select-Object -ExpandProperty OwningProcess -Unique)
    if ($owners.Count -ne 1) {
        throw "Atteso un solo processo in ascolto sulla porta $Port; trovati: $($owners.Count)"
    }
    return [int]$owners[0]
}

function Get-ProcessSnapshot {
    return @(Get-CimInstance Win32_Process -ErrorAction Stop |
        Select-Object ProcessId, ParentProcessId, Name, CreationDate)
}

try {
    $oldId = Get-ListenerId
    $before = @(Get-ProcessSnapshot)
    $old = @($before | Where-Object { $_.ProcessId -eq $oldId })
    if ($old.Count -ne 1 -or -not $old[0].CreationDate) {
        throw "Impossibile identificare il processo Bureau sulla porta $Port."
    }

    $ids = @{}
    $ids[$oldId] = $true
    do {
        $added = $false
        foreach ($process in $before) {
            if ($ids.ContainsKey([int]$process.ParentProcessId) -and
                    -not $ids.ContainsKey([int]$process.ProcessId)) {
                $ids[[int]$process.ProcessId] = $true
                $added = $true
            }
        }
    } while ($added)
    $observed = @($before | Where-Object { $ids.ContainsKey([int]$_.ProcessId) })
    if (@($observed | Where-Object { -not $_.CreationDate }).Count -gt 0) {
        throw "Data di avvio non disponibile per un processo osservato."
    }
    Write-Host "`nProcesso Bureau e discendenti osservati prima del riavvio:"
    $observed | Format-Table ProcessId, ParentProcessId, Name, CreationDate -AutoSize | Out-Host
    if ($observed.Count -lt 2) {
        throw "Nessun processo figlio osservato: esegui prima uno smoke Copilot e Codex, poi riprova."
    }

    Write-Host "`nVai in Impostazioni e seleziona Riavvia servizio."
    Write-Host "Attendi il ritorno di Bureau in HTTPS, poi premi Invio."
    [void](Read-Host)

    $newId = Get-ListenerId
    $after = @(Get-ProcessSnapshot)
    $new = @($after | Where-Object { $_.ProcessId -eq $newId })
    if ($new.Count -ne 1 -or -not $new[0].CreationDate) {
        throw "Impossibile identificare il nuovo processo in ascolto."
    }
    $remaining = @(
        foreach ($previous in $observed) {
            $after | Where-Object {
                $_.ProcessId -eq $previous.ProcessId -and
                $_.CreationDate -eq $previous.CreationDate
            }
        }
    )
    if ($remaining.Count -gt 0) {
        Write-Host "`nProcessi precedenti ancora presenti:"
        $remaining | Format-Table ProcessId, ParentProcessId, Name, CreationDate -AutoSize | Out-Host
        throw "Verifica fallita: processi precedenti ancora presenti."
    }
    Write-Host "`nOK: processo precedente e discendenti osservati sono terminati."
    Write-Host "Nuovo processo in ascolto: PID $newId (avviato $($new[0].CreationDate))."
    Write-Host "Per verificare il lock, esegui ora lo smoke reale Copilot e verifica che passi."
    Write-Host "Il controllo riguarda solo i discendenti presenti nello snapshot iniziale."
    exit 0
} catch {
    [Console]::Error.WriteLine("Verifica non completata: $($_.Exception.Message)")
    exit 1
}
