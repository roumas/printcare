# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the protocol helpers (PJL, ESC/P, SNMP encoding)."""

from __future__ import annotations

import pytest

from prnreset.core.escp import parse_command, parse_hex
from prnreset.core.pjl import UJL_END, build_command, info_id, parse_device_id
from prnreset.core.snmp import SnmpError, bytes_to_oid, oid_to_bytes


def test_pjl_command_structure() -> None:
    command = build_command("INFO ID")
    assert command.startswith(b"@PJL INFO ID\r\n")
    assert command.endswith(UJL_END)


def test_info_id_command() -> None:
    assert info_id() == b"@PJL INFO ID\r\n" + UJL_END


def test_parse_device_id() -> None:
    payload = (
        b"@PJL INFO ID\r\n"
        b"MFG:HP;MDL:HP LaserJet MFP M428fdw;CMD:PCL,PCLm,PJL,UEL;CLS:PRINTER\r\n" + UJL_END
    )
    identity = parse_device_id(payload)
    assert identity["MFG"] == "HP"
    assert identity["MDL"] == "HP LaserJet MFP M428fdw"
    assert identity["CLS"] == "PRINTER"


def test_parse_device_id_empty() -> None:
    assert parse_device_id(b"garbage") == {}


def test_parse_device_id_lexmark_bare_model() -> None:
    # Lexmark answers with the bare model name in quotes, without the
    # usual key/value pairs.
    payload = b'@PJL INFO ID\r\n"Lexmark CX510de"\r\n\x0c'
    identity = parse_device_id(payload)
    assert identity["MDL"] == "Lexmark CX510de"
    assert identity["MFG"] == "Lexmark"


def test_parse_device_id_ignores_a_quote_outside_info_id() -> None:
    assert parse_device_id(b'@PJL INFO STATUS\r\n"not a model"\r\n') == {}


def test_parse_hex_variants() -> None:
    assert parse_hex("1b 40") == b"\x1b\x40"
    assert parse_hex("1b40") == b"\x1b\x40"
    assert parse_hex("0x1b 0x40") == b"\x1b\x40"


def test_parse_hex_invalid() -> None:
    with pytest.raises(ValueError):
        parse_hex("zz")


def test_parse_command_escapes() -> None:
    assert parse_command("\\x1b@") == b"\x1b@"
    assert parse_command("HEX:1b 40") == b"\x1b\x40"
    assert parse_command("plain") == b"plain"


def test_oid_roundtrip() -> None:
    oid = "1.3.6.1.2.1.43.10.2.1.4.1.2.1"
    assert bytes_to_oid(oid_to_bytes(oid)) == oid


def test_oid_prefix_two() -> None:
    assert bytes_to_oid(oid_to_bytes("2.5.4.3")) == "2.5.4.3"


def test_oid_invalid() -> None:
    with pytest.raises(SnmpError):
        oid_to_bytes("1")


def test_oid_invalid_prefix() -> None:
    with pytest.raises(SnmpError):
        oid_to_bytes("3.1.1")
