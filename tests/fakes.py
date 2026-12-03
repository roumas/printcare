# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Test doubles shared by several test modules.

Nothing here talks to real hardware: the fakes implement the *other side*
of a protocol so that the host implementation can be exercised offline.
"""

from __future__ import annotations

import struct

from prnreset.core.d4 import D4Command
from prnreset.core.transport import Transport, TransportInfo

__all__ = ["EJL_RESPONSE", "FakeD4Peer"]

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
