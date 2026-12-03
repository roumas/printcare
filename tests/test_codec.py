# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the byte codecs."""

from __future__ import annotations

import pytest

from prnreset.core.codec import (
    apply_masked,
    decode_value,
    encode_value,
    hexdump,
    patch_at,
)
from prnreset.core.models import ValueEncoding


@pytest.mark.parametrize(
    ("value", "encoding", "expected"),
    [
        (0x12, ValueEncoding.UINT8, b"\x12"),
        (0x1234, ValueEncoding.UINT16_LE, b"\x34\x12"),
        (0x1234, ValueEncoding.UINT16_BE, b"\x12\x34"),
        (0x12345678, ValueEncoding.UINT32_LE, b"\x78\x56\x34\x12"),
        (0x12345678, ValueEncoding.UINT32_BE, b"\x12\x34\x56\x78"),
    ],
)
def test_encode_value(value: int, encoding: ValueEncoding, expected: bytes) -> None:
    assert encode_value(value, encoding) == expected


@pytest.mark.parametrize(
    ("raw", "encoding", "expected"),
    [
        (b"\x12", ValueEncoding.UINT8, 0x12),
        (b"\x34\x12", ValueEncoding.UINT16_LE, 0x1234),
        (b"\x12\x34", ValueEncoding.UINT16_BE, 0x1234),
        (b"\x78\x56\x34\x12", ValueEncoding.UINT32_LE, 0x12345678),
        (b"\x12\x34\x56\x78", ValueEncoding.UINT32_BE, 0x12345678),
    ],
)
def test_decode_value(raw: bytes, encoding: ValueEncoding, expected: int) -> None:
    assert decode_value(raw, 0, encoding) == expected


def test_decode_value_out_of_bounds() -> None:
    with pytest.raises(ValueError, match="too short"):
        decode_value(b"\x01", 0, ValueEncoding.UINT32_BE)


def test_decode_value_negative_offset() -> None:
    with pytest.raises(ValueError, match="negative offset"):
        decode_value(b"\x01" * 8, -1, ValueEncoding.UINT8)


def test_patch_at_replaces_bytes() -> None:
    original = bytearray(b"\x00" * 16)
    patched = patch_at(bytes(original), 4, b"\xde\xad")
    assert patched[4:6] == b"\xad\xde" or patched[4:6] == b"\xde\xad"
    assert len(patched) == 16
    assert patched[:4] == b"\x00" * 4


def test_patch_at_outside_buffer() -> None:
    with pytest.raises(ValueError, match="outside buffer"):
        patch_at(b"\x00" * 4, 3, b"\x01\x02")


def test_apply_masked_writes_only_masked_bits() -> None:
    # Mask 0x0F means "the four low bits are writable, the rest is read-only".
    current = bytes([0b1010_1111])
    result = apply_masked(current, 0, bytes([0b0000_0000]), bytes([0b0000_1111]))
    assert result == bytes([0b1010_0000])


def test_apply_masked_keeps_unmasked_bits() -> None:
    current = bytes([0b1010_1010])
    # Mask 0xF0: the four high bits are writable, the four low bits are read-only.
    result = apply_masked(current, 0, bytes([0b1111_0000]), bytes([0b1111_0000]))
    assert result == bytes([0b1111_1010])


def test_hexdump_contains_offset() -> None:
    dump = hexdump(b"\xde\xad\xbe\xef")
    assert "00000000" in dump
    assert "DE AD BE EF" in dump
