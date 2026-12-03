# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the Windows USBPRINT transport.

The hardware-facing parts cannot be tested without a printer, so the tests
focus on the parts that can be wrong in a way that is invisible until a
real device is plugged in: the IOCTL numbers, the device interface GUID,
the structure layouts and the error handling.
"""

from __future__ import annotations

import ctypes

import pytest

from prnreset.core.transport import DeviceNotFound
from prnreset.core.usbprint import (
    GUID_DEVINTERFACE_USBPRINT,
    IOCTL_USBPRINT_GET_1284_ID,
    IOCTL_USBPRINT_SOFT_RESET,
    OVERLAPPED,
    SP_DEVICE_INTERFACE_DATA,
    UsbPrintTransport,
    list_usbprint_devices,
)


def test_the_ioctl_numbers_match_the_usbprint_driver() -> None:
    # CTL_CODE(FILE_DEVICE_UNKNOWN, 0x34, METHOD_BUFFERED, FILE_ANY_ACCESS)
    assert IOCTL_USBPRINT_GET_1284_ID == 0x220034
    assert IOCTL_USBPRINT_GET_1284_ID == 2228276
    # CTL_CODE(FILE_DEVICE_UNKNOWN, 0x40, METHOD_BUFFERED, FILE_ANY_ACCESS)
    assert IOCTL_USBPRINT_SOFT_RESET == 0x220040
    assert IOCTL_USBPRINT_SOFT_RESET == 2228288


def test_the_device_interface_guid_is_the_usbprint_one() -> None:
    assert str(GUID_DEVINTERFACE_USBPRINT) == "{28D78FAD-5A12-11D1-AE5B-0000F803A8C2}"


def test_the_guid_layout_is_the_windows_one() -> None:
    assert ctypes.sizeof(GUID_DEVINTERFACE_USBPRINT) == 16
    assert GUID_DEVINTERFACE_USBPRINT.Data1 == 0x28D78FAD
    assert GUID_DEVINTERFACE_USBPRINT.Data2 == 0x5A12
    assert GUID_DEVINTERFACE_USBPRINT.Data3 == 0x11D1


def test_the_device_interface_data_structure_is_pointer_sized() -> None:
    # ULONG_PTR is pointer-sized: 8 bytes on 64-bit systems, 4 on 32-bit
    # ones. It comes after cbSize (4), the GUID (16) and Flags (4).
    pointer_size = ctypes.sizeof(ctypes.c_void_p)
    assert SP_DEVICE_INTERFACE_DATA.Reserved.offset == 24
    assert ctypes.sizeof(SP_DEVICE_INTERFACE_DATA) == 24 + pointer_size


def test_the_overlapped_structure_matches_windows() -> None:
    # Internal, InternalHigh, Offset, OffsetHigh, hEvent
    expected = 2 * ctypes.sizeof(ctypes.c_size_t) + 2 * 4 + ctypes.sizeof(ctypes.c_void_p)
    assert ctypes.sizeof(OVERLAPPED) == expected


@pytest.mark.skipif(not hasattr(ctypes, "WinDLL"), reason="Windows only")
def test_enumeration_returns_a_list() -> None:
    # The result depends on the hardware, but the call must not raise.
    devices = list_usbprint_devices()
    assert isinstance(devices, list)
    for device in devices:
        assert device.path


@pytest.mark.skipif(not hasattr(ctypes, "WinDLL"), reason="Windows only")
def test_opening_an_unknown_path_fails_cleanly() -> None:
    transport = UsbPrintTransport(path=r"\\?\USB#ROOT#nonexistent")
    with pytest.raises(DeviceNotFound):
        transport.open()


def test_transport_is_not_open_before_open() -> None:
    transport = UsbPrintTransport(path="whatever")
    with pytest.raises(DeviceNotFound):
        transport.write(b"x")
    with pytest.raises(DeviceNotFound):
        transport.read()


def test_transport_info_describes_the_endpoint() -> None:
    transport = UsbPrintTransport(path="some-path")
    assert transport.info.kind == "usbprint"
    assert transport.info.identifier == "some-path"
    assert "some-path" in transport.info.description
