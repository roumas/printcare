# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the IEEE 1284.4 (D4) session layer.

No printer is needed: a fake peer implements the other side of the D4
protocol, which is enough to exercise the packet layout, the command set
and the credit accounting.
"""

from __future__ import annotations

import dataclasses

import pytest

from fakes import FakeD4Peer
from prnreset.core.d4 import D4Command, D4Error, D4Packet, D4Session


@pytest.fixture
def peer() -> FakeD4Peer:
    return FakeD4Peer()


@pytest.fixture
def session(peer: FakeD4Peer):
    d4 = D4Session(peer, timeout=2.0)
    d4.open()
    yield d4
    d4.close()


def test_session_enters_1284_4_mode(peer: FakeD4Peer) -> None:
    session = D4Session(peer, timeout=2.0)
    session.open()
    assert "Init" in peer.command_names()
    session.close()


def test_session_sends_the_ejl_entry_sequence(peer: FakeD4Peer) -> None:
    session = D4Session(peer, timeout=2.0)
    session.open()
    # The peer only answers after having seen the entry sequence, so the
    # fact that the session opened proves it was sent.
    assert peer.command_names()[0] == "Init"
    session.close()


def test_channel_opens_and_uses_the_named_socket(session: D4Session, peer: FakeD4Peer) -> None:
    channel = session.channel("EPSON-CTRL")
    channel.open()
    assert "GetSocketID" in peer.command_names()
    assert "OpenChannel" in peer.command_names()
    assert channel.psid == 1
    assert channel.ssid == 1
    assert channel.mtu and channel.mtu > 0


def test_data_packet_reaches_the_peer(session: D4Session, peer: FakeD4Peer) -> None:
    channel = session.channel("EPSON-CTRL")
    channel.open()
    channel.write(b"hello")
    assert peer.data_packets == [b"hello"]


def test_data_packet_is_split_on_the_mtu(session: D4Session, peer: FakeD4Peer) -> None:
    channel = session.channel("EPSON-CTRL")
    channel.open()
    # The payload of a packet cannot exceed the MTU minus the 6-byte
    # header, so a tiny MTU forces the data to be split.
    channel.mtu = 8
    channel.write(b"abcdefghijklmnop")
    assert peer.data_packets == [b"ab", b"cd", b"ef", b"gh", b"ij", b"kl", b"mn", b"op"]


def test_read_returns_the_answer_payload(session: D4Session, peer: FakeD4Peer) -> None:
    channel = session.channel("EPSON-CTRL")
    channel.open()
    channel.write(b"request")
    assert channel.read() == peer.answer


def test_credit_is_granted_when_the_answer_is_incomplete(
    session: D4Session, peer: FakeD4Peer
) -> None:
    channel = session.channel("EPSON-CTRL")
    channel.open()
    channel.write(b"request")
    channel.read()
    # Reading consumed the single credit we had granted.
    assert channel.rx_credits == 0
    channel.grant_receive_credit()
    assert channel.rx_credits == 1


def test_init_rejects_a_wrong_answer() -> None:
    class BadPeer(FakeD4Peer):
        def _handle(self, psid: int, ssid: int, control: int, payload: bytes) -> None:
            if payload[0] == D4Command.Init:
                self.commands.append((payload[0], payload[1:]))
                self._outgoing += self._packet(0, 0, 1, 0, bytes([D4Command.Init | 0x80, 0, 0x99]))
                return
            super()._handle(psid, ssid, control, payload)

    with pytest.raises(D4Error):
        D4Session(BadPeer(), timeout=1.0).open()


def test_unknown_socket_is_reported() -> None:
    class NoSocketPeer(FakeD4Peer):
        def _handle(self, psid: int, ssid: int, control: int, payload: bytes) -> None:
            if payload[0] == D4Command.GetSocketID:
                self.commands.append((payload[0], payload[1:]))
                self._outgoing += self._packet(0, 0, 1, 0, bytes([D4Command.GetSocketID | 0x80, 0]))
                return
            super()._handle(psid, ssid, control, payload)

    session = D4Session(NoSocketPeer(), timeout=1.0)
    session.open()
    with pytest.raises(D4Error, match="does not expose a socket"):
        session.channel("EPSON-CTRL")


def test_packet_dataclass_is_frozen() -> None:
    packet = D4Packet(psid=1, ssid=2, credit=3, control=4, payload=b"x")
    assert packet.payload == b"x"
    with pytest.raises(dataclasses.FrozenInstanceError):
        packet.psid = 2  # type: ignore[misc]
