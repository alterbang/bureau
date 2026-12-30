function Get-BureauArgumentPattern {
    param([string]$Argument, [string]$Value)
    $escaped = [regex]::Escape($Value)
    '(?i)(?:^|\s)"?' + [regex]::Escape($Argument) + '"?\s+(?:"' +
        $escaped + '"|' + $escaped + ')(?=\s|$)'
}

function Test-BureauTaskOwner {
    param([string]$UserId, $Identity)

    if ($UserId -in @($Identity.Name, $Identity.User.Value)) { return $true }
    if ([string]::IsNullOrWhiteSpace($UserId)) { return $false }
    try {
        $sid = ([Security.Principal.NTAccount]::new($UserId)).Translate(
            [Security.Principal.SecurityIdentifier]
        )
        return $sid.Value -eq $Identity.User.Value
    } catch [Security.Principal.IdentityNotMappedException] {
        return $false
    }
}

function Get-BureauTask {
    param([string]$Repo, [string]$Name)

    $fileArgument = Get-BureauArgumentPattern "-File" (Join-Path $Repo "deploy\windows\run-bureau.ps1")
    $repoArgument = Get-BureauArgumentPattern "-RepoPath" $Repo
    $wrapper = [regex]::Escape((Join-Path $Repo "deploy\windows\run-hidden.py"))
    $wrapperArgument = '(?i)^"?' + $wrapper + '"?(?=\s|$)'
    $pythonw = Join-Path $Repo ".venv\Scripts\pythonw.exe"
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $tasks = @(Get-ScheduledTask -TaskPath "\")
    $matches = @($tasks | Where-Object {
        @($_.Actions).Count -eq 1 -and
        (
            # Other tasks may quote Execute, which Path.GetFileName rejects on PowerShell 5.1.
            $_.Actions[0].Execute -match '(?i)(?:^"?|[\\/])(?:powershell|wscript)\.exe"?$' -or
            ($_.Actions[0].Execute -eq $pythonw -and $_.Actions[0].Arguments -match $wrapperArgument)
        ) -and
        $_.Actions[0].WorkingDirectory -eq $Repo -and
        $_.Actions[0].Arguments -match $fileArgument -and
        $_.Actions[0].Arguments -match $repoArgument -and
        (Test-BureauTaskOwner -UserId $_.Principal.UserId -Identity $identity)
    })
    if ($matches.Count -gt 1) { throw "Multiple Bureau tasks match this checkout." }
    if ($Name -and ($tasks | Where-Object TaskName -eq $Name) -and
        (-not $matches.Count -or $matches[0].TaskName -ne $Name)) {
        throw "Task '$Name' belongs to another checkout or user; no task was changed."
    }
    if ($matches.Count) { return $matches[0] }
}

function Get-BureauPort {
    param([string]$ConfigDirectory = (Join-Path $env:LOCALAPPDATA "Bureau"))
    $path = Join-Path $ConfigDirectory "bureau_tls_port"
    if (-not (Test-Path -LiteralPath $path)) { return 7891 }
    $value = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($path)).TrimEnd([char[]]"`r`n")
    if ($value -cnotmatch '\A[0-9]{1,5}\z' -or [int]$value -lt 1 -or [int]$value -gt 65535) {
        throw "Invalid HTTPS port in $path (expected 1 to 65535)."
    }
    return [int]$value
}

function Set-BureauPort {
    param([string]$ConfigDirectory, [int]$Port)
    $path = Join-Path $ConfigDirectory "bureau_tls_port"
    $temporary = "$path.$([guid]::NewGuid())"
    try {
        [IO.File]::WriteAllText($temporary, "$Port`n", [Text.Encoding]::ASCII)
        if (Test-Path -LiteralPath $path) {
            [IO.File]::Replace($temporary, $path, [NullString]::Value)
        } else {
            [IO.File]::Move($temporary, $path)
        }
    } finally {
        [IO.File]::Delete($temporary)
    }
}

function Assert-BureauPortFree {
    param([int]$Port)
    if (Get-NetTCPConnection -ErrorAction Stop |
        Where-Object { $_.State -eq "Listen" -and $_.LocalPort -eq $Port }) {
        throw "Port $Port is already in use; check the listener before proceeding."
    }
}

function Wait-BureauHttps {
    param([string]$Repo, [int]$Timeout = 90)
    $python = Join-Path $Repo ".venv\Scripts\python.exe"
    & $python (Join-Path $Repo "utilities\wait_for_service.py") --timeout $Timeout
    if ($LASTEXITCODE -ne 0) {
        throw "Bureau is not responding. Check $env:LOCALAPPDATA\Bureau\bureau-service.log"
    }
}
