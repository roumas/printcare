# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the EPSON-CTRL channel over USB (IEEE 1284.4)."""

from __future__ import annotations

import pytest

from fakes import FakeD4Peer
from prnreset.core.epson_ctrl import CMD_EEPROM, build_frame, read_payload
from prnreset.core.epson_usb import EPSON_CTRL_SOCKET, EpsonCtrlUsbTransport
from prnreset.core.transport import DeviceNotFound, ProtocolError

L3151_READ_KEY = bytes([151, 7])


@pytest.fixture
def peer() -> FakeD4Peer:
    return FakeD4Peer(answer=b"\x00@BDC PS\r\nEE:002F00;\r\n\x0c")


@pytest.fixture
def transport(peer: FakeD4Peer):
    channel = EpsonCtrlUsbTransport(transport=peer, timeout=2.0)
    channel.open()
    yield channel
    channel.close()


def test_the_socket_name_is_the_epsone_one() -> None:
    assert EPSON_CTRL_SOCKET == "EPSON-CTRL"


def test_open_opens_the_epsone_ctrl_socket(transport: EpsonCtrlUsbTransport, peer) -> None:
    assert "GetSocketID" in peer.command_names()
    assert "OpenChannel" in peer.command_names()


def test_exchange_sends_the_frame_and_returns_the_answer(
    transport: EpsonCtrlUsbTransport, peer: FakeD4Peer
) -> None:
    frame = build_frame(CMD_EEPROM, read_payload(L3151_READ_KEY, 47))
    answer = transport.exchange(frame)
    assert peer.data_packets == [frame]
    assert b"EE:002F00;" in answer


def test_send_frame_raises_when_the_printer_stays_silent() -> None:
    class SilentPeer(FakeD4Peer):
        def _handle(self, psid: int, ssid: int, control: int, payload: bytes) -> None:
            if control == 2:
                self.data_packets.append(payload)
                return
            super()._handle(psid, ssid, control, payload)

    channel = EpsonCtrlUsbTransport(transport=SilentPeer(), timeout=1.0)
    channel.open()
    try:
        with pytest.raises(ProtocolError, match="did not answer"):
            channel.send_frame(b"\x7c\x7c\x07\x00")
    finally:
        channel.close()


def test_write_and_read_are_refused_before_open() -> None:
    channel = EpsonCtrlUsbTransport()
    with pytest.raises(DeviceNotFound):
        channel.write(b"x")
    with pytest.raises(DeviceNotFound):
        channel.read()


def test_model_name_is_read_from_the_1284_identification(transport: EpsonCtrlUsbTransport) -> None:
    assert transport.model_name() == "L3150"


def test_model_name_strips_the_manufacturer_prefix() -> None:
    peer = FakeD4Peer(identity="MFG:EPSON;MDL:EPSON L3150 Series;CLS:PRINTER;")
    channel = EpsonCtrlUsbTransport(transport=peer, timeout=1.0)
    channel.open()
    try:
        assert channel.model_name() == "L3150 Series"
    finally:
        channel.close()
