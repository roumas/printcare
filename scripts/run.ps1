<#
.SYNOPSIS
    Sets up the development environment and runs the application.

.EXAMPLE
    .\run.ps1
    .\run.ps1 -Cli doctor
#>

[CmdletBinding()]
param(
    [switch] $Cli,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]] $Rest
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating the virtual environment..." -ForegroundColor Cyan
    python -m venv .venv
    & .venv\Scripts\python.exe -m pip install --quiet --upgrade pip
    & .venv\Scripts\python.exe -m pip install --quiet -e ".[gui,dev]"
}

if ($Cli) {
    & .venv\Scripts\python.exe -m prnreset.cli @Rest
}
else {
    & .venv\Scripts\python.exe -m prnreset.ui.app
}
