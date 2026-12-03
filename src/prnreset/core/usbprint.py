# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2025-2026 CiRIP
# Copyright (C) 2026 prn-reset-hub contributors
#
# This file is an adaptation of the Windows USBPRINT backend of the
# "ez-reset" project (https://github.com/CiRIP/ez-reset), which is licensed
# under the GNU Affero General Public License v3.0. The D4 layer built on top
# of it lives in ``prnreset/core/d4.py``.
#
# It also incorporates the USBPRINT IOCTL numbers, the
# ``GUID_DEVINTERFACE_USBPRINT`` definition and the SetupAPI structures from
# the pywinusb project (https://github.com/rene-aguirre/pywinusb), which is
# distributed under the BSD 3-Clause licence:
#
# Copyright (c) 2008-2012, RENE F. AGUIRRE
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
#  * Redistributions of source code must retain the above copyright notice,
#    this list of conditions and the following disclaimer.
#
#  * Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.
#
#  * Neither the name of the pywinusb nor the names of its contributors may
#    be used to endorse or promote products derived from this software without
#    specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
# LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
# CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.

"""Windows USB printer interface transport, built on ``ctypes`` only.

Why not PyUSB?
--------------
Because on Windows the printer is already bound to a driver, and the
interface this project needs is the one the *USB Printing Support* stack
exposes. That interface is reachable through the ``USBPRINT`` device
interface class, which needs no driver replacement at all: no Zadig, no
WinUSB, no libusb filter driver. Only the standard library is required.

This is the transport that carries the Epson ``EPSON-CTRL`` protocol over
IEEE 1284.4 (D4), see :mod:`prnreset.core.epson_usb`.

How it works
------------

1. :func:`list_usbprint_devices` enumerates the device interfaces of the
   ``GUID_DEVINTERFACE_USBPRINT`` class through SetupAPI.
2. Each interface is opened with ``CreateFileW`` using
   ``FILE_SHARE_READ | FILE_SHARE_WRITE`` so that the print spooler can
   keep using the printer at the same time.
3. Reads and writes use overlapped I/O, which is what makes a read timeout
   possible instead of blocking the GUI forever on an unresponsive printer.

The handle is opened **without** ``FILE_FLAG_NO_BUFFERING``: that flag
requires sector-aligned buffers and sector-multiple lengths, which the
variable-length D4 frames do not satisfy.
"""

from __future__ import annotations

import ctypes
import struct
import sys
import time
from dataclasses import dataclass
from typing import Any

from prnreset.core.transport import (
    AccessDenied,
    DeviceNotFound,
    ProtocolError,
    Transport,
    TransportInfo,
)

__all__ = [
    "UsbPrintDevice",
    "UsbPrintTransport",
    "list_usbprint_devices",
]

_IS_WINDOWS = sys.platform == "win32"

# ---------------------------------------------------------------------------
# Windows constants
# ---------------------------------------------------------------------------

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x00000080
FILE_FLAG_OVERLAPPED = 0x40000000

INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

DIGCF_PRESENT = 0x00000002
DIGCF_DEVICEINTERFACE = 0x00000010

ERROR_ACCESS_DENIED = 5
ERROR_SHARING_VIOLATION = 32
ERROR_INSUFFICIENT_BUFFER = 122
ERROR_OPERATION_ABORTED = 995
ERROR_IO_PENDING = 997
ERROR_NO_MORE_ITEMS = 259

WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF

#: ``CTL_CODE(FILE_DEVICE_UNKNOWN, 0x34, METHOD_BUFFERED, FILE_ANY_ACCESS)``.
IOCTL_USBPRINT_GET_1284_ID = 2228276
#: ``CTL_CODE(FILE_DEVICE_UNKNOWN, 0x38, METHOD_BUFFERED, FILE_ANY_ACCESS)``.
#:
#: The vendor **control-OUT** of ``usbprint.sys``: it turns the input
#: buffer into a vendor control transfer on the printer interface.
IOCTL_USBPRINT_VENDOR_SET = 2228280
#: ``CTL_CODE(FILE_DEVICE_UNKNOWN, 0x3C, METHOD_BUFFERED, FILE_ANY_ACCESS)``.
#:
#: The vendor **control-IN**: the input buffer carries the request header,
#: the output buffer receives the reply.
IOCTL_USBPRINT_VENDOR_GET = 2228284
#: ``CTL_CODE(FILE_DEVICE_UNKNOWN, 0x40, METHOD_BUFFERED, FILE_ANY_ACCESS)``.
IOCTL_USBPRINT_SOFT_RESET = 2228288

