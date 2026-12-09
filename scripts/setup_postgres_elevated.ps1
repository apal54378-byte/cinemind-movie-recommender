# ============================================================
# CineMind - Stage 5 PostgreSQL bootstrap (elevated helper)
# ============================================================
# Run via UAC elevation. It temporarily allows local-only
# passwordless access for the "postgres" role, creates the
# dedicated "cinemind" role and both databases using the
# password supplied in a short-lived secret file, then restores
# the original pg_hba.conf and restarts the service.
#
# No password is logged, printed or kept on disk.
# ============================================================

[CmdletBinding()]
param(
    [string]$ServiceName = 'postgresql-x64-18',
    [string]$SecretFile
)

$ErrorActionPreference = 'Stop'

# Windows PowerShell 5.1 does not populate $PSScriptRoot inside param()
# defaults, so resolve the script directory here instead.
$scriptDir = $PSScriptRoot
if ([string]::IsNullOrEmpty($scriptDir)) {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
}
if ([string]::IsNullOrEmpty($SecretFile)) {
    $SecretFile = Join-Path $scriptDir '.rolepw.tmp'
}

$root = Split-Path -Parent $scriptDir
$logPath = Join-Path $scriptDir 'stage5_setup.log'
$python = Join-Path $root '.venv\Scripts\python.exe'
$setup = Join-Path $scriptDir 'setup_postgres.py'

function Write-Log {
    param([string]$Message)
    Write-Host $Message
    Add-Content -LiteralPath $logPath -Value $Message -Encoding utf8
}

function Wait-Postgres {
    param([int]$TimeoutSeconds = 60)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $listener = Get-NetTCPConnection -LocalPort 5432 -State Listen -ErrorAction SilentlyContinue
        if ($listener) { return $true }
        Start-Sleep -Milliseconds 400
    }
    return $false
}

Set-Content -LiteralPath $logPath -Value "CineMind Stage 5 DB setup - $(Get-Date -Format o)" -Encoding utf8

# --- must be elevated ------------------------------------------------
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Log 'ERROR: this script must run elevated.'
    exit 3
}

# --- read and immediately delete the short-lived secret -------------
if (-not (Test-Path -LiteralPath $SecretFile)) {
    Write-Log 'ERROR: secret file is missing.'
    exit 2
}
$rolePassword = ([IO.File]::ReadAllText($SecretFile)).TrimEnd("`r", "`n")
Remove-Item -LiteralPath $SecretFile -Force -ErrorAction SilentlyContinue
if ([string]::IsNullOrEmpty($rolePassword)) {
    Write-Log 'ERROR: role password is empty.'
    exit 2
}

# --- locate the service and its data directory ----------------------
$service = Get-CimInstance Win32_Service -Filter "Name='$ServiceName'"
if (-not $service) {
    Write-Log "ERROR: service '$ServiceName' was not found."
    exit 2
}
$match = [regex]::Match($service.PathName, '-D\s+"([^"]+)"')
if (-not $match.Success) {
    Write-Log 'ERROR: could not determine the PostgreSQL data directory.'
    exit 2
}
$dataDir = $match.Groups[1].Value
$hba = Join-Path $dataDir 'pg_hba.conf'
if (-not (Test-Path -LiteralPath $hba)) {
    Write-Log "ERROR: pg_hba.conf not found at $hba"
    exit 2
}

$backup = "$hba.cinemind-backup"
$originalBytes = [IO.File]::ReadAllBytes($hba)
$tempRules = "# CINEMIND-SETUP-TEMP - removed automatically`r`n" +
             "host all postgres 127.0.0.1/32 trust`r`n" +
             "host all postgres ::1/128 trust`r`n"
$prefix = [Text.Encoding]::ASCII.GetBytes($tempRules)

Write-Log "Service      : $ServiceName"
Write-Log "Data dir     : $dataDir"
Write-Log 'Temporarily enabling localhost-only trust for role postgres...'

Copy-Item -LiteralPath $hba -Destination $backup -Force
[IO.File]::WriteAllBytes($hba, $prefix + $originalBytes)

$exitCode = 1
try {
    Restart-Service -Name $ServiceName -Force -ErrorAction Stop
    if (-not (Wait-Postgres)) {
        throw 'PostgreSQL did not start listening on port 5432.'
    }
    Write-Log 'PostgreSQL restarted.'

    $env:CINEMIND_ADMIN_USER = 'postgres'
    $env:CINEMIND_ADMIN_PASSWORD = 'trust-auth'
    $env:CINEMIND_ROLE_PASSWORD = $rolePassword

    Push-Location -LiteralPath $root
    try {
        $output = & $python $setup 2>&1 | Out-String
        $pythonExit = $LASTEXITCODE
    }
    finally {
        Pop-Location
    }

    if ($output) {
        Add-Content -LiteralPath $logPath -Value $output -Encoding utf8
        Write-Host $output
    }
    if ($pythonExit -ne 0) {
        throw "setup_postgres.py failed with exit code $pythonExit."
    }
    $exitCode = 0
}
catch {
    Write-Log ("ERROR: " + $_.Exception.Message)
    $exitCode = 1
}
finally {
    Remove-Item Env:CINEMIND_ADMIN_USER -ErrorAction SilentlyContinue
    Remove-Item Env:CINEMIND_ADMIN_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:CINEMIND_ROLE_PASSWORD -ErrorAction SilentlyContinue
    $rolePassword = $null

    Write-Log 'Restoring original pg_hba.conf...'
    try {
        if (Test-Path -LiteralPath $backup) {
            [IO.File]::WriteAllBytes($hba, [IO.File]::ReadAllBytes($backup))
            Remove-Item -LiteralPath $backup -Force
        }
    }
    catch {
        Write-Log ("ERROR restoring pg_hba.conf: " + $_.Exception.Message)
        $exitCode = 1
    }

    try {
        Restart-Service -Name $ServiceName -Force -ErrorAction Stop
        if (-not (Wait-Postgres)) {
            Write-Log 'WARNING: PostgreSQL did not report listening after restore.'
            $exitCode = 1
        }
        else {
            Write-Log 'PostgreSQL restarted with the original auth configuration.'
        }
    }
    catch {
        Write-Log ("ERROR restarting PostgreSQL after restore: " + $_.Exception.Message)
        $exitCode = 1
    }
}

if ($exitCode -eq 0) {
    Write-Log 'DONE: role, databases and .env are ready.'
}
else {
    Write-Log 'FAILED: see the messages above (no passwords were printed).'
}

exit $exitCode
