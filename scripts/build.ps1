<#
.SYNOPSIS
    Builds a standalone Windows executable of prn-reset-hub.

.DESCRIPTION
    Creates a PyInstaller one-folder build in .\dist\prn-reset-hub\ containing
    the CLI and the desktop GUI.

.PARAMETER OneFile
    Produce a single .exe instead of a folder. Slower to start and harder to
    update, but easier to distribute.

.PARAMETER SkipGui
    Skip installing the PySide6 GUI dependency (CLI only build).

.EXAMPLE
    .\build.ps1

.EXAMPLE
    .\build.ps1 -OneFile
#>

[CmdletBinding()]
param(
    [switch] $OneFile,
    [switch] $SkipGui
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "prn-reset-hub - build script" -ForegroundColor Cyan
Write-Host "==============================" -ForegroundColor Cyan
Write-Host ""

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating the virtual environment..." -ForegroundColor Cyan
    python -m venv .venv
}

$python = ".venv\Scripts\python.exe"

Write-Host "Installing the dependencies..." -ForegroundColor Cyan
if ($SkipGui) {
    & $python -m pip install --quiet --upgrade pip
    & $python -m pip install --quiet -e ".[dev]" pyinstaller
}
else {
    & $python -m pip install --quiet --upgrade pip
    & $python -m pip install --quiet -e ".[gui,dev]" pyinstaller
}

Write-Host ""
Write-Host "Running the tests..." -ForegroundColor Cyan
& $python -m pytest
if ($LASTEXITCODE -ne 0) {
    Write-Host "Tests failed, build aborted." -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Building the executable..." -ForegroundColor Cyan

$args = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    "--name", "prn-reset-hub",
    "--collect-all", "prnreset",
    "--hidden-import", "usb.backend.libusb1",
    "--icon", "src/prnreset/resources/icon.ico"
)

if ($OneFile) {
    $args += "--onefile"
}
else {
    $args += "--onedir"
}

if (-not $SkipGui) {
    $args += @("--windowed", "--name", "prn-reset-hub-gui")
}
else {
    $args += @("--name", "prn-reset-hub-cli")
}

$args += "src/prnreset/cli.py"

& $python @args
if ($LASTEXITCODE -ne 0) {
    Write-Host "Build failed." -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Done." -ForegroundColor Green
if ($SkipGui) {
    Write-Host "  .\dist\prn-reset-hub-cli\prn-reset-hub-cli.exe" -ForegroundColor Green
}
else {
    Write-Host "  .\dist\prn-reset-hub-gui\prn-reset-hub-gui.exe  (desktop app)" -ForegroundColor Green
    Write-Host "  .\dist\prn-reset-hub\prn-reset-hub.exe           (command line)" -ForegroundColor Green
}
exit 0
