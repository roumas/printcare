# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2025-2026 CiRIP
# Copyright (C) 2026 prn-reset-hub contributors
#
# This file is an adaptation of the IEEE 1284.4 (D4) implementation of the
# "ez-reset" project (https://github.com/CiRIP/ez-reset), which is licensed
# under the GNU Affero General Public License v3.0.
#
# The packet layout, the credit accounting and the command set are those of
# the standard; the adaptation consists in driving this project's
# ``Transport`` interface instead of the upstream one, and in adding real
# timeouts so that an unresponsive printer cannot freeze the interface.

"""IEEE 1284.4 (D4) session layer.

D4 is the bi-directional protocol that lets a host talk to a printer over a
channel other than the print data channel. Epson uses it to expose the
``EPSON-CTRL`` socket, which carries the vendor's maintenance commands.

The wire format is a stream of packets::

    +--------+--------+-----------------+---------+---------+-------------+
    | PSID   | SSID   | length (2 bytes)| credit  | control | payload     |
    | 1 byte | 1 byte | big endian       | 1 byte  | 1 byte  | length - 6  |
    +--------+--------+-----------------+---------+---------+-------------+

``PSID`` identifies the socket the packet belongs to, ``SSID`` is the
service socket the socket was opened on. The credit byte carries the flow
control: each side grants the other the right to send that many packets.
"""

from __future__ import annotations

import binascii
import logging
import struct
import time
from dataclasses import dataclass
from enum import IntEnum

from prnreset.core.transport import ProtocolError, Transport

__all__ = [
    "D4Channel",
    "D4Command",
    "D4Error",
    "D4Packet",
    "D4Session",
]

logger = logging.getLogger(__name__)


class D4Error(ProtocolError):
    """Raised when the D4 session cannot be established or breaks down."""


@dataclass(frozen=True)
class D4Packet:
    """One D4 packet."""

    psid: int
    ssid: int
    credit: int
    control: int
    payload: bytes


class D4Command(IntEnum):
    """The D4 command set."""

    Init = 0
    OpenChannel = 1
    CloseChannel = 2
    Credit = 3
    CreditRequest = 4
    Exit = 8
    GetSocketID = 9


#: Human-readable meaning of the D4 error codes.
D4_ERRORS = {
    0x80: "Malformed packet",
    0x81: "No credit",
    0x82: "Reply without command",
    0x83: "Packet too big",
    0x84: "Channel not open",
    0x85: "Unknown result",
    0x86: "Credit overflow",
    0x87: "Bad command/reply",
}

#: The sequence that switches the printer from its normal mode to D4.
D4_ENTRY_SEQUENCE = b"\x00\x00\x00\x1b\x01@EJL 1284.4\n@EJL\n@EJL\n"


class D4Channel:
    """One open socket of a D4 session."""

    def __init__(self, session: D4Session, ssid: int) -> None:
        self.session = session
        self.ssid = ssid

        self.psid: int | None = None
        self.mtu: int | None = None
        self.tx_credits = 0

        self.rx_credits = 0
        self.rx_credits_max = 0x0001
        self.rx_queue: list[D4Packet] = []

    # ------------------------------------------------------------ lifecycle

    def open(self) -> None:
        self.session.open_channel(self)
        self.session.grant_credit(self, self.rx_credits_max)
        self.rx_credits += self.rx_credits_max

    def close(self) -> None:
        self.session.close_channel(self)

    def grant_receive_credit(self, amount: int = 1) -> None:
        """Allow the peer to send ``amount`` more packets.

        The printer only sends what it has been credited with. A command
        normally gets exactly one answer packet; when an answer turns out
        to span several packets, the missing credit has to be granted
        before the rest can arrive.
        """
        self.session.grant_credit(self, amount)
        self.rx_credits += amount

    # -------------------------------------------------------------- traffic

    def _ensure_credit(self) -> None:
        if self.tx_credits >= 1:
            return
        while self.session.request_credit(self) < 1:
            time.sleep(0.1)

    def write(self, data: bytes) -> int:
        """Send ``data`` over the channel, splitting it into D4 packets."""
        assert self.mtu is not None, "the channel is not open"
        written = 0
        while data:
            payload = data[: self.mtu - 6] if len(data) > self.mtu - 6 else data
            control = 2  # data packet
            data = data[len(payload) :]

            credit = min(self.rx_credits_max - self.rx_credits, 0xFF)
            packet = D4Packet(self.psid or 0, self.ssid, credit, control, payload)
            self.rx_credits += credit

            self._ensure_credit()
            self.session.write_packet(self, packet)
            written += len(payload)
        return written

    def read(self, timeout: float = 3.0) -> bytes:
        """Return the payload of the next packet sent on this channel."""
        credit = self.rx_credits_max - self.rx_credits
        # Keep Credit transactions over the wire to a minimum.
        if credit > 0xFF:
            self.session.grant_credit(self, credit)
            self.rx_credits += credit

        return self.session.read_packet(self, timeout=timeout).payload


