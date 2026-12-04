# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""A simulated Epson printer, for the developer mode.

It speaks the same EPSON-CTRL protocol as a real Epson inkjet: EEPROM reads
and writes guarded by the model's keys (``||``), the ``@BDC ST2`` status
block with ink levels (``st``), and the firmware version (``vi``). The whole
path of the application — detection, counters, backup, reset, restore,
ink levels — can therefore be tried without hardware.

Its memory lives in this process only: a reset "written" to the simulated
printer changes nothing outside the application, and starting again brings
the counters back to their initial values. Every exchange is kept in a
journal that the developer page shows, frame by frame.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

from prnreset.core.discovery import DiscoveredDevice
from prnreset.core.epson_ctrl import encode_write_key
from prnreset.core.epson_db import database
from prnreset.core.epson_status import ST2_MARKER
from prnreset.core.transport import Transport, TransportInfo

__all__ = [
    "SIMULATOR_KIND",
    "SimulatedEpsonPrinter",
    "TrafficEntry",
    "reset_simulated_memory",
    "simulated_device",
    "traffic",
]

SIMULATOR_KIND = "simulator"
DEFAULT_MODEL = "ET-2750"

#: A waste counter near its limit (87 % on the main pad, 42 % borderless),
#: so a reset has something to show.
INITIAL_CELLS: dict[int, int] = {47: 0x00, 48: 0x16, 49: 0x25, 50: 0xAD, 51: 0x02}
#: Ink levels in percent: black, cyan, magenta, yellow.
INK_LEVELS: tuple[tuple[int, int], ...] = ((0x01, 64), (0x03, 38), (0x04, 81), (0x05, 12))
SERIAL = "SIM0000001"
#: ``vi`` answer: revision XF15, dated 2026-06-15.
FIRMWARE = b"vi:00:XF15Q6;"

#: The memory of each simulated model, kept while the application runs.
_MEMORY: dict[str, dict[int, int]] = {}


@dataclass(frozen=True)
class TrafficEntry:
    """One frame sent to the simulated printer, and its answer."""

    when: float
    model: str
    sent: bytes
    received: bytes

    @property
    def command(self) -> str:
        return self.sent[:2].decode("latin-1", errors="replace")


#: The last exchanges with any simulated printer, newest last.
_TRAFFIC: deque[TrafficEntry] = deque(maxlen=500)


def traffic() -> list[TrafficEntry]:
    return list(_TRAFFIC)


def reset_simulated_memory() -> None:
    """Back to the initial counters, and an empty journal."""
    _MEMORY.clear()
    _TRAFFIC.clear()


def simulated_device(model: str = DEFAULT_MODEL) -> DiscoveredDevice:
    """The detection entry of a simulated printer."""
    return DiscoveredDevice(
        kind=SIMULATOR_KIND,
        identifier=model,
        description=f"Imprimante simulée — Epson {model}",
        manufacturer="EPSON",
        product=model,
        serial=SERIAL,
        manifest_id="epson.et-2750" if model == DEFAULT_MODEL else "",
        confidence=1.0,
    )


class SimulatedEpsonPrinter(Transport):
    """An Epson inkjet that exists only in memory."""

    supports_pjl = False

    def __init__(self, model: str = DEFAULT_MODEL) -> None:
        profile = database().resolve(model)
        if profile is None:
            raise ValueError(f"the Epson database does not know the model {model!r}")
        self.model = model
        self.read_key = profile.read_key
        self.write_key = profile.write_key
        self.cells = _MEMORY.setdefault(model, dict(INITIAL_CELLS))
        self._answer = b""
        self.info = TransportInfo(
            kind=SIMULATOR_KIND, identifier=model, description=f"Simulated Epson {model}"
        )

    # ------------------------------------------------------------ transport

    def open(self) -> None:
        return

    def close(self) -> None:
        return

    def write(self, data: bytes) -> int:
        self._answer = self._handle(data)
        _TRAFFIC.append(TrafficEntry(time.time(), self.model, bytes(data), self._answer))
        return len(data)

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        answer, self._answer = self._answer, b""
        return answer[:size]

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        self.write(data)
        return self.read()

    def model_name(self) -> str:
        return self.model

    # ------------------------------------------------------------- protocol

    def _handle(self, data: bytes) -> bytes:
        if len(data) < 4:
            return b""
        command = data[:2]
        length = int.from_bytes(data[2:4], "little")
        payload = data[4 : 4 + length]
        if command == b"||":
            return self._eeprom(payload)
        if command == b"st":
            return self._status()
        if command == b"vi":
            return b"@BDC PS\r\n" + FIRMWARE + b"\r\n"
        return b"@BDC PS\r\n:NA;\r\n"

    def _eeprom(self, payload: bytes) -> bytes:
        refused = b"@BDC PS\r\n:NA;\r\n"
        if len(payload) < 7 or payload[0:2] != self.read_key:
            return refused
        operation = payload[2]
        address = payload[5] | (payload[6] << 8)
        if operation == 0x41:  # read
            value = self.cells.get(address, 0)
            return f"@BDC PS\r\nEE:{address:04X}{value:02X};\r\n".encode("ascii")
        if operation == 0x42:  # write
            key = encode_write_key(self.write_key)
            if payload[8 : 8 + len(key)] != key:
                return refused
            self.cells[address] = payload[7]
            return b"@BDC PS\r\n:OK;\r\n"
        return refused

    def _status(self) -> bytes:
        def field(kind: int, value: bytes) -> bytes:
            return bytes([kind, len(value)]) + value

        inks = bytes([3]) + b"".join(bytes([colour, 0, level]) for colour, level in INK_LEVELS)
        body = (
            field(0x01, bytes([0x04]))  # idle
            + field(0x0F, inks)
            + field(0x1F, SERIAL.encode("ascii"))
        )
        return b"\x00" + ST2_MARKER + len(body).to_bytes(2, "little") + body