#: Largest chunk transferred in a single read or write.
MAX_TRANSFER_SIZE = 0x10000

#: Largest control buffer ``usbprint.sys`` accepts. A larger request fails
#: with ``ERROR_CRC``.
MAX_VENDOR_CONTROL_SIZE = 4096

# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

# The Windows scalar types. Their exact width matters only on Windows, which
# is the only platform this transport supports; the module raises before any
# structure is used elsewhere.
DWORD = ctypes.c_ulong
BOOL = ctypes.c_long
HANDLE = ctypes.c_void_p
WCHAR = ctypes.c_wchar
WORD = ctypes.c_ushort


class GUID(ctypes.Structure):
    """The Windows ``GUID`` structure."""

    _fields_ = (
        ("Data1", DWORD),
        ("Data2", WORD),
        ("Data3", WORD),
        ("Data4", ctypes.c_ubyte * 8),
    )

    def __str__(self) -> str:
        high = bytes(self.Data4[:2]).hex().upper()
        low = bytes(self.Data4[2:]).hex().upper()
        return f"{{{self.Data1:08X}-{self.Data2:04X}-{self.Data3:04X}-{high}-{low}}}"


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    """``SP_DEVICE_INTERFACE_DATA`` from ``setupapi.h``."""

    _fields_ = (
        ("cbSize", DWORD),
        ("InterfaceClassGuid", GUID),
        ("Flags", DWORD),
        ("Reserved", ctypes.c_size_t),  # ULONG_PTR
    )


class OVERLAPPED(ctypes.Structure):
    """The Windows ``OVERLAPPED`` structure."""

    _fields_ = (
        ("Internal", ctypes.c_size_t),
        ("InternalHigh", ctypes.c_size_t),
        ("Offset", DWORD),
        ("OffsetHigh", DWORD),
        ("hEvent", HANDLE),
    )


#: ``GUID_DEVINTERFACE_USBPRINT``: ``{28D78FAD-5A12-11D1-AE5B-0000F803A8C2}``.
GUID_DEVINTERFACE_USBPRINT = GUID(
    0x28D78FAD,
    0x5A12,
    0x11D1,
    (ctypes.c_ubyte * 8)(0xAE, 0x5B, 0x00, 0x00, 0xF8, 0x03, 0xA8, 0xC2),
)

#: ``SP_DEVICE_INTERFACE_DETAIL_DATA_W.cbSize`` is 8 on 64-bit systems and 6
#: on 32-bit ones, because the structure is padded to pointer alignment.
_DETAIL_CB_SIZE = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6

# ---------------------------------------------------------------------------
# API bindings, loaded lazily so that the module imports everywhere
# ---------------------------------------------------------------------------

_kernel32: Any = None
_setupapi: Any = None


