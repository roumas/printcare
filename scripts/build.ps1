<#
.SYNOPSIS
    Builds a standalone Windows executable of PrintCare.

.DESCRIPTION
    Produces a launcher for the desktop interface that needs no Python
    installation. The resources folder - the model databases, the manifests,
    the translations and the stylesheet - is bundled inside the executable.

    By default the result is a single file, dist\PrintCare.exe, with the
    PrintCare icon and the version in its file properties. A one-folder
    build starts faster and is easier to inspect: pass -OneDir.

.PARAMETER OneDir
    Build a folder (dist\PrintCare\) instead of a single executable.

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

Write-Host "PrintCare - build script" -ForegroundColor Cyan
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

# The version shown in the file properties comes from the package, so the
# executable and the application never disagree.
$version = (& $python -c "from prnreset.version import __version__; print(__version__)").Trim()
$parts = @($version.Split(".") | ForEach-Object { [int]$_ })
while ($parts.Count -lt 4) { $parts += 0 }
$tuple = ($parts[0..3] -join ", ")
New-Item -ItemType Directory -Force "build" | Out-Null
$versionFile = "build/version_info.txt"
# Written without a byte-order mark: PyInstaller evaluates the file as Python.
$versionText = @"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($tuple), prodvers=($tuple)),
  kids=[
    StringFileInfo([StringTable('040C04B0', [
      StringStruct('CompanyName', 'Guy Cottrez'),
      StringStruct('FileDescription', "PrintCare - entretien et compteurs d'imprimantes"),
      StringStruct('FileVersion', '$version'),
      StringStruct('InternalName', 'PrintCare'),
      StringStruct('LegalCopyright', 'AGPL-3.0-only'),
      StringStruct('OriginalFilename', 'PrintCare.exe'),
      StringStruct('ProductName', 'PrintCare'),
      StringStruct('ProductVersion', '$version')])]),
    VarFileInfo([VarStruct('Translation', [1036, 1200])])
  ]
)
"@
[System.IO.File]::WriteAllText(
    (Join-Path $root $versionFile), $versionText, (New-Object System.Text.UTF8Encoding $false)
)
Write-Host "  version $version" -ForegroundColor Gray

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
    "--name", "PrintCare",
    "--windowed",
    "--version-file", $versionFile,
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

if (Test-Path "docs/branding/printcare.ico") {
    $arguments += @("--icon", "docs/branding/printcare.ico")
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
    Write-Host "  .\dist\PrintCare\PrintCare.exe" -ForegroundColor Green
} else {
    Write-Host "  .\dist\PrintCare.exe" -ForegroundColor Green
}
exit 0
