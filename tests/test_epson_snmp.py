# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the EPSON-CTRL channel over SNMP.

A fake SNMP agent stands in for the printer: it answers the model-name OID
and the vendor OID that carries the encoded command frame.
"""

from __future__ import annotations

import socket
import threading

import pytest

from prnreset.core.epson_ctrl import (
    CMD_EEPROM,
    EPSON_CTRL_OID_PREFIX,
    MODEL_NAME_OID,
    build_frame,
    read_payload,
)
from prnreset.core.epson_snmp import EpsonCtrlSnmpTransport
from prnreset.core.snmp import (
    _decode_tlv,
    _encode_integer,
    _encode_octet_string,
    _encode_tlv,
    bytes_to_oid,
    oid_to_bytes,
)
from prnreset.core.transport import ProtocolError

L3151_READ_KEY = bytes([151, 7])
ANSWER = b"\x00@BDC PS\r\nEE:002F00;\r\n\x0c"
MODEL = "EPSON L3150 Series"


class FakeEpsonAgent(threading.Thread):
    """Answers the EPSON-CTRL and model-name OIDs."""

    def __init__(self, answer: bytes = ANSWER, model: str = MODEL) -> None:
        super().__init__(daemon=True)
        self.answer = answer
        self.model = model
        self.received_oids: list[str] = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(5.0)
        self.port = self.sock.getsockname()[1]
        self._stop = threading.Event()

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(65535)
            except TimeoutError:
                continue
            except OSError:
                break
            try:
                response = self._build_response(data)
            except Exception:
                continue
            if response:
                self.sock.sendto(response, addr)

    def _value_for(self, oid: str) -> tuple[int, bytes]:
        if oid == MODEL_NAME_OID:
            return 0x04, self.model.encode("latin-1")
        if oid.startswith(EPSON_CTRL_OID_PREFIX + "."):
            return 0x04, self.answer
        return 0x80, b""  # noSuchObject

    def _build_response(self, request: bytes) -> bytes:
        _, body, _ = _decode_tlv(request, 0)
        offset = 0
        _, _, offset = _decode_tlv(body, offset)  # version
        _, _, offset = _decode_tlv(body, offset)  # community
        _, pdu, _ = _decode_tlv(body, offset)

        poff = 0
        rid_tag, rid_value, poff = _decode_tlv(pdu, poff)
        _, _, poff = _decode_tlv(pdu, poff)  # error-status
        _, _, poff = _decode_tlv(pdu, poff)  # error-index
        _, varbind_list, _ = _decode_tlv(pdu, poff)
        _, varbind, _ = _decode_tlv(varbind_list, 0)

        voff = 0
        _, oid_bytes, voff = _decode_tlv(varbind, voff)
        oid = bytes_to_oid(oid_bytes)
        self.received_oids.append(oid)

        tag, value = self._value_for(oid)
        out_varbind = _encode_tlv(
            0x30,
            _encode_tlv(0x06, oid_to_bytes(oid)) + _encode_tlv(tag, value),
        )
        out_pdu = (
            _encode_tlv(rid_tag, rid_value)
            + _encode_integer(0)
            + _encode_integer(0)
            + _encode_tlv(0x30, out_varbind)
        )
        out_body = _encode_integer(1) + _encode_octet_string(b"public") + _encode_tlv(0xA2, out_pdu)
        return _encode_tlv(0x30, out_body)

    def stop(self) -> None:
        self._stop.set()
        self.sock.close()


@pytest.fixture
def agent():
    server = FakeEpsonAgent()
    server.start()
    yield server
    server.stop()


def test_model_name_is_read_over_snmp(agent: FakeEpsonAgent) -> None:
    transport = EpsonCtrlSnmpTransport("127.0.0.1", port=agent.port, timeout=3.0)
    assert transport.model_name() == MODEL


def test_exchange_sends_the_frame_as_an_oid(agent: FakeEpsonAgent) -> None:
    transport = EpsonCtrlSnmpTransport("127.0.0.1", port=agent.port, timeout=3.0)
    frame = build_frame(CMD_EEPROM, read_payload(L3151_READ_KEY, 47))
    answer = transport.exchange(frame)
    assert answer == ANSWER
    assert agent.received_oids == [EPSON_CTRL_OID_PREFIX + ".124.124.7.0.151.7.65.190.160.47.0"]


def test_the_oid_matches_the_upstream_vector(agent: FakeEpsonAgent) -> None:
    """The encoding must stay identical to the reference implementation."""
    transport = EpsonCtrlSnmpTransport("127.0.0.1", port=agent.port, timeout=3.0)
    frame = build_frame(CMD_EEPROM, read_payload(L3151_READ_KEY, 47))
    transport.exchange(frame)
    oid = agent.received_oids[0]
    assert oid == "1.3.6.1.4.1.1248.1.2.2.44.1.1.2.1.124.124.7.0.151.7.65.190.160.47.0"


def test_the_answer_is_not_decoded_as_text(agent: FakeEpsonAgent) -> None:
    """The answer is binary: decoding it as UTF-8 would corrupt it."""
    transport = EpsonCtrlSnmpTransport("127.0.0.1", port=agent.port, timeout=3.0)
    frame = build_frame(CMD_EEPROM, read_payload(L3151_READ_KEY, 47))
    answer = transport.exchange(frame)
    assert answer.startswith(b"\x00")
    assert answer.endswith(b"\x0c")


def test_write_and_read_are_refused() -> None:
    transport = EpsonCtrlSnmpTransport("127.0.0.1")
    with pytest.raises(ProtocolError, match="request/response"):
        transport.write(b"x")
    with pytest.raises(ProtocolError, match="request/response"):
        transport.read()


def test_a_missing_answer_is_reported() -> None:
    class SilentAgent(FakeEpsonAgent):
        def _value_for(self, oid: str) -> tuple[int, bytes]:
            return 0x80, b""

    agent = SilentAgent()
    agent.start()
    try:
        transport = EpsonCtrlSnmpTransport("127.0.0.1", port=agent.port, timeout=2.0)
        with pytest.raises(ProtocolError, match="did not answer"):
            transport.exchange(b"\x7c\x7c\x07\x00")
    finally:
        agent.stop()


def test_probe_reports_a_reachable_printer(agent: FakeEpsonAgent) -> None:
    transport = EpsonCtrlSnmpTransport("127.0.0.1", port=agent.port, timeout=3.0)
    assert transport.probe() is True