class D4Session:
    """A D4 session over an existing byte transport."""

    def __init__(self, transport: Transport, *, timeout: float = 3.0) -> None:
        self.transport = transport
        self.timeout = timeout
        self.channels: dict[int, D4Channel] = {}
        self._pending = b""

    # ------------------------------------------------------------ lifecycle

    def open(self) -> None:
        """Enter D4 mode and initialise the session."""
        self.drain()
        # Escape the other modes and enter 1284.4 mode.
        self.transport.write(D4_ENTRY_SEQUENCE)
        self._read_exact(8)
        self.init()

    def close(self) -> None:
        """Leave D4 mode. Failures are ignored: the link may already be gone."""
        try:
            self.exit()
        except Exception:  # pragma: no cover - best effort
            logger.debug("D4 exit failed", exc_info=True)

    def drain(self) -> None:
        """Discard the periodic status messages the printer may queue."""
        self._pending = b""
        while True:
            chunk = self.transport.read(4096, timeout=0.05)
            if not chunk:
                return

    # --------------------------------------------------------------- sockets

    def channel(self, name: str) -> D4Channel:
        """Return the channel bound to the named socket."""
        ssid = self.get_socket_id(name)
        return D4Channel(self, ssid)

    def get_socket_id(self, name: str) -> int:
        response = self.command(D4Command.GetSocketID, name.encode("ascii"))
        if not response:
            raise D4Error(f"the printer does not expose a socket named {name!r}")
        return int(response[0])

    def open_channel(self, channel: D4Channel) -> None:
        request = struct.pack(
            ">BBHHHH",
            channel.ssid,
            channel.ssid,
            0xFFFF,
            0xFFFF,
            0x0000,
            0x0000,
        )
        response = self.command(D4Command.OpenChannel, request)
        psid, ssid, mtu, _max_credit, credit = struct.unpack(">BBHHH", response)
        if ssid != channel.ssid:
            raise D4Error(f"the printer answered for socket {ssid}, expected {channel.ssid}")
        channel.psid = psid
        channel.mtu = mtu
        channel.tx_credits = credit
        self.channels[psid] = channel

    def close_channel(self, channel: D4Channel) -> None:
        request = struct.pack(">BB", channel.psid or 0, channel.ssid)
        self.command(D4Command.CloseChannel, request)
        self.channels.pop(channel.psid or 0, None)

    def grant_credit(self, channel: D4Channel, amount: int) -> None:
        request = struct.pack(">BBH", channel.psid or 0, channel.ssid, amount)
        self.command(D4Command.Credit, request)

    def request_credit(self, channel: D4Channel, amount: int = 0xFFFF) -> int:
        request = struct.pack(">BBH", channel.psid or 0, channel.ssid, amount)
        response = self.command(D4Command.CreditRequest, request)
        _psid, _ssid, granted = struct.unpack(">BBH", response)
        channel.tx_credits += granted
        return granted

    # -------------------------------------------------------------- packets

    def write_packet(self, channel: D4Channel, packet: D4Packet) -> None:
        length = 6 + len(packet.payload)
        header = struct.pack(
            ">BBHBB",
            packet.psid,
            packet.ssid,
            length,
            packet.credit,
            packet.control,
        )
        data = header + packet.payload
        logger.debug("> %s", binascii.hexlify(data[:0x100]).decode("ascii"))
        self.transport.write(data)
        channel.tx_credits -= 1

    def read_packet(self, channel: D4Channel, timeout: float = 3.0) -> D4Packet:
        while not channel.rx_queue:
            self._read_next_packet(channel, timeout)
        return channel.rx_queue.pop(0)

    def _read_next_packet(self, channel: D4Channel, timeout: float) -> None:
        header = self._read_exact(6, timeout)
        psid, ssid, length, credit, control = struct.unpack(">BBHBB", header)
        payload = self._read_exact(length - 6, timeout) if length > 6 else b""
        logger.debug("< %s", binascii.hexlify(header + payload).decode("ascii"))

        target = self.channels.get(psid)
        if target is None:
            logger.warning("received a packet for the closed socket %d", psid)
            return

        target.tx_credits += credit
        target.rx_credits -= 1
        target.rx_queue.append(D4Packet(psid, ssid, credit, control, payload))

    # -------------------------------------------------------------- commands

    def command(self, command: D4Command, payload: bytes = b"") -> bytes:
        """Run a D4 command on the control socket and return its answer."""
        logger.debug("%s %s", command.name, binascii.hexlify(payload).decode("ascii"))
        packet = D4Packet(0x00, 0x00, 1, 0x00, bytes([command]) + payload)
        self.write_packet(self._control_channel(), packet)
        response = self.read_packet(self._control_channel())

        if not response.payload:
            raise D4Error(f"the printer did not answer the {command.name} command")
        if response.payload[0] == 0x7F:  # error
            code = response.payload[3] if len(response.payload) > 3 else 0
            raise D4Error(
                f"the printer refused the {command.name} command: "
                f"{D4_ERRORS.get(code, f'0x{code:x}')}"
            )
        if response.payload[0] != command | 0x80:
            raise D4Error(
                f"unexpected answer to the {command.name} command: 0x{response.payload[0]:02X}"
            )
        if response.payload[1] != 0:
            raise D4Error(f"the {command.name} command returned an error")
        return response.payload[2:]

    def init(self) -> None:
        response = self.command(D4Command.Init, b"\x10")
        if response != b"\x10":
            raise D4Error("the printer refused to initialise the D4 session")

    def exit(self) -> None:
        self.command(D4Command.Exit)

    # --------------------------------------------------------------- helpers

    def _control_channel(self) -> D4Channel:
        channel = self.channels.get(0x00)
        if channel is None:
            channel = D4Channel(self, 0x00)
            channel.tx_credits = 1
            self.channels[0x00] = channel
        return channel

    def _read_exact(self, size: int, timeout: float | None = None) -> bytes:
        limit = self.timeout if timeout is None else timeout
        deadline = time.monotonic() + limit
        while len(self._pending) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise D4Error(f"timed out reading {size} bytes from the D4 session")
            chunk = self.transport.read(
                size - len(self._pending),
                timeout=min(remaining, 0.5),
            )
            if chunk:
                self._pending += chunk
        data = self._pending[:size]
        self._pending = self._pending[size:]
        return data
