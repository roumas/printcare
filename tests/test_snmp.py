# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the SNMP client against a local fake agent.

A minimal UDP server is started on localhost to exercise the BER encoding and
decoding without needing a real printer.
"""

from __future__ import annotations

import socket
import threading

import pytest

from prnreset.core.snmp import SnmpClient, SnmpError, bytes_to_oid


class FakeSnmpAgent(threading.Thread):
    """Answers a GET request with a fixed OID/value pair."""

    def __init__(self, oid: str, value: bytes, tag: int = 0x41) -> None:
        super().__init__(daemon=True)
        self.oid = oid
        self.value = value
        self.tag = tag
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

    def _build_response(self, request: bytes) -> bytes:
        from prnreset.core.snmp import (
            _decode_tlv,
            _encode_integer,
            _encode_octet_string,
            _encode_tlv,
            oid_to_bytes,
        )

        # Walk the request to extract the request-id TLV from the PDU.
        _, body, _ = _decode_tlv(request, 0)
        offset = 0
        _, _version, offset = _decode_tlv(body, offset)
        _, _community, offset = _decode_tlv(body, offset)
        _pdu_tag, pdu, offset = _decode_tlv(body, offset)
        rid_tag, rid_value, _ = _decode_tlv(pdu, 0)

        varbind = _encode_tlv(
            0x30,
            _encode_tlv(0x06, oid_to_bytes(self.oid)) + _encode_tlv(self.tag, self.value),
        )
        pdu_out = (
            _encode_tlv(rid_tag, rid_value)
            + _encode_integer(0)
            + _encode_integer(0)
            + _encode_tlv(0x30, varbind)
        )
        body_out = _encode_integer(1) + _encode_octet_string(b"public") + _encode_tlv(0xA2, pdu_out)
        return _encode_tlv(0x30, body_out)

    def stop(self) -> None:
        self._stop.set()
        self.sock.close()


@pytest.fixture
def agent():
    server = FakeSnmpAgent("1.3.6.1.2.1.43.10.2.1.4.1.2.1", (42).to_bytes(4, "big"))
    server.start()
    yield server
    server.stop()


def test_get_counter32(agent: FakeSnmpAgent) -> None:
    client = SnmpClient("127.0.0.1", community="public", port=agent.port, timeout=3.0)
    binding = client.get("1.3.6.1.2.1.43.10.2.1.4.1.2.1")
    assert binding is not None
    assert binding.value == 42
    assert binding.oid == "1.3.6.1.2.1.43.10.2.1.4.1.2.1"


def test_get_string_value(agent: FakeSnmpAgent) -> None:
    agent.tag = 0x04
    agent.value = b"Black toner"
    client = SnmpClient("127.0.0.1", port=agent.port, timeout=3.0)
    binding = client.get("1.3.6.1.2.1.43.10.2.1.4.1.2.1")
    assert binding is not None
    assert binding.value == "Black toner"


def test_unreachable_host_raises() -> None:
    # Port 1 is reserved and closed.
    client = SnmpClient("127.0.0.1", port=1, timeout=0.5)
    with pytest.raises(SnmpError):
        client.get("1.3.6.1.2.1.1.1.0")


def test_bytes_to_oid_roundtrip() -> None:
    assert bytes_to_oid(b"\x2b\x06\x01\x02\x01") == "1.3.6.1.2.1"


def _request_version_field(version: int) -> int:
    """Read the version field of a request built by the client."""
    from prnreset.core.snmp import _decode_tlv

    client = SnmpClient("127.0.0.1", version=version)
    packet = client._build_request(["1.3.6.1.2.1.1.1.0"], 0xA0)
    _, body, _ = _decode_tlv(packet, 0)
    _, raw, _ = _decode_tlv(body, 0)
    return int.from_bytes(raw, "big")


def test_the_version_field_is_the_wire_version() -> None:
    # The version field of an SNMP message is 0 for SNMPv1 and 1 for
    # SNMPv2c. It is not the same number as the ``version`` argument.
    assert _request_version_field(1) == 0
    assert _request_version_field(2) == 1
