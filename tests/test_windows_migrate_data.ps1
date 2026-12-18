$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$script = Join-Path $repo "deploy\windows\migrate-data.ps1"
$python = Join-Path $repo ".venv\Scripts\python.exe"
$temp = Join-Path ([System.IO.Path]::GetTempPath()) ("bureau-migration-test-" + [guid]::NewGuid())
$oldProfile = $env:USERPROFILE
$oldLocalAppData = $env:LOCALAPPDATA
$global:BureauMigrationState = @{ Running = $false; Listening = $false; Process = $false }

function Assert($condition, $message) {
    if (-not $condition) { throw $message }
}
function Get-ScheduledTask {
    param($TaskPath)
    if ($global:BureauMigrationState.Running) {
        [pscustomobject]@{ TaskName = "Bureau"; State = "Running" }
    }
}
function Get-NetTCPConnection {
    param($State)
    if ($global:BureauMigrationState.Listening) {
        [pscustomobject]@{ LocalPort = 8443 }
    }
}
function Get-CimInstance {
    param($ClassName)
    if ($global:BureauMigrationState.Process) {
        [pscustomobject]@{ Name = "python.exe"; CommandLine = '"C:\Bureau\.venv\python.exe" app.py' }
    }
}

try {
    $env:USERPROFILE = Join-Path $temp "profile"
    $env:LOCALAPPDATA = Join-Path $temp "local"
    $source = Join-Path $env:USERPROFILE ".copilot"
    $destination = Join-Path $env:LOCALAPPDATA "Bureau"
    New-Item -ItemType Directory -Path $source, $env:LOCALAPPDATA -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $source "bureau_auth") -Value "hash"
    Set-Content -LiteralPath (Join-Path $source "bureau_secret") -Value "secret"
    Set-Content -LiteralPath (Join-Path $source "bureau_tls_port") -Value "8443" -Encoding Ascii
    New-Item -ItemType Directory -Path (Join-Path $source "bureau_tls") | Out-Null
    Set-Content -LiteralPath (Join-Path $source "bureau_tls\ca.crt") -Value "cert"
    New-Item -ItemType Directory -Path (Join-Path $source "session-state") | Out-Null
    & $python -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('create table prova (value text)'); c.execute('insert into prova values (?)', ('conservato',)); c.commit(); c.close()" (Join-Path $source "bureau.db")
    Assert ($LASTEXITCODE -eq 0) "Creazione database di prova fallita"

    foreach ($case in @("Running", "Listening", "Process")) {
        $global:BureauMigrationState[$case] = $true
        $rejected = $false
        try { & $script } catch { $rejected = $true }
        Assert $rejected "Attivita non rilevata: $case"
        Assert (-not (Test-Path -LiteralPath $destination)) "Destinazione creata durante $case"
        $global:BureauMigrationState[$case] = $false
    }

    & $script
    Assert (Test-Path -LiteralPath (Join-Path $destination "bureau_auth")) "Password non copiata"
    Assert (Test-Path -LiteralPath (Join-Path $destination "bureau_tls\ca.crt")) "Certificato non copiato"
    Assert ((Get-Content -LiteralPath (Join-Path $destination "bureau_tls_port")) -eq "8443") "Porta non copiata"
    Assert (Test-Path -LiteralPath (Join-Path $source "bureau.db")) "Database originale rimosso"
    Assert (-not (Test-Path -LiteralPath (Join-Path $destination "session-state"))) "Sessioni native copiate"
    & $python -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); assert c.execute('select value from prova').fetchone()[0] == 'conservato'; assert c.execute('pragma quick_check').fetchone()[0] == 'ok'" (Join-Path $destination "bureau.db")
    Assert ($LASTEXITCODE -eq 0) "Copia database non valida"
    $rejected = $false
    try { & $script } catch { $rejected = $true }
    Assert $rejected "Destinazione esistente non rilevata"
    Assert ((Get-Content -LiteralPath (Join-Path $destination "bureau_auth")) -eq "hash") "Destinazione alterata"
    Write-Host "OK: migrazione isolata, controlli di arresto e protezione destinazione."
} finally {
    $env:USERPROFILE = $oldProfile
    $env:LOCALAPPDATA = $oldLocalAppData
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Recurse -Force }
    Remove-Variable -Name BureauMigrationState -Scope Global
}
