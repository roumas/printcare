# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Byte codecs: encode/decode counter values at offsets.

All multi-byte encodings are explicit. Guessing endianness is the single most
common source of "the tool wrote garbage" bug reports, so it is never implicit.
"""

from __future__ import annotations

import struct

from prnreset.core.models import ValueEncoding

__all__ = [
    "apply_masked",
    "decode_value",
    "encode_value",
    "hexdump",
    "patch_at",
    "read_at",
]


def encode_value(value: int, encoding: ValueEncoding) -> bytes:
    """Encode an integer using the given wire encoding."""
    if encoding is ValueEncoding.UINT8:
        return struct.pack(">B", value & 0xFF)
    if encoding is ValueEncoding.UINT16_LE:
        return struct.pack("<H", value & 0xFFFF)
    if encoding is ValueEncoding.UINT16_BE:
        return struct.pack(">H", value & 0xFFFF)
    if encoding is ValueEncoding.UINT32_LE:
        return struct.pack("<I", value & 0xFFFFFFFF)
    if encoding is ValueEncoding.UINT32_BE:
        return struct.pack(">I", value & 0xFFFFFFFF)
    if encoding is ValueEncoding.INT32_LE:
        return struct.pack("<i", value)
    if encoding is ValueEncoding.ASCII:
        return str(value).encode("ascii", errors="replace")[:8]
    raise ValueError(f"unsupported encoding: {encoding}")


def decode_value(data: bytes, offset: int, encoding: ValueEncoding) -> int | str:
    """Decode a value from ``data`` at ``offset``.

    Raises ``ValueError`` when the buffer is too short, so callers can decide
    whether that means "counter absent" (some models omit fields) or "error".
    """
    sizes = {
        ValueEncoding.UINT8: 1,
        ValueEncoding.UINT16_LE: 2,
        ValueEncoding.UINT16_BE: 2,
        ValueEncoding.UINT32_LE: 4,
        ValueEncoding.UINT32_BE: 4,
        ValueEncoding.INT32_LE: 4,
        ValueEncoding.ASCII: 8,
    }
    width = sizes[encoding]
    if offset < 0:
        raise ValueError(f"negative offset: {offset}")
    chunk = data[offset : offset + width]
    if len(chunk) < width:
        raise ValueError(f"buffer too short at 0x{offset:X}: need {width} bytes, got {len(chunk)}")

    if encoding is ValueEncoding.UINT8:
        return chunk[0]
    if encoding is ValueEncoding.UINT16_LE:
        return struct.unpack("<H", chunk)[0]
    if encoding is ValueEncoding.UINT16_BE:
        return struct.unpack(">H", chunk)[0]
    if encoding is ValueEncoding.UINT32_LE:
        return struct.unpack("<I", chunk)[0]
    if encoding is ValueEncoding.UINT32_BE:
        return struct.unpack(">I", chunk)[0]
    if encoding is ValueEncoding.INT32_LE:
        return struct.unpack("<i", chunk)[0]
    if encoding is ValueEncoding.ASCII:
        return chunk.split(b"\x00", 1)[0].decode("ascii", errors="replace")
    raise ValueError(f"unsupported encoding: {encoding}")


def read_at(data: bytes, offset: int, encoding: ValueEncoding) -> int | str:
    """Alias of :func:`decode_value` kept for readability at call sites."""
    return decode_value(data, offset, encoding)


def patch_at(data: bytes, offset: int, payload: bytes) -> bytes:
    """Return a copy of ``data`` with ``payload`` written at ``offset``."""
    if offset < 0:
        raise ValueError(f"negative offset: {offset}")
    if offset + len(payload) > len(data):
        raise ValueError(
            f"write outside buffer: offset 0x{offset:X} + {len(payload)} bytes "
            f"exceeds {len(data)} bytes"
        )
    out = bytearray(data)
    out[offset : offset + len(payload)] = payload
    return bytes(out)


def apply_masked(
    current: bytes,
    offset: int,
    payload: bytes,
    mask: bytes | None,
) -> bytes:
    """Write ``payload`` into ``current`` honoring a byte mask.

    Some vendors store counters in a packed word where only part of the bits are
    significant (status flags, parity). A masked write preserves the rest.
    """
    if mask is None:
        return patch_at(current, offset, payload)
    if len(mask) != len(payload):
        raise ValueError("mask length must match payload length")
    out = bytearray(current)
    for i, byte in enumerate(payload):
        out[offset + i] = (out[offset + i] & ~mask[i]) | (byte & mask[i])
    return bytes(out)


def hexdump(data: bytes, start: int = 0, width: int = 16, limit: int | None = None) -> str:
    """Classic offset/hex/ascii dump. Used by the diff view and the CLI."""
    lines: list[str] = []
    view = data if limit is None else data[:limit]
    for row in range(0, len(view), width):
        chunk = view[row : row + width]
        hex_part = " ".join(f"{b:02X}" for b in chunk)
        ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{start + row:08X}  {hex_part:<{width * 3}} |{ascii_part}|")
    if limit is not None and len(data) > limit:
        lines.append(f"... ({len(data) - limit} more bytes)")
    return "\n".join(lines)
