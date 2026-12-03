# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Raw TCP transport (JetDirect / port 9100).

This is the historical printing path and it still works on most network
printers. It is also the easiest way to send PJL or ESC/P commands to a laser
printer, and it is how a lot of vendor maintenance protocols are spoken.
"""

from __future__ import annotations

import contextlib
import socket
import time

from prnreset.core.transport import (
    DeviceNotFound,
    ProtocolError,
    Transport,
    TransportInfo,
)

__all__ = ["TcpTransport", "probe_tcp"]


class TcpTransport(Transport):
    """Socket transport to a printer on port 9100 (or any custom port)."""

    def __init__(
        self,
        host: str,
        port: int = 9100,
        *,
        timeout: float = 3.0,
        info: TransportInfo | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.info = info or TransportInfo(
            kind="tcp",
            identifier=f"{host}:{port}",
            description=f"TCP {host}:{port}",
        )
        self._sock: socket.socket | None = None

    def open(self) -> None:
        if self._sock is not None:
            return
        try:
            self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            self._sock.settimeout(self.timeout)
        except ConnectionRefusedError as exc:
            raise DeviceNotFound(
                f"connection refused by {self.host}:{self.port}; is the printer online?"
            ) from exc
        except TimeoutError as exc:
            raise DeviceNotFound(f"timeout connecting to {self.host}:{self.port}") from exc
        except OSError as exc:
            raise DeviceNotFound(f"cannot reach {self.host}:{self.port}: {exc}") from exc

    def close(self) -> None:
        if self._sock is not None:
            with contextlib.suppress(OSError):
                self._sock.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                self._sock.close()
        self._sock = None

    def write(self, data: bytes) -> int:
        if self._sock is None:
            raise DeviceNotFound("transport is not open")
        try:
            self._sock.sendall(data)
        except OSError as exc:
            raise ProtocolError(f"TCP write failed: {exc}") from exc
        return len(data)

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        if self._sock is None:
            raise DeviceNotFound("transport is not open")
        self._sock.settimeout(timeout)
        try:
            return self._sock.recv(size)
        except TimeoutError:
            return b""
        except OSError as exc:
            raise ProtocolError(f"TCP read failed: {exc}") from exc

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.2) -> bytes:
        self.write(data)
        deadline = time.monotonic() + timeout
        chunks: list[bytes] = []
        while time.monotonic() < deadline:
            chunk = self.read(4096, timeout=min(settle, max(0.05, deadline - time.monotonic())))
            if chunk:
                chunks.append(chunk)
            elif chunks:
                break
        return b"".join(chunks)


def probe_tcp(host: str, port: int = 9100, timeout: float = 1.0) -> bool:
    """Return ``True`` when a TCP connection can be established."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
