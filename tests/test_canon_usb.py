# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the resolution of the Canon vendor control transfers.

The layout is the one ``usbprint.sys`` implements, recovered by a static
decompile of the driver: the prefix of the frame is the setup packet *and*
the beginning of the data stage.
"""

from __future__ import annotations

import pytest

from prnreset.core.canon_usb import (
    BMREQTYPE_VENDOR_GET,
    BMREQTYPE_VENDOR_SET,
    vendor_get_setup,
    vendor_set_setup,
)
from prnreset.core.transport import ProtocolError


def test_the_set_transfer_is_a_vendor_control_out() -> None:
    setup = vendor_set_setup(bytes.fromhex("8500000d0000"))
    assert setup.bm_request_type == BMREQTYPE_VENDOR_SET == 0x41
    assert setup.b_request == 0x85
    assert setup.is_out


def test_the_get_transfer_is_a_vendor_control_in() -> None:
    setup = vendor_get_setup(bytes.fromhex("820000"))
    assert setup.bm_request_type == BMREQTYPE_VENDOR_GET == 0xC1
    assert setup.b_request == 0x82
    assert not setup.is_out


def test_the_value_is_the_two_argument_bytes_big_endian() -> None:
    setup = vendor_set_setup(bytes.fromhex("85123456"))
    assert setup.w_value == 0x1234


def test_the_prefix_is_not_stripped_from_the_data_stage() -> None:
    """The whole frame goes on the wire: this is what makes it work."""
    frame = bytes.fromhex("8500000d0000")
    setup = vendor_set_setup(frame)
    assert setup.data_or_length == frame
    assert setup.data_or_length[:3] == bytes.fromhex("850000")


def test_the_read_length_is_the_output_buffer_length() -> None:
    setup = vendor_get_setup(bytes.fromhex("820000"), length=64)
    assert setup.data_or_length == 64


def test_a_short_frame_is_refused() -> None:
    with pytest.raises(ProtocolError, match="too short"):
        vendor_set_setup(b"\x85\x00")
    with pytest.raises(ProtocolError, match="too short"):
        vendor_get_setup(b"\x82")


def test_a_negative_read_length_is_refused() -> None:
    with pytest.raises(ProtocolError, match="positive read length"):
        vendor_get_setup(bytes.fromhex("820000"), length=0)


def test_the_setup_describes_itself() -> None:
    description = vendor_set_setup(bytes.fromhex("8500000d0000")).describe()
    assert "bmRequestType=0x41" in description
    assert "bRequest=0x85" in description
    assert "wValue=0x0000" in description
    assert "85 00 00 0d 00 00" in description