def _ensure_apis() -> None:
    """Bind the Windows APIs. Raises :class:`DeviceNotFound` off Windows."""
    global _kernel32, _setupapi
    if _kernel32 is not None and _setupapi is not None:
        return
    if not _IS_WINDOWS:
        raise DeviceNotFound("the USBPRINT transport is only available on Windows")

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _setupapi = ctypes.WinDLL("setupapi", use_last_error=True)

    _setupapi.SetupDiGetClassDevsW.restype = HANDLE
    _setupapi.SetupDiGetClassDevsW.argtypes = [
        ctypes.POINTER(GUID),
        ctypes.c_wchar_p,
        HANDLE,
        DWORD,
    ]
    _setupapi.SetupDiDestroyDeviceInfoList.restype = BOOL
    _setupapi.SetupDiDestroyDeviceInfoList.argtypes = [HANDLE]
    _setupapi.SetupDiEnumDeviceInterfaces.restype = BOOL
    _setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
        HANDLE,
        ctypes.c_void_p,
        ctypes.POINTER(GUID),
        DWORD,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
    ]
    _setupapi.SetupDiGetDeviceInterfaceDetailW.restype = BOOL
    _setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        HANDLE,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
        ctypes.c_void_p,
        DWORD,
        ctypes.POINTER(DWORD),
        ctypes.c_void_p,
    ]

    _kernel32.CreateFileW.restype = HANDLE
    _kernel32.CreateFileW.argtypes = [
        ctypes.c_wchar_p,
        DWORD,
        DWORD,
        ctypes.c_void_p,
        DWORD,
        DWORD,
        HANDLE,
    ]
    _kernel32.CloseHandle.restype = BOOL
    _kernel32.CloseHandle.argtypes = [HANDLE]
    _kernel32.ReadFile.restype = BOOL
    _kernel32.ReadFile.argtypes = [
        HANDLE,
        ctypes.c_void_p,
        DWORD,
        ctypes.POINTER(DWORD),
        ctypes.POINTER(OVERLAPPED),
    ]
    _kernel32.WriteFile.restype = BOOL
    _kernel32.WriteFile.argtypes = [
        HANDLE,
        ctypes.c_void_p,
        DWORD,
        ctypes.POINTER(DWORD),
        ctypes.POINTER(OVERLAPPED),
    ]
    _kernel32.DeviceIoControl.restype = BOOL
    _kernel32.DeviceIoControl.argtypes = [
        HANDLE,
        DWORD,
        ctypes.c_void_p,
        DWORD,
        ctypes.c_void_p,
        DWORD,
        ctypes.POINTER(DWORD),
        ctypes.POINTER(OVERLAPPED),
    ]
    _kernel32.CreateEventW.restype = HANDLE
    _kernel32.CreateEventW.argtypes = [
        ctypes.c_void_p,
        BOOL,
        BOOL,
        ctypes.c_wchar_p,
    ]
    _kernel32.WaitForSingleObject.restype = DWORD
    _kernel32.WaitForSingleObject.argtypes = [HANDLE, DWORD]
    _kernel32.GetOverlappedResult.restype = BOOL
    _kernel32.GetOverlappedResult.argtypes = [
        HANDLE,
        ctypes.POINTER(OVERLAPPED),
        ctypes.POINTER(DWORD),
        BOOL,
    ]
    _kernel32.CancelIoEx.restype = BOOL
    _kernel32.CancelIoEx.argtypes = [HANDLE, ctypes.POINTER(OVERLAPPED)]


# ---------------------------------------------------------------------------
# Enumeration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UsbPrintDevice:
    """One USB printer interface exposed by Windows."""

    path: str
    description: str = ""

    def __str__(self) -> str:
        return self.description or self.path


def _interface_path(
    device_info: HANDLE,
    interface_data: SP_DEVICE_INTERFACE_DATA,
) -> str:
    """Resolve the device path of one interface, SetupAPI style."""
    assert _setupapi is not None
    required = DWORD(0)
    ok = _setupapi.SetupDiGetDeviceInterfaceDetailW(
        device_info,
        ctypes.byref(interface_data),
        None,
        0,
        ctypes.byref(required),
        None,
    )
    if ok:  # pragma: no cover - the first call is expected to fail
        return ""
    error = ctypes.get_last_error()
    if error != ERROR_INSUFFICIENT_BUFFER:
        raise DeviceNotFound(f"SetupDiGetDeviceInterfaceDetailW failed: {ctypes.WinError(error)}")

    buffer = ctypes.create_string_buffer(required.value)
    struct.pack_into("<I", buffer, 0, _DETAIL_CB_SIZE)
    ok = _setupapi.SetupDiGetDeviceInterfaceDetailW(
        device_info,
        ctypes.byref(interface_data),
        buffer,
        required.value,
        None,
        None,
    )
    if not ok:
        error = ctypes.get_last_error()
        raise DeviceNotFound(f"SetupDiGetDeviceInterfaceDetailW failed: {ctypes.WinError(error)}")
    return ctypes.wstring_at(ctypes.byref(buffer, 4))


