# ============================================================
# CineMind - secure PostgreSQL setup prompt (Windows)
# ============================================================
# Uses PowerShell's native secure prompt so keystrokes are
# accepted even when Python's getpass cannot read the console.
# Passwords are kept in process memory only, are never written
# to disk or printed, and are removed from the environment after
# the Python setup script exits.
# ============================================================

$ErrorActionPreference = 'Stop'
$Host.UI.RawUI.WindowTitle = 'CineMind PostgreSQL Setup'
Set-Location -LiteralPath (Split-Path $PSScriptRoot -Parent)

function Read-PlainSecret {
    param([string]$Prompt)
    $secure = Read-Host -AsSecureString $Prompt
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

Write-Host ''
Write-Host 'CineMind PostgreSQL setup' -ForegroundColor Cyan
Write-Host 'Typing is hidden for security: type the value and press Enter.' -ForegroundColor Gray
Write-Host ''

$adminPassword = Read-PlainSecret 'PostgreSQL admin password'
$rolePassword = Read-PlainSecret 'New password for the cinemind role'
$confirmPassword = Read-PlainSecret 'Confirm the cinemind password'

if ([string]::IsNullOrEmpty($adminPassword)) {
    Write-Host 'ERROR: admin password is empty.' -ForegroundColor Red
    [void](Read-Host 'Press Enter to close')
    exit 1
}
if ($rolePassword -ne $confirmPassword) {
    Write-Host 'ERROR: the two cinemind passwords do not match.' -ForegroundColor Red
    [void](Read-Host 'Press Enter to close')
    exit 1
}
if ([string]::IsNullOrEmpty($rolePassword)) {
    Write-Host 'ERROR: cinemind password is empty.' -ForegroundColor Red
    [void](Read-Host 'Press Enter to close')
    exit 1
}

$env:CINEMIND_ADMIN_PASSWORD = $adminPassword
$env:CINEMIND_ROLE_PASSWORD = $rolePassword

try {
    & '.\.venv\Scripts\python.exe' '.\scripts\setup_postgres.py'
}
finally {
    Remove-Item Env:CINEMIND_ADMIN_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:CINEMIND_ROLE_PASSWORD -ErrorAction SilentlyContinue
    $adminPassword = $null
    $rolePassword = $null
    $confirmPassword = $null
}

Write-Host ''
[void](Read-Host 'Setup finished. Press Enter to close this window')
