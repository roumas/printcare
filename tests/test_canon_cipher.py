# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the obfuscation of the Canon maintenance commands.

The vectors come from the frames the upstream project published for a real
PIXMA G6020. They are the ground truth of this implementation: the cipher
tables are imported from the *catalogue*, the frames come from the *wire*,
so the two sources have to agree byte for byte.
"""

from __future__ import annotations

import pytest

from prnreset.core.canon_cipher import (
    CanonCipher,
    bind_keyword,
    envelope3,
    functor2_transform,
    lcg16,
    parse_hex_bytes,
)
from prnreset.core.canon_db import database

#: The keyword the catalogue carries as the template default.
TEMPLATE_KEYWORD = bytes.fromhex("4DB6AB00")

#: The keyword a live session handed out on the reference printer.
LIVE_KEYWORD = bytes.fromhex("E47C5A00")

#: (application frame, device keyword, expected wire frame)
VECTORS = [
    (
        "set_session",
        "81000003",
        TEMPLATE_KEYWORD,
        "8100009a4dc75bdb671ae91a005edf77db9b8f187c71b5",
    ),
    (
        "set_command selector",
        "85000010077c",
        TEMPLATE_KEYWORD,
        "8500009a4dc75bdb671ae974135edf77dbb166187c7157",
    ),
    (
        "set_command clear",
        "8500000d0000",
        TEMPLATE_KEYWORD,
        "8500009a4dc75b7af11ae9740e5edf77db9b1b187c71b5",
    ),
    (
        "set_command selector",
        "85000010077c",
        LIVE_KEYWORD,
        "850000dbbb006759a1b01f842fd583044a3ac351d2b1ef",
    ),
    (
        "set_command clear",
        "8500000d0000",
        LIVE_KEYWORD,
        "8500004dbb006759a1b01f842fd58319a83a627bafb1ef",
    ),
    (
        "set_command selector",
        "85000010077c",
        bytes.fromhex("11223344"),
        "850000707eaa7abf897cbed1947c7ce1f1a808f87684a1",
    ),
    (
        "set_command clear",
        "8500000d0000",
        bytes.fromhex("11223344"),
        "850000707eaa7a1e1f7cbed1897c7ce1f18275f8768443",
    ),
]


@pytest.fixture(scope="module")
def method():
    found = database().method(3)
    assert found is not None, "the catalogue carries the method 3"
    return found


# --------------------------------------------------------------- the tables


def test_the_catalogue_carries_the_cipher_methods() -> None:
    db = database()
    assert sorted(db.methods) == [1, 2, 3]


def test_the_method_3_carries_its_function_table(method) -> None:
    """The functor-3 method needs the table of its function blocks."""
    assert len(method.functions) == 67
    block = method.functions[0x10]
    assert block.special == bytes.fromhex("01DD")
    assert block.indexes == (0x09, 0x05)


def test_the_method_3_is_the_encryption_3_transform(method) -> None:
    assert method.is_encryption_3
    assert method.handler == 3
    assert method.functor == 3


def test_the_envelope_bytes_are_constant() -> None:
    """They come from an MSVC rand() with a fixed seed, on every platform."""
    assert lcg16().hex() == "e93f0da196953104492d9e6183cf096f"
    assert lcg16() == lcg16()


def test_the_hex_specification_is_parsed() -> None:
    assert parse_hex_bytes("0x4D 0x49 0x53 0x00") == bytes.fromhex("4D495300")
    assert parse_hex_bytes("") == b""


# ------------------------------------------------------------ the binding


def test_the_template_keyword_binds_to_the_documented_word(method) -> None:
    assert bind_keyword(method, TEMPLATE_KEYWORD) == bytes.fromhex("00FF00F8")


def test_the_live_keyword_binds_to_the_documented_word(method) -> None:
    assert bind_keyword(method, LIVE_KEYWORD) == bytes.fromhex("0035A909")


def test_the_keyword_must_hold_four_bytes(method) -> None:
    with pytest.raises(ValueError, match="4 bytes"):
        bind_keyword(method, b"\x01\x02")


def test_every_session_binds_differently(method) -> None:
    """A frame captured on one session is worthless on the next."""
    first = bind_keyword(method, bytes.fromhex("E47C5A00"))
    second = bind_keyword(method, bytes.fromhex("8B12D700"))
    assert first != second


# ----------------------------------------------------------- the transform


def test_the_envelope_is_twenty_bytes(method) -> None:
    envelope = envelope3(method, bytes.fromhex("85000010077c"))
    assert len(envelope) == 20
    assert envelope[:4] == bytes.fromhex("00120110")


def test_the_transform_is_its_own_inverse(method) -> None:
    keyword = bind_keyword(method, LIVE_KEYWORD)
    envelope = envelope3(method, bytes.fromhex("85000010077c"))
    ciphered = functor2_transform(method, envelope, seed_source=keyword, send=True)
    plain = functor2_transform(method, ciphered, seed_source=keyword, send=False)
    assert plain == envelope
    assert ciphered != envelope


def test_the_cipher_deciphers_its_own_payload(method) -> None:
    cipher = CanonCipher(method, LIVE_KEYWORD)
    frame = bytes.fromhex("85000010077c")
    envelope = envelope3(method, frame)
    assert cipher.decipher(cipher.encipher(frame)) == envelope


def test_a_method_without_the_encryption_3_transform_is_refused() -> None:
    """The older methods are not reverse engineered: say so, do not guess."""
    from prnreset.core.canon_cipher import CanonMethod

    old = CanonMethod(
        handler=1,
        functor=2,
        keyword_codes=bytes.fromhex("4D495300"),
        keyword_index=bytes.fromhex("03010002"),
        keyword_value=TEMPLATE_KEYWORD,
    )
    with pytest.raises(ValueError, match="not reverse engineered"):
        CanonCipher(old)


# -------------------------------------------------------- the ground truth


@pytest.mark.parametrize(
    ("description", "frame", "keyword", "expected"),
    VECTORS,
    ids=[vector[0] + " / " + vector[2].hex() for vector in VECTORS],
)
def test_the_frames_are_reproduced_byte_for_byte(
    method,
    description: str,
    frame: str,
    keyword: bytes,
    expected: str,
) -> None:
    cipher = CanonCipher(method, keyword)
    assert cipher.frame(bytes.fromhex(frame)).hex() == expected


def test_the_cipher_rebinds_on_the_live_keyword(method) -> None:
    """The session opens with the template keyword, the commands use the live one."""
    cipher = CanonCipher(method, TEMPLATE_KEYWORD)
    assert cipher.bound_keyword == bytes.fromhex("00FF00F8")

    cipher.bind(LIVE_KEYWORD)
    assert cipher.bound_keyword == bytes.fromhex("0035A909")
    assert cipher.frame(bytes.fromhex("8500000d0000")).hex() == (
        "8500004dbb006759a1b01f842fd58319a83a627bafb1ef"
    )
