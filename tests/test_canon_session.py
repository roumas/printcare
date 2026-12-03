# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the Canon maintenance session.

The session is driven against a recording fake, so the tests check the
exact transfers that would go on the wire — which is the part that is easy
to get wrong and impossible to notice without hardware.
"""

from __future__ import annotations

import pytest

from prnreset.core.canon_cipher import CanonCipher
from prnreset.core.canon_codec import COUNTER_REGISTER, DESCRIPTOR_PLAINTEXT
from prnreset.core.canon_db import database
from prnreset.core.canon_session import CanonSession, CanonWriteRefused
from prnreset.core.transport import ProtocolError


class FakeControl:
    """A vendor control endpoint that records what it is given."""

    def __init__(self, replies: dict[bytes, bytes] | None = None) -> None:
        self.replies = replies or {}
        self.sent: list[bytes] = []
        self.reads: list[tuple[bytes, int]] = []

    def vendor_set(self, data: bytes) -> bytes:
        self.sent.append(data)
        return b""

    def vendor_get(self, header: bytes, length: int) -> bytes:
        self.reads.append((header, length))
        return self.replies.get(header, b"")


@pytest.fixture(scope="module")
def method():
    found = database().method(3)
    assert found is not None
    return found


@pytest.fixture
def control() -> FakeControl:
    return FakeControl()


@pytest.fixture
def keyword_reply() -> bytes:
    """The three bytes a live session answered with."""
    return bytes.fromhex("E47C5A")


def _session(control: FakeControl, method) -> CanonSession:
    return CanonSession(control, CanonCipher(method))


# ------------------------------------------------------------ the handshake


def test_the_session_opens_with_one_enciphered_frame(control: FakeControl, method) -> None:
    session = _session(control, method)
    session.open()

    assert len(control.sent) == 1
    frame = control.sent[0]
    assert len(frame) == 23
    assert frame[:3] == bytes.fromhex("810000")
    assert frame.hex() == "8100009a4dc75bdb671ae91a005edf77db9b8f187c71b5"


def test_the_keyword_is_read_with_a_bare_header(control: FakeControl, method) -> None:
    control.replies[bytes.fromhex("820000")] = bytes.fromhex("E47C5A")
    session = _session(control, method)
    session.open()
    session.read_keyword()

    assert control.reads[0][0] == bytes.fromhex("820000")


def test_the_keyword_is_right_padded_to_the_seed_width(
    control: FakeControl,
    method,
) -> None:
    """The printer answers with three bytes; the transform takes four."""
    control.replies[bytes.fromhex("820000")] = bytes.fromhex("E47C5A")
    session = _session(control, method)
    session.open()

    assert session.read_keyword() == bytes.fromhex("E47C5A00")


def test_reading_the_keyword_rebinds_the_cipher(control: FakeControl, method) -> None:
    control.replies[bytes.fromhex("820000")] = bytes.fromhex("E47C5A")
    session = _session(control, method)
    session.open()
    session.read_keyword()

    assert session.cipher is not None
    assert session.cipher.bound_keyword == bytes.fromhex("0035A909")


def test_an_empty_keyword_means_the_session_never_opened(
    control: FakeControl,
    method,
) -> None:
    session = _session(control, method)
    session.open()

    with pytest.raises(ProtocolError, match="session was never opened"):
        session.read_keyword()


def test_a_short_keyword_is_refused(control: FakeControl, method) -> None:
    control.replies[bytes.fromhex("820000")] = b"\x01"
    session = _session(control, method)
    session.open()

    with pytest.raises(ProtocolError, match="session was never opened"):
        session.read_keyword()


# ---------------------------------------------------------------- the reads


def test_the_descriptor_is_read_with_a_bare_header(control: FakeControl, method) -> None:
    session = _session(control, method)
    session.read_register(0x84)

    assert control.reads[0][0] == bytes.fromhex("840000")


def test_the_descriptor_is_decoded(control: FakeControl, method) -> None:
    from prnreset.core.canon_codec import encode_descriptor

    control.replies[bytes.fromhex("820000")] = bytes.fromhex("E47C5A")
    control.replies[bytes.fromhex("840000")] = encode_descriptor(
        DESCRIPTOR_PLAINTEXT,
        bytes.fromhex("E47C5A"),
    )
    session = _session(control, method)
    session.open()
    session.read_keyword()

    descriptor = session.read_descriptor()
    assert descriptor.decoded == DESCRIPTOR_PLAINTEXT
    assert descriptor.matches_known is True


def test_a_descriptor_that_does_not_match_is_reported(
    control: FakeControl,
    method,
) -> None:
    """A mismatch tells the operator the codec is not the one of this model."""
    control.replies[bytes.fromhex("820000")] = bytes.fromhex("E47C5A")
    control.replies[bytes.fromhex("840000")] = bytes(20)
    session = _session(control, method)
    session.open()
    session.read_keyword()

    descriptor = session.read_descriptor()
    assert descriptor.matches_known is False


def test_the_counter_register_can_be_captured_but_not_decoded(
    control: FakeControl,
    method,
) -> None:
    control.replies[bytes.fromhex("820000")] = bytes.fromhex("E47C5A")
    control.replies[bytes.fromhex(f"{COUNTER_REGISTER:02x}0000")] = bytes(range(20))
    session = _session(control, method)
    session.open()
    session.read_keyword()

    raw = session.read_counter_raw()
    assert raw == bytes(range(20))

    with pytest.raises(ProtocolError, match="codec of the register"):
        session.decode_register(COUNTER_REGISTER, raw)


def test_decoding_before_the_keyword_is_refused(control: FakeControl, method) -> None:
    session = _session(control, method)
    with pytest.raises(ProtocolError, match="keyword has not been read"):
        session.decode_register(0x84, bytes(20))


# ---------------------------------------------------------------- the probe


def test_the_probe_reads_everything(control: FakeControl, method) -> None:
    from prnreset.core.canon_codec import encode_descriptor

    control.replies[bytes.fromhex("820000")] = bytes.fromhex("E47C5A")
    control.replies[bytes.fromhex("840000")] = encode_descriptor(
        DESCRIPTOR_PLAINTEXT,
        bytes.fromhex("E47C5A"),
    )
    control.replies[bytes.fromhex("8A0000")] = b"1.070"
    session = _session(control, method)

    probe = session.probe()

    assert probe.keyword == bytes.fromhex("E47C5A00")
    assert probe.bound_keyword == bytes.fromhex("0035A909")
    assert probe.version == b"1.070"
    assert probe.descriptor is not None
    assert probe.descriptor.matches_known is True
    assert probe.counter_raw == b""

    headers = [header for header, _ in control.reads]
    assert headers == [
        bytes.fromhex("820000"),
        bytes.fromhex("840000"),
        bytes.fromhex("8A0000"),
        bytes.fromhex(f"{COUNTER_REGISTER:02x}0000"),
    ]


# ------------------------------------------------------------- the refusal


def test_the_write_path_refuses(control: FakeControl, method) -> None:
    """The refusal is explicit, not an omission."""
    session = _session(control, method)
    with pytest.raises(CanonWriteRefused, match="not implemented"):
        session.set_command(bytes.fromhex("0D0000"))


def test_the_refusal_writes_nothing(control: FakeControl, method) -> None:
    session = _session(control, method)
    with pytest.raises(CanonWriteRefused):
        session.set_command(bytes.fromhex("0D0000"))

    assert control.sent == []
    assert control.reads == []
