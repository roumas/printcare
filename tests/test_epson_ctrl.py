# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the EPSON-CTRL protocol codec.

The expected values in this file are taken from the published self-test of
the upstream ``epson-waste-reset`` project (commit
``e1d0f2ef020031bac19102f3d8817e891e3088b0``), so a regression in the codec
cannot silently diverge from the implementations the community validated on
real hardware.
"""

from __future__ import annotations

import pytest

from prnreset.core.epson_ctrl import (
    CMD_EEPROM,
    EPSON_CTRL_OID_PREFIX,
    EpsonCtrlError,
    build_frame,
    encode_write_key,
    frame_to_oid,
    parse_eeprom_answer,
    parse_status_answer,
    read_payload,
    write_acknowledged,
    write_payload,
)

L3151_READ_KEY = bytes([151, 7])
L3151_WRITE_KEY = b"Maribaya"


def test_read_frame_matches_upstream_vector() -> None:
    frame = build_frame(CMD_EEPROM, read_payload(L3151_READ_KEY, 47))
    assert frame_to_oid(frame) == EPSON_CTRL_OID_PREFIX + ".124.124.7.0.151.7.65.190.160.47.0"


def test_write_frame_matches_upstream_vector() -> None:
    frame = build_frame(CMD_EEPROM, write_payload(L3151_READ_KEY, L3151_WRITE_KEY, 47, 0))
    assert (
        frame_to_oid(frame)
        == EPSON_CTRL_OID_PREFIX + ".124.124.16.0.151.7.66.189.33.47.0.0.78.98.115.106.99.98.122.98"
    )


def test_high_address_is_split_into_two_bytes() -> None:
    frame = build_frame(CMD_EEPROM, read_payload(L3151_READ_KEY, 258))
    assert frame_to_oid(frame) == EPSON_CTRL_OID_PREFIX + ".124.124.7.0.151.7.65.190.160.2.1"


def test_frame_layout_is_command_length_payload() -> None:
    frame = build_frame(b"st", b"\x01\x02")
    assert frame == b"st\x02\x00\x01\x02"


def test_frame_rejects_wrong_command_length() -> None:
    with pytest.raises(ValueError, match="two bytes"):
        build_frame(b"stt")


def test_frame_rejects_oversized_payload() -> None:
    with pytest.raises(ValueError, match="too long"):
        build_frame(b"st", b"\x00" * 0x10000)


def test_write_key_is_incremented() -> None:
    assert encode_write_key(b"Maribaya") == bytes([78, 98, 115, 106, 99, 98, 122, 98])


def test_write_key_keeps_nul_padding() -> None:
    assert encode_write_key(b"Ab\x00") == bytes([66, 99, 0])


def test_write_key_wraps_around() -> None:
    assert encode_write_key(b"\xff") == bytes([0])


def test_write_payload_length() -> None:
    payload = write_payload(L3151_READ_KEY, L3151_WRITE_KEY, 47, 0)
    assert len(payload) == 16
    assert payload[:8] == bytes([151, 7, 0x42, 0xBD, 0x21, 47, 0, 0])


def test_read_payload_length() -> None:
    payload = read_payload(L3151_READ_KEY, 47)
    assert len(payload) == 7
    assert payload == bytes([151, 7, 0x41, 0xBE, 0xA0, 47, 0])


def test_write_payload_rejects_out_of_range_value() -> None:
    with pytest.raises(ValueError, match="value out of range"):
        write_payload(L3151_READ_KEY, L3151_WRITE_KEY, 47, 256)


def test_read_payload_rejects_bad_key() -> None:
    with pytest.raises(ValueError, match="read key"):
        read_payload(b"\x00", 47)


def test_parse_eeprom_answer() -> None:
    answer = b"\x00@BDC PS\r\nEE:002F00;\r\n\x0c"
    assert parse_eeprom_answer(answer) == (0x2F, 0x00)


def test_parse_eeprom_answer_with_value() -> None:
    assert parse_eeprom_answer(b"@BDC PS\r\nEE:00305E;\r\n") == (0x30, 0x5E)


def test_parse_eeprom_answer_refused() -> None:
    with pytest.raises(EpsonCtrlError, match="refused"):
        parse_eeprom_answer(b"@BDC PS\r\n:NA;\r\n")


def test_parse_eeprom_answer_unexpected() -> None:
    with pytest.raises(EpsonCtrlError, match="no EEPROM payload"):
        parse_eeprom_answer(b"garbage")


def test_write_acknowledged() -> None:
    assert write_acknowledged(b"@BDC PS\r\n:OK;\r\n")
    assert not write_acknowledged(b"@BDC PS\r\n:NA;\r\n")


def test_parse_status_answer_strips_framing() -> None:
    answer = b"\x00@BDC ST2\r\nsome status\r\n"
    assert parse_status_answer(answer).startswith("@BDC ST2")


def test_oid_arcs_stay_within_byte_range() -> None:
    """A value above 127 must still produce a legal OID."""
    frame = build_frame(CMD_EEPROM, write_payload(L3151_READ_KEY, L3151_WRITE_KEY, 47, 200))
    arcs = frame_to_oid(frame).split(".")[len(EPSON_CTRL_OID_PREFIX.split(".")) :]
    assert "200" in arcs
