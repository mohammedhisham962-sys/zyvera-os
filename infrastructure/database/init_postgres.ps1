<#
.SYNOPSIS
    Securely initializes the local PostgreSQL `zyvera_os` database and `zyvera_app` role.
    Prompts for passwords interactively with masked input; never stores or prints secrets.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$VenvPython = Join-Path $RepoRoot 'apps\api\.venv\Scripts\python.exe'
$InitScript = Join-Path $PSScriptRoot 'init_postgres.py'
$PgBin = 'C:\Program Files\PostgreSQL\17\bin'

if (-not (Test-Path $VenvPython)) {
    throw "Python virtual environment not found at $VenvPython"
}

if (Test-Path $PgBin) {
    $env:PATH = "$PgBin;$env:PATH"
}

$service = Get-Service -Name 'postgresql-x64-17' -ErrorAction SilentlyContinue
if (-not $service -or $service.Status -ne 'Running') {
    throw "PostgreSQL service 'postgresql-x64-17' is not running."
}

function ConvertFrom-SecureStringToPlaintext([System.Security.SecureString]$Secure) {
    $ptr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
    try {
        return [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    } finally {
        [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    }
}

$adminSec = Read-Host -Prompt 'Enter PostgreSQL administrator (postgres) password' -AsSecureString
$appSec = Read-Host -Prompt "Enter new password for application role 'zyvera_app'" -AsSecureString
$appSecConfirm = Read-Host -Prompt "Confirm password for 'zyvera_app'" -AsSecureString

$adminPlain = ConvertFrom-SecureStringToPlaintext $adminSec
$appPlain = ConvertFrom-SecureStringToPlaintext $appSec
$appConfirmPlain = ConvertFrom-SecureStringToPlaintext $appSecConfirm

try {
    if ([string]::IsNullOrEmpty($adminPlain)) {
        throw 'PostgreSQL administrator password cannot be empty.'
    }
    if ([string]::IsNullOrEmpty($appPlain)) {
        throw "Password for 'zyvera_app' cannot be empty."
    }
    if ($appPlain -cne $appConfirmPlain) {
        throw "Passwords for 'zyvera_app' do not match."
    }

    $payload = @{
        admin_password = $adminPlain
        app_password   = $appPlain
    } | ConvertTo-Json -Compress

    $payload | & $VenvPython $InitScript
    if ($LASTEXITCODE -ne 0) {
        throw "Database initialization failed with exit code $LASTEXITCODE."
    }
} finally {
    $adminPlain = $null
    $appPlain = $null
    $appConfirmPlain = $null
    $payload = $null
    [System.GC]::Collect()
}