def list_usbprint_devices() -> list[UsbPrintDevice]:
    """List the USB printer interfaces currently plugged in.

    This does not need a driver replacement: it enumerates the interfaces
    published by the "USB Printing Support" stack.
    """
    _ensure_apis()
    assert _setupapi is not None

    devices: list[UsbPrintDevice] = []
    device_info = _setupapi.SetupDiGetClassDevsW(
        ctypes.byref(GUID_DEVINTERFACE_USBPRINT),
        None,
        None,
        DIGCF_PRESENT | DIGCF_DEVICEINTERFACE,
    )
    if not device_info or device_info == INVALID_HANDLE_VALUE:
        raise DeviceNotFound("SetupDiGetClassDevs did not return a device list")

    try:
        index = 0
        while True:
            interface_data = SP_DEVICE_INTERFACE_DATA()
            interface_data.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
            ok = _setupapi.SetupDiEnumDeviceInterfaces(
                device_info,
                None,
                ctypes.byref(GUID_DEVINTERFACE_USBPRINT),
                index,
                ctypes.byref(interface_data),
            )
            if not ok:
                error = ctypes.get_last_error()
                if error == ERROR_NO_MORE_ITEMS:
                    break
                raise DeviceNotFound(
                    f"SetupDiEnumDeviceInterfaces failed: {ctypes.WinError(error)}"
                )
            path = _interface_path(device_info, interface_data)
            if path:
                devices.append(UsbPrintDevice(path=path, description=path))
            index += 1
    finally:
        _setupapi.SetupDiDestroyDeviceInfoList(device_info)

    return devices


# ---------------------------------------------------------------------------
# Transport
# ---------------------------------------------------------------------------


