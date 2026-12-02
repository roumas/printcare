<#
.SYNOPSIS
    Installs the WinUSB driver for a printer so prn-reset-hub can access its
    USB interface directly.

.DESCRIPTION
    Printers are normally bound to a vendor print driver, which reserves the
    USB interface and prevents raw access. Replacing the driver with WinUSB
    (or libusbK) frees the interface.

    The script:
      1. Lists the USB printer devices currently present.
      2. Shows the driver currently bound to each one.
      3. Optionally installs WinUSB for a chosen device.

.PARAMETER Device
    Optional. The USB instance ID of the target device, for example
    'USB\VID_04B8&PID_0106'. When omitted, the script only lists devices.

.PARAMETER List
    Only list devices and their current drivers. This is the default.

.PARAMETER Install
    Install WinUSB for the device given by -Device.

.EXAMPLE
    .\install_usb_driver.ps1 -List

.EXAMPLE
    .\install_usb_driver.ps1 -Device 'USB\VID_04B8&PID_0106' -Install

.NOTES
    Requires administrator rights. Installing a driver changes the behaviour of
    the device for every application on this machine: the normal printing
    queue may stop working. Revert by reinstalling the vendor driver in
    Device Manager.
#>

[CmdletBinding(DefaultParameterSetName = 'List')]
param(
    [Parameter(ParameterSetName = 'Install')]
    [string] $Device,

    [Parameter(ParameterSetName = 'List')]
    [switch] $List,

    [Parameter(ParameterSetName = 'Install')]
    [switch] $Install
)

$ErrorActionPreference = 'Stop'

function Test-Administrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-PrinterUsbDevices {
    Write-Host "Scanning for USB printer devices..." -ForegroundColor Cyan
    Write-Host ""

    $devices = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
        Where-Object {
            $_.InstanceId -like 'USB\*' -and
            ($_.Class -eq 'Printer' -or $_.Class -eq 'USB' -or $_.FriendlyName -match 'print|epson|canon|brother|kyocera|ricoh|hp ')
        }

    if (-not $devices) {
        Write-Host "No USB printer device found." -ForegroundColor Yellow
        Write-Host "Make sure the printer is plugged in and powered on." -ForegroundColor Yellow
        return @()
    }

    $index = 0
    foreach ($dev in $devices) {
        $index++
        $driver = (Get-PnpDeviceProperty -InstanceId $dev.InstanceId `
                        -KeyName 'DEVPKEY_Device_Driver' -ErrorAction SilentlyContinue).Data
        $service = (Get-PnpDeviceProperty -InstanceId $dev.InstanceId `
                        -KeyName 'DEVPKEY_Device_Service' -ErrorAction SilentlyContinue).Data

        Write-Host "[$index] $($dev.FriendlyName)" -ForegroundColor White
        Write-Host "    Instance ID : $($dev.InstanceId)"
        Write-Host "    Status      : $($dev.Status)"
        Write-Host "    Driver      : $(if ($driver) { $driver } else { '<unknown>' })"
        Write-Host "    Service     : $(if ($service) { $service } else { '<unknown>' })"
        Write-Host ""
    }

    return $devices
}

function Install-WinUsb {
    param([Parameter(Mandatory)] [string] $InstanceId)

    if (-not (Test-Administrator)) {
        Write-Host "Administrator rights are required to replace a driver." -ForegroundColor Red
        Write-Host "Right-click this script and choose 'Run with PowerShell' as administrator." -ForegroundColor Red
        return 1
    }

    Write-Host "Installing WinUSB for $InstanceId ..." -ForegroundColor Cyan

    # pnputil is the built-in tool since Windows 10 1809.
    $pnputil = Get-Command pnputil.exe -ErrorAction SilentlyContinue
    if (-not $pnputil) {
        Write-Host "pnputil.exe not found. This script needs Windows 10 1809 or newer." -ForegroundColor Red
        Write-Host "Alternative: use Zadig (https://zadig.akeo.ie/) and select WinUSB." -ForegroundColor Yellow
        return 1
    }

    # A WinUSB-compatible INF must be present in the driver store.
    $inf = Get-WindowsDriver -Online -ErrorAction SilentlyContinue |
        Where-Object { $_.ProviderName -eq 'Microsoft' -and $_.ClassName -eq 'USB' } |
        Select-Object -First 1

    if (-not $inf) {
        Write-Host "No WinUSB INF found in the driver store." -ForegroundColor Yellow
        Write-Host "Use Zadig (https://zadig.akeo.ie/) instead:" -ForegroundColor Yellow
        Write-Host "  Options > List All Devices > select the printer > WinUSB > Replace Driver" -ForegroundColor Yellow
        return 1
    }

    try {
        pnputil.exe /add-driver $inf.Driver -install | Write-Host
        pnputil.exe /enum-devices /instanceid $InstanceId | Write-Host
        Write-Host "Driver installation requested." -ForegroundColor Green
        Write-Host "Reconnect the printer, then run: prnreset doctor" -ForegroundColor Green
        return 0
    }
    catch {
        Write-Host "Installation failed: $_" -ForegroundColor Red
        return 1
    }
}

Write-Host ""
Write-Host "prn-reset-hub - USB driver helper" -ForegroundColor Cyan
Write-Host "=================================" -ForegroundColor Cyan
Write-Host ""

$devices = Get-PrinterUsbDevices

if ($PSCmdlet.ParameterSetName -eq 'Install') {
    if (-not $Device) {
        Write-Host "-Device is required with -Install." -ForegroundColor Red
        exit 1
    }

    $target = $devices | Where-Object { $_.InstanceId -eq $Device } | Select-Object -First 1
    if (-not $target) {
        Write-Host "Device '$Device' not found in the current list." -ForegroundColor Red
        Write-Host "Run with -List to see the available instance IDs." -ForegroundColor Red
        exit 1
    }

    Write-Host ""
    Write-Host "About to replace the driver of:" -ForegroundColor Yellow
    Write-Host "  $($target.FriendlyName)" -ForegroundColor Yellow
    Write-Host "  $($target.InstanceId)" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "The normal printing queue may stop working until the vendor" -ForegroundColor Yellow
    Write-Host "driver is restored from Device Manager." -ForegroundColor Yellow
    Write-Host ""

    $answer = Read-Host "Continue? [y/N]"
    if ($answer -ne 'y' -and $answer -ne 'Y') {
        Write-Host "Cancelled." -ForegroundColor Yellow
        exit 0
    }

    exit (Install-WinUsb -InstanceId $Device)
}

Write-Host "To install WinUSB for one of these devices, re-run with:" -ForegroundColor Cyan
Write-Host "  .\install_usb_driver.ps1 -Device '<instance id>' -Install" -ForegroundColor Cyan
exit 0
