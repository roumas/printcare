# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the Epson ``@BDC ST2`` status decoder."""

from __future__ import annotations

import pytest

from prnreset.core.epson_status import ST2_MARKER, parse_st2, parse_version


def _field(field_type: int, value: bytes) -> bytes:
    return bytes([field_type, len(value)]) + value


def _st2(*fields: bytes) -> bytes:
    body = b"".join(fields)
    return b"\x00" + ST2_MARKER + len(body).to_bytes(2, "little") + body


def test_parses_the_state_inks_and_serial() -> None:
    payload = _st2(
        _field(0x01, b"\x04"),  # idle
        _field(0x02, b"\x10"),  # waste-ink overflow
        _field(0x04, b"\x11"),  # ink low
        _field(
            0x0F,
            bytes([3])
            + bytes([0x01, 0x00, 84])
            + bytes([0x0B, 0x00, 78])
            + bytes([0x03, 0x00, 7])
            + bytes([0x05, 0x00, 20])
            + bytes([0x04, 0x00, 9]),
        ),
        _field(0x1F, b"2013060543"),
    )

    status = parse_st2(payload)

    assert status.status_code == 0x04
    assert status.status_name == "idle"
    assert status.ready is True
    assert status.error_code == 0x10
    assert status.error_name == "waste_ink_overflow"
    assert status.warning_codes == (0x11,)
    assert status.warning_names == ("ink_low_magenta",)
    assert status.serial == "2013060543"
    assert [ink.name for ink in status.inks] == [
        "black",
        "matte_black",
        "cyan",
        "yellow",
        "magenta",
    ]
    assert [ink.percent for ink in status.inks] == [84, 78, 7, 20, 9]
    assert status.fields[0x01] == b"\x04"


def test_ignores_unknown_fields_but_keeps_them() -> None:
    payload = _st2(_field(0x01, b"\x04"), _field(0x7E, b"\xaa\xbb"))
    status = parse_st2(payload)
    assert status.fields[0x7E] == b"\xaa\xbb"
    assert status.inks == ()


def test_rejects_a_payload_that_is_not_st2() -> None:
    with pytest.raises(ValueError, match="not an ST2"):
        parse_st2(b"@PJL INFO ID\r\n")


def test_rejects_a_truncated_block() -> None:
    payload = b"\x00" + ST2_MARKER + b"\x10\x00\x01"
    with pytest.raises(ValueError, match="truncated"):
        parse_st2(payload)


def test_parses_a_firmware_version_with_its_date() -> None:
    assert parse_version(b"\x00vi:00:RF11I5;\x0c") == "RF11I5 (2018-05-11)"


def test_refuses_a_non_conforming_version_answer() -> None:
    assert parse_version(b"@BDC PS\r\n:NA;\r\n") is None
