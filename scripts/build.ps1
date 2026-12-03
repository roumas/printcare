<#
.SYNOPSIS
    Builds a standalone Windows executable of prn-reset-hub.

.DESCRIPTION
    Produces a launcher for the desktop interface that needs no Python
    installation. The resources folder - the model databases, the manifests,
    the translations and the stylesheet - is bundled inside the executable.

    By default the result is a single file, dist\prn-reset-hub.exe. A
    one-folder build starts faster and is easier to inspect: pass -OneDir.

.PARAMETER OneDir
    Build a folder (dist\prn-reset-hub\) instead of a single executable.

.PARAMETER SkipTests
    Do not run the test suite before building. Faster, and meant for
    iterating on packaging only.

.EXAMPLE
    .\build.ps1

.EXAMPLE
    .\build.ps1 -OneDir -SkipTests
#>

[CmdletBinding()]
param(
    [switch] $OneDir,
    [switch] $SkipTests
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
& $python -m pip install --quiet --upgrade pip
& $python -m pip install --quiet -e ".[gui]" pyinstaller

if (-not $SkipTests) {
    Write-Host ""
    Write-Host "Running the tests..." -ForegroundColor Cyan
    & $python -m pytest
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Tests failed, build aborted." -ForegroundColor Red
        exit 1
    }
}

Write-Host ""
Write-Host "Building the executable..." -ForegroundColor Cyan

# --windowed: double-clicking the executable must not open a console.
# --paths src: the package is installed in editable mode, and PyInstaller
#              resolves imports from the source tree.
# --add-data: the data files live inside the package; they are copied under
#             prnreset/resources so the paths built from __file__ still work
#             once frozen.
$arguments = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    "--name", "prn-reset-hub",
    "--windowed",
    "--paths", "src",
    "--add-data", "src/prnreset/resources;prnreset/resources",
    "--collect-submodules", "prnreset",
    "--hidden-import", "usb.backend.libusb1"
)

if ($OneDir) {
    $arguments += "--onedir"
} else {
    $arguments += "--onefile"
}

if (Test-Path "src/prnreset/resources/icon.ico") {
    $arguments += @("--icon", "src/prnreset/resources/icon.ico")
}

$arguments += "packaging/gui_entry.py"

# PyInstaller writes its progress log to stderr. With ErrorActionPreference
# set to Stop, PowerShell turns that log into a terminating error and aborts
# the build halfway through. The exit code is the only signal that matters.
$previousPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& $python @arguments 2>&1 | ForEach-Object { Write-Host $_ }
$buildExitCode = $LASTEXITCODE
$ErrorActionPreference = $previousPreference
if ($buildExitCode -ne 0) {
    Write-Host "Build failed." -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Done." -ForegroundColor Green
if ($OneDir) {
    Write-Host "  .\dist\prn-reset-hub\prn-reset-hub.exe" -ForegroundColor Green
} else {
    Write-Host "  .\dist\prn-reset-hub.exe" -ForegroundColor Green
}
exit 0
