# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the obfuscation of the Canon readback registers.

The ground truth is the reply the upstream project captured on a real
PIXMA G6020, with the session keyword it had read at that moment.
"""

from __future__ import annotations

import pytest

from prnreset.core.canon_codec import (
    COUNTER_REGISTER,
    DESCRIPTOR_KEYSEL,
    DESCRIPTOR_PLAINTEXT,
    DESCRIPTOR_REGISTER,
    decode_descriptor,
    encode_descriptor,
    is_decodable,
)

#: The session keyword of the captured session.
CAPTURED_KEYWORD = bytes.fromhex("8B12D7")

#: The reply the printer answered with.
CAPTURED_REPLY = bytes.fromhex("1447cd85cc1389541559c5d094801a52c5138a4e")


def test_the_ground_truth_reply_is_decoded() -> None:
    """The codec reproduces a captured reply byte for byte."""
    assert encode_descriptor(DESCRIPTOR_PLAINTEXT, CAPTURED_KEYWORD) == CAPTURED_REPLY


def test_the_ground_truth_reply_is_decoded_back() -> None:
    assert decode_descriptor(CAPTURED_REPLY, CAPTURED_KEYWORD) == DESCRIPTOR_PLAINTEXT


def test_the_codec_is_symmetric() -> None:
    reply = encode_descriptor(DESCRIPTOR_PLAINTEXT, CAPTURED_KEYWORD)
    assert decode_descriptor(reply, CAPTURED_KEYWORD) == DESCRIPTOR_PLAINTEXT


def test_the_descriptor_is_twenty_bytes() -> None:
    assert len(DESCRIPTOR_PLAINTEXT) == 20
    assert len(DESCRIPTOR_KEYSEL) == 20


def test_the_selection_table_covers_every_position() -> None:
    """Each position picks a keyword byte, or carries the plaintext."""
    for selection in DESCRIPTOR_KEYSEL:
        assert selection is None or 0 <= selection < 3


def test_only_the_descriptor_register_is_decodable() -> None:
    assert is_decodable(DESCRIPTOR_REGISTER)
    assert not is_decodable(COUNTER_REGISTER)


def test_a_short_keyword_is_refused() -> None:
    with pytest.raises(ValueError, match="at least 3 bytes"):
        decode_descriptor(CAPTURED_REPLY, b"\x01")
