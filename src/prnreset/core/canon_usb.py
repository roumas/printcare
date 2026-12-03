# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors
#
# The vendor control-transfer layout follows the reverse engineering of
# usbprint.sys published by Jesssullivan/canon-megatank-reset (Zlib for the
# code, CC-BY-4.0 for the documentation). See NOTICE.md.

"""The Canon maintenance transport: vendor control transfers on EP0.

Canon's maintenance channel does not run on the bulk endpoints. It runs on
**vendor control transfers** of the printer interface — the same ones
Windows' ``usbprint.sys`` emits for its ``VENDOR_SET_COMMAND`` and
``VENDOR_GET_COMMAND`` IOCTLs.

The application frame
---------------------

The vendor tool builds its frames as ``[cmd][arg_hi][arg_lo][operand]``.
``usbprint.sys`` maps the first three bytes onto the USB setup packet and
puts **the whole frame** in the data stage:

============  ==================  ==========================
Direction     ``bmRequestType``   ``bRequest`` / ``wValue``
============  ==================  ==========================
SET (out)     ``0x41``            ``frame[0]`` / ``frame[1] << 8 | frame[2]``
GET (in)      ``0xC1``            ``frame[0]`` / ``frame[1] << 8 | frame[2]``
============  ==================  ==========================

The decisive detail — and the one that costs days when it is missed — is
that **the prefix is not stripped**. The first three bytes are the setup
*and* the first three bytes of the data stage. Splitting them produces a
different transfer, and the device stalls.

``usbprint.sys`` caps a control buffer at 4096 bytes; a larger read fails.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from prnreset.core.transport import ProtocolError

__all__ = [
    "BMREQTYPE_VENDOR_GET",
    "BMREQTYPE_VENDOR_SET",
    "CanonicalVendorControl",
    "VendorSetup",
    "vendor_get_setup",
    "vendor_set_setup",
]

#: Vendor, recipient = interface, direction = OUT.
BMREQTYPE_VENDOR_SET = 0x41

#: Vendor, recipient = interface, direction = IN.
BMREQTYPE_VENDOR_GET = 0xC1

#: The shortest frame ``usbprint.sys`` accepts: the request and the two
#: value bytes.
APP_FRAME_MIN = 3

#: The default length of a reply read.
DEFAULT_RECV_LEN = 64


class CanonicalVendorControl(Protocol):
    """What the transport needs from the USB backend.

    :class:`prnreset.core.usbprint.UsbPrintTransport` satisfies it; so
    does a recording fake, which is what the tests use.
    """

    def vendor_set(self, data: bytes) -> bytes:
        """Send a vendor control-OUT."""

    def vendor_get(self, header: bytes, length: int) -> bytes:
        """Send a vendor control-IN and return the reply."""


@dataclass(frozen=True)
class VendorSetup:
    """The control transfer one application frame resolves to.

    The object is kept so that a dry-run can show the operator the exact
    transfer that would go on the wire, without sending it.
    """

    bm_request_type: int
    b_request: int
    w_value: int
    data_or_length: bytes | int

    @property
    def is_out(self) -> bool:
        """Whether the transfer goes from the host to the device."""
        return (self.bm_request_type & 0x80) == 0

    def describe(self) -> str:
        """A one-line description, for the logs and the dry-run."""
        tail = (
            f"data={self.data_or_length.hex(' ')}"
            if isinstance(self.data_or_length, bytes)
            else f"wLength={self.data_or_length}"
        )
        return (
            f"bmRequestType=0x{self.bm_request_type:02x} "
            f"bRequest=0x{self.b_request:02x} "
            f"wValue=0x{self.w_value:04x} {tail}"
        )


def _check_frame(frame: bytes) -> None:
    if len(frame) < APP_FRAME_MIN:
        raise ProtocolError(
            f"the application frame is too short ({len(frame)} < {APP_FRAME_MIN}): "
            "usbprint.sys needs the request and the two value bytes"
        )


def _wvalue(frame: bytes) -> int:
    """The ``wValue`` of a frame: ``(frame[1] << 8) | frame[2]``."""
    return ((frame[1] << 8) | frame[2]) & 0xFFFF


def vendor_set_setup(frame: bytes) -> VendorSetup:
    """Resolve the vendor control-OUT of an application frame."""
    _check_frame(frame)
    return VendorSetup(
        bm_request_type=BMREQTYPE_VENDOR_SET,
        b_request=frame[0],
        w_value=_wvalue(frame),
        data_or_length=bytes(frame),
    )


def vendor_get_setup(frame: bytes, *, length: int = DEFAULT_RECV_LEN) -> VendorSetup:
    """Resolve the vendor control-IN of an application frame."""
    _check_frame(frame)
    if length <= 0:
        raise ProtocolError("a vendor control-IN needs a positive read length")
    return VendorSetup(
        bm_request_type=BMREQTYPE_VENDOR_GET,
        b_request=frame[0],
        w_value=_wvalue(frame),
        data_or_length=length,
    )
