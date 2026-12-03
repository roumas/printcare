# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Test doubles shared by several test modules.

Nothing here talks to real hardware: the fakes implement the *other side*
of a protocol so that the host implementation can be exercised offline.
"""

from __future__ import annotations

import struct

from prnreset.core.d4 import D4Command
from prnreset.core.epson_ctrl import encode_write_key
from prnreset.core.transport import Transport, TransportInfo

__all__ = ["EJL_RESPONSE", "FakeD4Peer", "FakeEpsonPrinter"]

#: The printer answers the ``@EJL 1284.4`` sequence with exactly eight bytes.
EJL_RESPONSE = b"@EJL OK\r"


class FakeD4Peer(Transport):
    """A printer that speaks D4 well enough to test a host implementation."""

    def __init__(
        self,
        answer: bytes = b"EE:002F00;",
        identity: str = "MFG:EPSON;MDL:L3150;CLS:PRINTER;CMD:ESCPL2;",
    ) -> None:
        self.answer = answer
        self.identity = identity
        self.commands: list[tuple[int, bytes]] = []
        self.data_packets: list[bytes] = []
        self._incoming = b""
        self._outgoing = b""
        self.info = TransportInfo(kind="fake-d4", identifier="fake", description="Fake D4 peer")

    # ---------------------------------------------------------- transport

    def open(self) -> None:
        return

    def close(self) -> None:
        return

    def write(self, data: bytes) -> int:
        self._incoming += data

        if b"@EJL 1284.4" in self._incoming:
            self._incoming = b""
            self._outgoing += EJL_RESPONSE

        while len(self._incoming) >= 6:
            psid, ssid, length, _credit, control = struct.unpack(">BBHBB", self._incoming[:6])
            if len(self._incoming) < length:
                break
            payload = self._incoming[6:length]
            self._incoming = self._incoming[length:]
            self._handle(psid, ssid, control, payload)
        return len(data)

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        if not self._outgoing:
            return b""
        chunk = self._outgoing[:size]
        self._outgoing = self._outgoing[size:]
        return chunk

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        self.write(data)
        out = b""
        while True:
            chunk = self.read(4096, timeout=settle)
            if not chunk:
                break
            out += chunk
        return out

    def identify(self) -> str:
        return self.identity

    # ------------------------------------------------------------- protocol

    def _packet(self, psid: int, ssid: int, credit: int, control: int, payload: bytes) -> bytes:
        length = 6 + len(payload)
        return struct.pack(">BBHBB", psid, ssid, length, credit, control) + payload

    def _handle(self, psid: int, ssid: int, control: int, payload: bytes) -> None:
        if control == 2:  # data packet
            self.data_packets.append(payload)
            self._outgoing += self._packet(psid, ssid, 1, 2, self.answer)
            return

        command = payload[0]
        body = payload[1:]
        self.commands.append((command, body))

        if command == D4Command.Init:
            response = b"\x10"
        elif command == D4Command.GetSocketID:
            response = bytes([1])  # the "EPSON-CTRL" socket
        elif command == D4Command.OpenChannel:
            _req_psid, req_ssid, mtu, max_credit, _credit, _reserved = struct.unpack(
                ">BBHHHH", body
            )
            response = struct.pack(">BBHHH", 1, req_ssid, mtu, max_credit, 1)
        elif command == D4Command.CreditRequest:
            response = struct.pack(">BBH", psid, ssid, 1)
        elif command == D4Command.Exit:
            response = b""
        else:
            response = b""

        self._outgoing += self._packet(0, 0, 1, 0, bytes([command | 0x80, 0]) + response)

    # ------------------------------------------------------------- helpers

    def command_names(self) -> list[str]:
        return [D4Command(command).name for command, _ in self.commands]


class FakeEpsonPrinter(Transport):
    """An Epson printer that answers the EPSON-CTRL EEPROM service.

    The behaviour that matters for the driver is reproduced faithfully:
    the read key is checked, the write key is checked, a write is applied
    cell by cell, and the printer can be told to lie — some firmwares
    answer ``:OK;`` to a write they actually refused.
    """

    def __init__(
        self,
        cells: dict[int, int] | None = None,
        *,
        read_key: bytes = b"\x49\x08",
        write_key: bytes = b"Arantifo",
        model: str = "ET-2750",
        refuse_writes: bool = False,
        lie_on_write: bool = False,
        refuse_addresses: set[int] | None = None,
    ) -> None:
        self.cells = dict(cells or {})
        self.read_key = read_key
        self.write_key = write_key
        self.model = model
        self.refuse_writes = refuse_writes
        self.lie_on_write = lie_on_write
        #: The writes to those cells are acknowledged but not applied.
        self.refuse_addresses = set(refuse_addresses or ())
        self.writes: list[tuple[int, int]] = []
        self.reads: list[int] = []
        self._answer = b""
        self.info = TransportInfo(
            kind="fake-epson", identifier=model, description=f"Fake Epson {model}"
        )

    # ---------------------------------------------------------- transport

    def open(self) -> None:
        return

    def close(self) -> None:
        return

    def write(self, data: bytes) -> int:
        if len(data) < 4:
            return len(data)
        command = data[:2]
        length = int.from_bytes(data[2:4], "little")
        payload = data[4 : 4 + length]
        if command == b"||":
            self._handle_eeprom(payload)
        return len(data)

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        answer = self._answer
        self._answer = b""
        return answer[:size]

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        self.write(data)
        return self.read()

    def model_name(self) -> str:
        return self.model

    # ------------------------------------------------------------- protocol

    def _handle_eeprom(self, payload: bytes) -> None:
        if len(payload) < 7:
            self._answer = b"@BDC PS\r\n:NA;\r\n"
            return
        operation = payload[2]
        address = payload[5] | (payload[6] << 8)

        if operation == 0x41:  # read
            if payload[0:2] != self.read_key:
                self._answer = b"@BDC PS\r\n:NA;\r\n"
                return
            self.reads.append(address)
            value = self.cells.get(address, 0)
            self._answer = f"@BDC PS\r\nEE:{address:04X}{value:02X};\r\n".encode("ascii")
            return

        if operation == 0x42:  # write
            expected_key = encode_write_key(self.write_key)
            if payload[0:2] != self.read_key or payload[8 : 8 + len(expected_key)] != expected_key:
                self._answer = b"@BDC PS\r\n:NA;\r\n"
                return
            if self.refuse_writes:
                # The firmware answers ":OK;" but applies nothing.
                self._answer = b"@BDC PS\r\n:OK;\r\n"
                return
            if address in self.refuse_addresses:
                # Same lie, but only for that cell.
                self._answer = b"@BDC PS\r\n:OK;\r\n"
                return
            value = payload[7]
            self.cells[address] = value
            self.writes.append((address, value))
            self._answer = b"@BDC PS\r\n:OK;\r\n"
            return

        self._answer = b"@BDC PS\r\n:NA;\r\n"
