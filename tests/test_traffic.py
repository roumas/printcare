# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Every printer's traffic reaches the developer console, not only the simulator's."""

from __future__ import annotations

import pytest

from prnreset.core.traffic import RecordingTransport, clear_traffic, traffic
from prnreset.core.transport import Transport, TransportInfo


class _EchoPrinter(Transport):
    """A real-looking transport: write then read, plus its own extras."""

    supports_pjl = False

    def __init__(self) -> None:
        self.info = TransportInfo(kind="usbprint", identifier="X", description="Echo")
        self._pending = b""
        self.client = "snmp-client"

    def open(self) -> None:
        return

    def close(self) -> None:
        return

    def write(self, data: bytes) -> int:
        self._pending = b"OK:" + data
        return len(data)

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        answer, self._pending = self._pending, b""
        return answer

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        self.write(data)
        return self.read()

    def model_name(self) -> str:
        return "ET-4750"


@pytest.fixture(autouse=True)
def empty_journal():
    clear_traffic()
    yield
    clear_traffic()


def test_a_write_and_its_answer_make_one_entry() -> None:
    transport = RecordingTransport(_EchoPrinter(), "Epson ET-4750")
    transport.write(b"st\x01\x00\x01")
    assert transport.read() == b"OK:st\x01\x00\x01"

    (entry,) = traffic()
    assert entry.printer == "Epson ET-4750"
    assert entry.command == "st"
    assert entry.received == b"OK:st\x01\x00\x01"


def test_exchange_is_recorded_and_the_wrapper_is_transparent() -> None:
    inner = _EchoPrinter()
    transport = RecordingTransport(inner)
    assert transport.exchange(b"vi\x01\x00\x00") == b"OK:vi\x01\x00\x00"
    assert [e.command for e in traffic()] == ["vi"]
    assert transport.info is inner.info
    assert transport.supports_pjl is False
    assert transport.model_name() == "ET-4750"
    assert transport.client == "snmp-client"
