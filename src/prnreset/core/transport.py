# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Transport abstraction.

A transport is a bidirectional byte channel to a printer. Everything above it
(protocols, drivers) is written against this interface, which is why the same
driver code can run over USB, raw TCP (port 9100) or HTTP.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass


class TransportError(Exception):
    """Base class for transport failures."""


class DeviceNotFound(TransportError):
    """The requested device is not present or not in the expected state."""


class AccessDenied(TransportError):
    """Access to the device is blocked (missing driver, permissions, busy)."""


class ProtocolError(TransportError):
    """The device answered, but the answer was not valid."""


@dataclass(frozen=True)
class TransportInfo:
    """Identity of a transport endpoint, used for the audit log."""

    kind: str
    identifier: str
    description: str = ""

    def key(self) -> str:
        return f"{self.kind}:{self.identifier}"


class Transport(abc.ABC):
    """Bidirectional byte channel."""

    info: TransportInfo

    #: Whether PJL commands can be sent on this channel. Vendor channels
    #: (such as the Epson ``EPSON-CTRL`` one) carry their own protocol and
    #: must not be polluted with PJL.
    supports_pjl: bool = True

    @abc.abstractmethod
    def open(self) -> None:
        """Establish the connection."""

    @abc.abstractmethod
    def close(self) -> None:
        """Tear the connection down. Must be idempotent."""

    @abc.abstractmethod
    def write(self, data: bytes) -> int:
        """Send bytes. Returns the number of bytes written."""

    @abc.abstractmethod
    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        """Receive up to ``size`` bytes. Returns an empty buffer on timeout."""

    @abc.abstractmethod
    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        """Write then read until the device goes quiet."""

    def __enter__(self) -> Transport:
        self.open()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
