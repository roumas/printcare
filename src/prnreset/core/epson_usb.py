# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2025-2026 CiRIP
# Copyright (C) 2026 prn-reset-hub contributors
#
# The D4 and USBPRINT layers this module builds upon are adaptations of the
# "ez-reset" project (https://github.com/CiRIP/ez-reset), licensed under the
# GNU Affero General Public License v3.0.

"""EPSON-CTRL over USB, through the IEEE 1284.4 (D4) channel.

This is the channel that makes the whole project possible on Windows
without replacing a single driver:

1. the USB printer interface is opened through the standard
   ``USBPRINT`` device interface class (see
   :mod:`prnreset.core.usbprint`);
2. the printer is switched to 1284.4 mode with the ``@EJL 1284.4``
   sequence;
3. the ``EPSON-CTRL`` socket is opened on the D4 session;
4. the Epson vendor frames travel on that socket.

The same frames also travel over SNMP (see
:mod:`prnreset.core.epson_snmp`), which is why the protocol itself lives in
:mod:`prnreset.core.epson_ctrl` and knows nothing about the channel.
"""

from __future__ import annotations

import contextlib
import time

from prnreset.core.d4 import D4Channel, D4Error, D4Session
from prnreset.core.transport import (
    DeviceNotFound,
    ProtocolError,
    Transport,
    TransportInfo,
)
from prnreset.core.usbprint import UsbPrintTransport

__all__ = ["EPSON_CTRL_SOCKET", "EpsonCtrlUsbTransport"]

#: Name of the D4 socket the Epson vendor commands travel on.
EPSON_CTRL_SOCKET = "EPSON-CTRL"

#: Every EPSON-CTRL answer ends with a semicolon: ``EE:002F00;``, ``:OK;``
#: or ``:NA;``. It is the only reliable end-of-answer marker.
_ANSWER_TERMINATOR = b";"


class EpsonCtrlUsbTransport(Transport):
    """The ``EPSON-CTRL`` channel, over USB."""

    #: The channel carries the Epson vendor protocol, not PJL.
    supports_pjl = False

    def __init__(
        self,
        path: str | None = None,
        *,
        timeout: float = 3.0,
        transport: Transport | None = None,
        info: TransportInfo | None = None,
    ) -> None:
        self.path = path
        self.timeout = timeout
        #: An already-built transport to run the D4 session on. When it is
        #: ``None`` a :class:`~prnreset.core.usbprint.UsbPrintTransport` is
        #: opened on ``path``. It exists so that the protocol can be
        #: exercised without a printer, and so that another channel (a
        #: spooler-based one, for instance) can be plugged in later.
        self._injected = transport
        self._usb: UsbPrintTransport | None = None
        self._d4: D4Session | None = None
        self._channel: D4Channel | None = None
        self._buffer = b""
        self.info = info or TransportInfo(
            kind="epson-usb",
            identifier=path or "auto",
            description=f"EPSON-CTRL over USB ({path or 'first available'})",
        )

    # ------------------------------------------------------------ lifecycle

    def open(self) -> None:
        if self._channel is not None:
            return
        if self._injected is not None:
            usb = self._injected
        else:
            usb = UsbPrintTransport(path=self.path, timeout=self.timeout)
            usb.open()
            self._usb = usb

        try:
            d4 = D4Session(usb, timeout=self.timeout)
            d4.open()
            self._d4 = d4

            channel = d4.channel(EPSON_CTRL_SOCKET)
            channel.open()
            self._channel = channel
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        if self._channel is not None and self._d4 is not None:
            with contextlib.suppress(Exception):  # pragma: no cover - best effort
                self._channel.close()
        if self._d4 is not None:
            with contextlib.suppress(Exception):  # pragma: no cover - best effort
                self._d4.close()
        if self._usb is not None:
            with contextlib.suppress(Exception):  # pragma: no cover - best effort
                self._usb.close()
        self._channel = None
        self._d4 = None
        self._usb = None
        self._buffer = b""

    # -------------------------------------------------------------- traffic

    def write(self, data: bytes) -> int:
        if self._channel is None:
            raise DeviceNotFound("transport is not open")
        return self._channel.write(data)

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        if self._channel is None:
            raise DeviceNotFound("transport is not open")
        if self._buffer:
            chunk = self._buffer[:size]
            self._buffer = self._buffer[size:]
            return chunk
        try:
            payload = self._channel.read(timeout=timeout)
        except D4Error:
            return b""
        self._buffer += payload
        chunk = self._buffer[:size]
        self._buffer = self._buffer[size:]
        return chunk

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        """Send one EPSON-CTRL frame and return the printer's answer."""
        if self._channel is None:
            raise DeviceNotFound("transport is not open")
        self.write(data)

        deadline = time.monotonic() + timeout
        chunks: list[bytes] = []
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            try:
                payload = self._channel.read(timeout=min(settle, max(0.05, remaining)))
            except D4Error:
                payload = b""
            if not payload:
                if chunks:
                    break
                continue
            chunks.append(payload)
            if _ANSWER_TERMINATOR in b"".join(chunks):
                break
            # The answer is not complete yet: let the printer send more.
            self._channel.grant_receive_credit()
        return b"".join(chunks)

    # --------------------------------------------------------------- helpers

    def identify(self) -> str:
        """Return the IEEE 1284 identification string of the printer.

        The string looks like ``MFG:EPSON;MDL:L3150;CLS:PRINTER;...`` and is
        the cheapest way to learn the model of a printer that is not in
        service mode.
        """
        if self._usb is not None:
            return self._usb.identify()
        if self._injected is not None:
            identify = getattr(self._injected, "identify", None)
            if callable(identify):
                return str(identify())
        raise DeviceNotFound("transport is not open")

    def model_name(self) -> str:
        """Return the model advertised in the IEEE 1284 identification."""
        identity = self.identify()
        fields = dict(part.split(":", 1) for part in identity.split(";") if ":" in part)
        model = fields.get("MDL") or fields.get("MODEL") or ""
        if model.lower().startswith("epson "):
            model = model[6:]
        return model.strip()

    def send_frame(self, frame: bytes, *, timeout: float = 2.0) -> bytes:
        """Send a complete EPSON-CTRL frame and return the raw answer."""
        answer = self.exchange(frame, timeout=timeout)
        if not answer:
            raise ProtocolError("the printer did not answer the EPSON-CTRL request")
        return answer
