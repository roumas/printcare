# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""EPSON-CTRL protocol codec.

Epson printers expose a small vendor command set called **EPSON-CTRL**. It
is reachable through three different physical channels:

* **SNMP** — the command frame is encoded as a dotted OID appended to a
  vendor base (``1.3.6.1.4.1.1248.1.2.2.44.1.1.2.1``) and a plain GET
  returns the answer as an OctetString.
* **USB / IEEE 1284.4 (D4)** — the same frame is written to the
  ``EPSON-CTRL`` socket of a D4 session.
* **Windows spooler** — the frame is wrapped in the ESC/P "remote" framing.

This module owns the *framing* only: it turns a command and its arguments
into bytes, and turns the printer's answer back into structured data. It has
no I/O, so it is fully testable offline.

Frame layout
------------

A command is a two-byte mnemonic followed by a little-endian 16-bit payload
length and the payload itself::

    +--------+--------+------------------+------------------+
    | 'st'   | len_lo | len_hi           | payload (len)    |
    +--------+--------+------------------+------------------+

The EEPROM service command is ``||``::

    read  || <len=7>  rk0 rk1 0x41 0xBE 0xA0 addr_lo addr_hi
    write || <len=16> rk0 rk1 0x42 0xBD 0x21 addr_lo addr_hi value <key+1 x8>

``rk`` is the per-model *read key* and ``key+1`` is the per-model *write
key* with every byte incremented by one (``0`` stays ``0``). Both keys are
model specific and come from the maintenance database.

Answers look like ``@BDC PS\\r\\nEE:002F00;`` — ``EE:`` followed by the
4-hex-digit address and the 2-hex-digit value. A refusal is ``:NA;``.
"""

from __future__ import annotations

import re
import struct

__all__ = [
    "CMD_EEPROM",
    "CMD_STATUS",
    "CMD_VERSION",
    "EPSON_CTRL_OID_PREFIX",
    "MODEL_NAME_OID",
    "EpsonCtrlError",
    "build_frame",
    "encode_write_key",
    "frame_to_oid",
    "parse_eeprom_answer",
    "parse_status_answer",
    "read_payload",
    "write_acknowledged",
    "write_payload",
]

#: Vendor base of the SNMP tree that carries EPSON-CTRL frames.
EPSON_CTRL_OID_PREFIX = "1.3.6.1.4.1.1248.1.2.2.44.1.1.2.1"

#: OID holding the printer's model name as reported by its own firmware.
MODEL_NAME_OID = "1.3.6.1.4.1.1248.1.1.3.1.3.8.0"

#: EEPROM / NVRAM service command.
CMD_EEPROM = b"||"
#: Status query.
CMD_STATUS = b"st"
#: Firmware version query.
CMD_VERSION = b"vi"

# Sub-opcodes of the EEPROM service command.
_OP_READ = 0x41  # 'A'
_OP_WRITE = 0x42  # 'B'
_READ_TAG_1 = 0xBE
_READ_TAG_2 = 0xA0
_WRITE_TAG_1 = 0xBD
_WRITE_TAG_2 = 0x21

_EE_RE = re.compile(rb"EE:([0-9A-Fa-f]{6})")
_NA_MARKER = b":NA;"


class EpsonCtrlError(Exception):
    """Raised when the printer's answer cannot be interpreted."""


def build_frame(command: bytes, payload: bytes = b"") -> bytes:
    """Build an EPSON-CTRL frame.

    ``command`` is the two-byte mnemonic (``b"||"``, ``b"st"``, ``b"vi"``).
    """
    if len(command) != 2:
        raise ValueError(f"command must be two bytes, got {command!r}")
    if len(payload) > 0xFFFF:
        raise ValueError(f"payload too long: {len(payload)} bytes")
    return command + struct.pack("<H", len(payload)) + payload


def encode_write_key(key: bytes) -> bytes:
    """Encode a write key for the wire.

    Every byte is incremented by one; ``0`` is left alone so that a key
    padded with NUL bytes keeps its length.
    """
    return bytes((b + 1) & 0xFF if b != 0 else 0 for b in key)


def read_payload(read_key: bytes, address: int) -> bytes:
    """Build the payload of an EEPROM read request."""
    if len(read_key) != 2:
        raise ValueError(f"read key must be two bytes, got {read_key!r}")
    if not 0 <= address <= 0xFFFF:
        raise ValueError(f"address out of range: {address}")
    return bytes(
        (
            read_key[0],
            read_key[1],
            _OP_READ,
            _READ_TAG_1,
            _READ_TAG_2,
            address & 0xFF,
            (address >> 8) & 0xFF,
        )
    )


def write_payload(read_key: bytes, write_key: bytes, address: int, value: int) -> bytes:
    """Build the payload of an EEPROM write request.

    ``value`` must fit in a single byte: the protocol writes one cell at a
    time. A multi-cell counter is written as several requests.
    """
    if len(read_key) != 2:
        raise ValueError(f"read key must be two bytes, got {read_key!r}")
    if not write_key:
        raise ValueError("write key must not be empty")
    if not 0 <= address <= 0xFFFF:
        raise ValueError(f"address out of range: {address}")
    if not 0 <= value <= 0xFF:
        raise ValueError(f"value out of range: {value}")
    return bytes(
        (
            read_key[0],
            read_key[1],
            _OP_WRITE,
            _WRITE_TAG_1,
            _WRITE_TAG_2,
            address & 0xFF,
            (address >> 8) & 0xFF,
            value & 0xFF,
        )
    ) + encode_write_key(write_key)


def frame_to_oid(frame: bytes, prefix: str = EPSON_CTRL_OID_PREFIX) -> str:
    """Encode a command frame as a dotted OID for the SNMP channel.

    Each byte of the frame becomes one arc of the OID. Bytes above 127 are
    encoded as multi-byte arcs by the SNMP BER encoder.
    """
    return prefix + "." + ".".join(str(byte) for byte in frame)


def parse_eeprom_answer(data: bytes) -> tuple[int, int]:
    """Extract ``(address, value)`` from an EEPROM read answer.

    Raises :class:`EpsonCtrlError` when the printer refused the request
    (``:NA;``) or answered something else entirely.
    """
    if _NA_MARKER in data:
        raise EpsonCtrlError(
            "the printer refused the EEPROM request over this channel "
            "(:NA;). Try the USB channel, or check that SNMP is enabled."
        )
    match = _EE_RE.search(data)
    if match is None:
        preview = data[:80].decode("latin-1", errors="replace")
        raise EpsonCtrlError(f"no EEPROM payload in the answer: {preview!r}")
    digits = match.group(1).decode("ascii")
    address = int(digits[:4], 16)
    value = int(digits[4:], 16)
    return address, value


def parse_status_answer(data: bytes) -> str:
    """Return the human-readable part of a status answer."""
    text = data.decode("latin-1", errors="replace")
    # Drop the leading framing noise the printer prepends to its answer.
    marker = text.find("@BDC")
    if marker >= 0:
        text = text[marker:]
    return text.strip()


def write_acknowledged(data: bytes) -> bool:
    """Tell whether the printer claims the write succeeded.

    The printer answers ``:OK;`` on success. This is **not** proof that the
    cell was written: the upstream documentation warns that some firmwares
    answer ``:OK;`` even when the write was refused. Every write must
    therefore be confirmed by reading the cell back.
    """
    return b":OK;" in data
