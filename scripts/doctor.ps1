<#
.SYNOPSIS
    Checks the local environment: USB backend, connected printers, manifests.

.DESCRIPTION
    A quick equivalent of 'prnreset doctor' that does not require the
    package to be installed.

.EXAMPLE
    .\scripts\doctor.ps1
#>

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "prn-reset-hub - environment check" -ForegroundColor Cyan
Write-Host "================================" -ForegroundColor Cyan
Write-Host ""

Write-Host "Python: $(python --version 2>&1)" -ForegroundColor Gray
Write-Host "OS:     $([System.Environment]::OSVersion.VersionString)" -ForegroundColor Gray
Write-Host ""

$usbDevices = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
    Where-Object {
        $_.InstanceId -like 'USB\*' -and
        ($_.Class -eq 'Printer' -or $_.FriendlyName -match 'print|epson|canon|brother|kyocera|ricoh')
    }

if ($usbDevices) {
    Write-Host "USB printer devices found:" -ForegroundColor Green
    foreach ($dev in $usbDevices) {
        $driver = (Get-PnpDeviceProperty -InstanceId $dev.InstanceId `
                        -KeyName 'DEVPKEY_Device_Service' -ErrorAction SilentlyContinue).Data
        Write-Host "  $($dev.InstanceId)"
        Write-Host "      name    : $($dev.FriendlyName)"
        Write-Host "      service : $(if ($driver) { $driver } else { '<unknown>' })"
        if ($driver -and $driver -ne 'usbprint' -and $driver -ne 'WinUSB' -and $driver -ne 'libusbK') {
            Write-Host "      note    : raw access likely blocked, run install_usb_driver.ps1" -ForegroundColor Yellow
        }
    }
}
else {
    Write-Host "No USB printer device found." -ForegroundColor Yellow
}

Write-Host ""
if (Test-Path ".venv\Scripts\python.exe") {
    & .venv\Scripts\python.exe -m prnreset.cli doctor
}
else {
    Write-Host "No virtual environment yet. Run scripts\run.ps1 once." -ForegroundColor Yellow
}
