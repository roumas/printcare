# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""USB transport built on PyUSB.

Windows specifics
-----------------
Raw access to a USB printer interface requires the WinUSB (or libusbK) driver
instead of the default "USB Printing Support" / vendor driver. Until that swap
is done, ``claim`` fails with a permission error even as Administrator.

:func:`describe_usb_access_requirements` produces the exact instructions to
show to the user, which is why the GUI never just says "access denied".

Linux specifics
---------------
The kernel claims most printer interfaces via ``usbfs``/``libusb`` driver
binding. :func:`detach_kernel_driver` is called automatically when needed.
"""

from __future__ import annotations

import contextlib
import platform
import time
from typing import Any

import usb.core
import usb.util

from prnreset.core.transport import (
    AccessDenied,
    DeviceNotFound,
    ProtocolError,
    Transport,
    TransportInfo,
)

__all__ = [
    "UsbTransport",
    "describe_usb_access_requirements",
    "detach_kernel_driver",
    "list_usb_printers",
]

# Interface classes that are commonly used for printer maintenance traffic.
_PRINTER_CLASS = 0x07
_VENDOR_SPECIFIC_CLASS = 0xFF


def _iter_devices() -> list[Any]:
    try:
        return list(usb.core.find(find_all=True))
    except usb.core.NoBackendError as exc:  # pragma: no cover - depends on host
        raise DeviceNotFound("no USB backend found (libusb not installed?)") from exc
    except usb.core.USBError as exc:  # pragma: no cover - depends on host
        raise DeviceNotFound(f"USB enumeration failed: {exc}") from exc


def list_usb_printers() -> list[dict[str, Any]]:
    """Enumerate USB devices that look like printers.

    Returns dictionaries with ``vid``, ``pid``, ``product``, ``manufacturer``,
    ``serial`` and ``bus``/``address``. This is what the discovery page lists.
    """
    found: list[dict[str, Any]] = []
    for device in _iter_devices():
        if device is None:
            continue
        try:
            bcdDevice = device.bcdDevice
        except Exception:
            bcdDevice = None
        if bcdDevice is None:
            continue

        product = ""
        manufacturer = ""
        serial = ""
        try:
            if device.is_kernel_driver_active(0):  # pragma: no cover - Linux only
                pass
        except Exception:
            pass
        try:
            product = _safe_string(device, usb.util.get_string)
        except Exception:
            product = ""
        try:
            manufacturer = _safe_string(device, usb.util.get_string, index=1)
        except Exception:
            manufacturer = ""
        try:
            serial = _safe_string(device, usb.util.get_string, index=2)
        except Exception:
            serial = ""

        classes = set()
        try:
            for cfg in device:
                for interface in cfg:
                    classes.add(interface.bInterfaceClass)
        except Exception:
            pass

        if not (classes & {_PRINTER_CLASS, _VENDOR_SPECIFIC_CLASS}) and not product:
            continue

        found.append(
            {
                "vid": f"0x{device.idVendor:04X}",
                "pid": f"0x{device.idProduct:04X}",
                "product": product,
                "manufacturer": manufacturer,
                "serial": serial,
                "bus": device.bus,
                "address": device.address,
                "classes": sorted(classes),
                "has_printer_class": _PRINTER_CLASS in classes,
                "has_vendor_class": _VENDOR_SPECIFIC_CLASS in classes,
            }
        )
    return found


def _safe_string(device: Any, getter: Any, index: int | None = None) -> str:
    try:
        value = getter(device) if index is None else getter(device, index)
    except Exception:
        return ""
    return value or ""


def find_device(vid: int, pid: int | None = None) -> Any:
    """Locate a USB device by VID (and optionally PID)."""
    kwargs: dict[str, Any] = {"idVendor": vid}
    if pid is not None:
        kwargs["idProduct"] = pid
    device = usb.core.find(**kwargs)
    if device is None:
        raise DeviceNotFound(
            f"no USB device with VID 0x{vid:04X}" + (f" PID 0x{pid:04X}" if pid else "")
        )
    return device


def detach_kernel_driver(device: Any, interface: int = 0) -> bool:
    """Detach the kernel driver so libusb can claim the interface.

    Returns ``True`` if a driver was detached, ``False`` if none was bound.
    Only meaningful on Linux; a no-op elsewhere.
    """
    if platform.system() != "Linux":
        return False
    try:
        if device.is_kernel_driver_active(interface):
            device.detach_kernel_driver(interface)
            return True
    except Exception:
        return False
    return False


def describe_usb_access_requirements(vid: int, pid: int | None) -> str:
    """Human-readable instructions to fix USB access on this platform."""
    vid_s = f"0x{vid:04X}"
    pid_s = f"0x{pid:04X}" if pid is not None else "(any)"
    system = platform.system()
    if system == "Windows":
        return (
            "USB access denied.\n\n"
            f"Device: VID {vid_s} PID {pid_s}\n\n"
            "This printer is bound to a print driver, so raw USB access is blocked.\n"
            "To enable it:\n"
            "  1. Open Zadig (https://zadig.akeo.ie/) as Administrator.\n"
            "  2. Options > List All Devices, select the printer.\n"
            "  3. Choose 'WinUSB' and click 'Replace Driver'.\n"
            "  4. Reconnect the printer and run prnreset again.\n\n"
            "The built-in 'Install USB driver' button does the same thing if a\n"
            "supported printer driver is already installed."
        )
    if system == "Linux":
        return (
            "USB access denied.\n\n"
            f"Device: VID {vid_s} PID {pid_s}\n\n"
            "Create a udev rule granting access to your user, then replug:\n"
            f'  echo \'SUBSYSTEM=="usb", ATTR{{idVendor}}=="{vid_s}", MODE="0660", '
            'GROUP="plugdev"\' | sudo tee /etc/udev/rules.d/99-prnreset.rules\n'
            "  sudo udevadm control --reload-rules && sudo udevadm trigger\n"
        )
    return (
        f"USB access denied for VID {vid_s} PID {pid_s}. "
        "Check that no other application is holding the device."
    )


class UsbTransport(Transport):
    """Raw USB bulk transport."""

    def __init__(
        self,
        vid: int,
        pid: int | None = None,
        *,
        interface: int = 0,
        timeout_ms: int = 2000,
        info: TransportInfo | None = None,
    ) -> None:
        self.vid = vid
        self.pid = pid
        self.interface_index = interface
        self.timeout_ms = timeout_ms
        self.info = info or TransportInfo(
            kind="usb",
            identifier=f"{vid:04X}:{(pid or 0):04X}:if{interface}",
            description=f"USB {vid:04X}:{(pid or 0):04X}",
        )
        self._device: Any = None
        self._handle: Any = None
        self._in_ep: Any = None
        self._out_ep: Any = None

    # ------------------------------------------------------------ lifecycle

    def open(self) -> None:
        if self._device is not None:
            return
        device = find_device(self.vid, self.pid)
        self._device = device
        detach_kernel_driver(device, self.interface_index)

        try:
            device.set_configuration()
        except usb.core.USBError as exc:
            if getattr(exc, "errno", None) not in (16,):  # 16 = busy
                raise ProtocolError(f"cannot set USB configuration: {exc}") from exc

        try:
            self._handle = device.detach_kernel_driver(self.interface_index)
        except Exception:
            self._handle = None

        cfg = device.get_active_configuration()
        try:
            interface = cfg[(0, self.interface_index)]
        except (IndexError, KeyError, ValueError):
            interface = None
            for candidate in cfg:
                interface = candidate
                break
        if interface is None:
            raise DeviceNotFound("no usable USB interface found")

        for endpoint in interface:
            if usb.util.endpoint_direction(endpoint.bEndpointAddress) == usb.util.ENDPOINT_IN:
                if usb.util.endpoint_type(endpoint.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK:
                    self._in_ep = endpoint
            else:
                if usb.util.endpoint_type(endpoint.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK:
                    self._out_ep = endpoint

        if self._out_ep is None:
            raise ProtocolError(
                "USB interface has no bulk OUT endpoint; this interface is not usable "
                "for maintenance traffic"
            )

        try:
            usb.util.claim_interface(device, self.interface_index)
        except usb.core.USBError as exc:
            raise AccessDenied(describe_usb_access_requirements(self.vid, self.pid)) from exc

    def close(self) -> None:
        if self._device is not None:
            with contextlib.suppress(Exception):
                usb.util.release_interface(self._device, self.interface_index)
            if self._handle is not None:
                with contextlib.suppress(Exception):
                    usb.util.attach_kernel_driver(self._device, self.interface_index)
        self._device = None
        self._handle = None
        self._in_ep = None
        self._out_ep = None

    # -------------------------------------------------------------- traffic

    def write(self, data: bytes) -> int:
        if self._device is None:
            raise DeviceNotFound("transport is not open")
        if self._out_ep is None:
            raise ProtocolError("no bulk OUT endpoint")
        try:
            return self._out_ep.write(data, timeout=self.timeout_ms) or len(data)
        except usb.core.USBError as exc:
            raise ProtocolError(f"USB write failed: {exc}") from exc

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        if self._device is None:
            raise DeviceNotFound("transport is not open")
        if self._in_ep is None:
            return b""
        try:
            return bytes(self._in_ep.read(size, timeout=int(timeout * 1000)) or b"")
        except usb.core.USBError as exc:
            if getattr(exc, "errno", None) in (110, 116):  # timeout
                return b""
            raise ProtocolError(f"USB read failed: {exc}") from exc

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        self.write(data)
        deadline = time.monotonic() + timeout
        chunks: list[bytes] = []
        while time.monotonic() < deadline:
            chunk = self.read(4096, timeout=min(settle, max(0.05, deadline - time.monotonic())))
            if chunk:
                chunks.append(chunk)
            else:
                # Device went quiet.
                if chunks:
                    break
        return b"".join(chunks)