class UsbPrintTransport(Transport):
    """Byte channel to a Windows USB printer interface."""

    def __init__(
        self,
        path: str | None = None,
        *,
        timeout: float = 3.0,
        soft_reset: bool = True,
        info: TransportInfo | None = None,
    ) -> None:
        self.path = path
        self.timeout = timeout
        self.soft_reset = soft_reset
        self._handle: HANDLE | None = None
        self._buffer = b""
        self.info = info or TransportInfo(
            kind="usbprint",
            identifier=path or "auto",
            description=f"USB printer interface ({path or 'first available'})",
        )

    # ------------------------------------------------------------ lifecycle

    def open(self) -> None:
        if self._handle is not None:
            return
        _ensure_apis()

        path = self.path
        if not path:
            devices = list_usbprint_devices()
            if not devices:
                raise DeviceNotFound(
                    "no USB printer interface found. Connect the printer with USB "
                    "and make sure the 'USB Printing Support' driver is installed."
                )
            path = devices[0].path
            self.path = path
            self.info = TransportInfo(
                kind="usbprint",
                identifier=path,
                description=f"USB printer interface ({path})",
            )

        assert _kernel32 is not None
        handle = _kernel32.CreateFileW(
            path,
            GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OVERLAPPED,
            None,
        )
        if not handle or handle == INVALID_HANDLE_VALUE:
            error = ctypes.get_last_error()
            if error in (ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION):
                raise AccessDenied(
                    f"cannot open the USB printer interface {path}: "
                    f"{ctypes.WinError(error)}. Another application (often the "
                    "print spooler) may hold it exclusively."
                )
            raise DeviceNotFound(
                f"cannot open the USB printer interface {path}: {ctypes.WinError(error)}"
            )

        self._handle = handle
        if self.soft_reset:
            try:
                self._device_io_control(IOCTL_USBPRINT_SOFT_RESET, b"", 1024)
            except Exception:
                self.close()
                raise

    def close(self) -> None:
        if self._handle is not None and _kernel32 is not None:
            _kernel32.CloseHandle(self._handle)
        self._handle = None
        self._buffer = b""

    # -------------------------------------------------------------- traffic

    def write(self, data: bytes) -> int:
        if self._handle is None:
            raise DeviceNotFound("transport is not open")
        offset = 0
        while offset < len(data):
            written = self._write_once(data[offset:], self.timeout)
            if written <= 0:
                raise ProtocolError("timed out writing to the USB printer interface")
            offset += written
        return len(data)

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        """Return up to ``size`` bytes; an empty buffer means "nothing yet"."""
        if self._handle is None:
            raise DeviceNotFound("transport is not open")
        if self._buffer:
            chunk = self._buffer[:size]
            self._buffer = self._buffer[size:]
            return chunk
        return self._read_once(min(size, MAX_TRANSFER_SIZE), timeout)

    def read_exact(self, size: int, timeout: float = 3.0) -> bytes:
        """Read exactly ``size`` bytes or raise :class:`ProtocolError`."""
        if self._handle is None:
            raise DeviceNotFound("transport is not open")
        deadline = time.monotonic() + timeout
        while len(self._buffer) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProtocolError(
                    f"timed out reading {size} bytes from the USB printer interface"
                )
            chunk = self._read_once(
                min(size - len(self._buffer), MAX_TRANSFER_SIZE),
                min(remaining, 0.5),
            )
            if chunk:
                self._buffer += chunk
        data = self._buffer[:size]
        self._buffer = self._buffer[size:]
        return data

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        self.write(data)
        deadline = time.monotonic() + timeout
        chunks: list[bytes] = []
        while time.monotonic() < deadline:
            chunk = self.read(
                4096,
                timeout=min(settle, max(0.05, deadline - time.monotonic())),
            )
            if chunk:
                chunks.append(chunk)
            elif chunks:
                break
        return b"".join(chunks)

    def drain(self) -> None:
        """Discard everything the device has buffered."""
        if self._handle is None:
            return
        self._buffer = b""
        while True:
            chunk = self._read_once(MAX_TRANSFER_SIZE, 0.05)
            if not chunk:
                return

    def identify(self) -> str:
        """Return the IEEE 1284 identification string of the printer."""
        if self._handle is None:
            raise DeviceNotFound("transport is not open")
        data = self._device_io_control(IOCTL_USBPRINT_GET_1284_ID, b"", 1024)
        return data.decode("ascii", errors="replace").strip("\x00").strip()

    def vendor_set(self, data: bytes) -> bytes:
        """Send a vendor control-OUT (``VENDOR_SET_COMMAND``).

        ``usbprint.sys`` does **not** strip anything from the buffer: the
        whole buffer is the OUT data stage, and its first three bytes also
        provide ``bRequest`` and ``wValue``. Splitting the frame would
        produce a different data stage, and the device stalls.
        """
        if self._handle is None:
            raise DeviceNotFound("transport is not open")
        if len(data) < 3:
            raise ProtocolError(
                "a vendor control-OUT needs at least 3 bytes (the request and the two value bytes)"
            )
        return self._device_io_control(IOCTL_USBPRINT_VENDOR_SET, data, 0)

    def vendor_get(self, header: bytes, length: int) -> bytes:
        """Send a vendor control-IN (``VENDOR_GET_COMMAND``).

        The header carries the request and the two value bytes; the reply
        is read into a buffer of ``length`` bytes. ``usbprint.sys`` caps a
        control buffer at 4096 bytes.
        """
        if self._handle is None:
            raise DeviceNotFound("transport is not open")
        if len(header) < 3:
            raise ProtocolError(
                "a vendor control-IN needs at least 3 bytes (the request and the two value bytes)"
            )
        if length <= 0:
            raise ProtocolError("a vendor control-IN needs a positive read length")
        return self._device_io_control(
            IOCTL_USBPRINT_VENDOR_GET,
            header,
            min(length, MAX_VENDOR_CONTROL_SIZE),
        )

    # --------------------------------------------------------------- helpers

    def _read_once(self, size: int, timeout: float) -> bytes:
        assert _kernel32 is not None
        event = _kernel32.CreateEventW(None, True, False, None)
        if not event:
            raise ProtocolError("CreateEvent failed")
        try:
            overlapped = OVERLAPPED()
            overlapped.hEvent = event
            buffer = ctypes.create_string_buffer(size)
            transferred = DWORD(0)
            ok = _kernel32.ReadFile(
                self._handle,
                buffer,
                size,
                ctypes.byref(transferred),
                ctypes.byref(overlapped),
            )
            if not ok:
                error = ctypes.get_last_error()
                if error != ERROR_IO_PENDING:
                    if error == ERROR_OPERATION_ABORTED:
                        return b""
                    raise ProtocolError(
                        f"reading from the USB printer interface failed: {ctypes.WinError(error)}"
                    )
                wait = _kernel32.WaitForSingleObject(event, int(max(timeout, 0.0) * 1000))
                if wait == WAIT_TIMEOUT:
                    _kernel32.CancelIoEx(self._handle, ctypes.byref(overlapped))
                    _kernel32.WaitForSingleObject(event, 1000)
                    return b""
                if wait != WAIT_OBJECT_0:
                    raise ProtocolError("waiting for the USB printer interface failed")
                if not _kernel32.GetOverlappedResult(
                    self._handle,
                    ctypes.byref(overlapped),
                    ctypes.byref(transferred),
                    False,
                ):
                    error = ctypes.get_last_error()
                    raise ProtocolError(f"the USB read did not complete: {ctypes.WinError(error)}")
            return buffer.raw[: transferred.value]
        finally:
            _kernel32.CloseHandle(event)

    def _write_once(self, data: bytes, timeout: float) -> int:
        assert _kernel32 is not None
        event = _kernel32.CreateEventW(None, True, False, None)
        if not event:
            raise ProtocolError("CreateEvent failed")
        try:
            overlapped = OVERLAPPED()
            overlapped.hEvent = event
            buffer = ctypes.create_string_buffer(data, len(data))
            transferred = DWORD(0)
            ok = _kernel32.WriteFile(
                self._handle,
                buffer,
                len(data),
                ctypes.byref(transferred),
                ctypes.byref(overlapped),
            )
            if not ok:
                error = ctypes.get_last_error()
                if error != ERROR_IO_PENDING:
                    raise ProtocolError(
                        f"writing to the USB printer interface failed: {ctypes.WinError(error)}"
                    )
                wait = _kernel32.WaitForSingleObject(event, int(max(timeout, 0.0) * 1000))
                if wait == WAIT_TIMEOUT:
                    _kernel32.CancelIoEx(self._handle, ctypes.byref(overlapped))
                    _kernel32.WaitForSingleObject(event, 1000)
                    return 0
                if wait != WAIT_OBJECT_0:
                    raise ProtocolError("waiting for the USB printer interface failed")
                if not _kernel32.GetOverlappedResult(
                    self._handle,
                    ctypes.byref(overlapped),
                    ctypes.byref(transferred),
                    False,
                ):
                    error = ctypes.get_last_error()
                    raise ProtocolError(f"the USB write did not complete: {ctypes.WinError(error)}")
            return transferred.value
        finally:
            _kernel32.CloseHandle(event)

    def _device_io_control(self, code: int, input_data: bytes, output_size: int) -> bytes:
        assert _kernel32 is not None
        event = _kernel32.CreateEventW(None, True, False, None)
        if not event:
            raise ProtocolError("CreateEvent failed")
        try:
            overlapped = OVERLAPPED()
            overlapped.hEvent = event
            input_buffer = (
                ctypes.create_string_buffer(input_data, len(input_data)) if input_data else None
            )
            output_buffer = ctypes.create_string_buffer(output_size)
            returned = DWORD(0)
            ok = _kernel32.DeviceIoControl(
                self._handle,
                code,
                input_buffer,
                len(input_data),
                output_buffer,
                output_size,
                ctypes.byref(returned),
                ctypes.byref(overlapped),
            )
            if not ok:
                error = ctypes.get_last_error()
                if error != ERROR_IO_PENDING:
                    raise ProtocolError(
                        f"DeviceIoControl(0x{code:X}) failed: {ctypes.WinError(error)}"
                    )
                wait = _kernel32.WaitForSingleObject(event, 5000)
                if wait != WAIT_OBJECT_0:
                    raise ProtocolError(f"DeviceIoControl(0x{code:X}) did not complete in time")
                if not _kernel32.GetOverlappedResult(
                    self._handle,
                    ctypes.byref(overlapped),
                    ctypes.byref(returned),
                    False,
                ):
                    error = ctypes.get_last_error()
                    raise ProtocolError(
                        f"DeviceIoControl(0x{code:X}) failed: {ctypes.WinError(error)}"
                    )
            return output_buffer.raw[: returned.value]
        finally:
            _kernel32.CloseHandle(event)
