# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Journal of the bytes exchanged with the printers, for the developer console.

Every transport built by :func:`prnreset.core.session.build_transport` is
wrapped in a :class:`RecordingTransport`: what it sends and receives is
kept in memory (the last 500 exchanges), never written to disk. The
developer page shows it; nothing else reads it.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Any

from prnreset.core.transport import Transport, TransportInfo

__all__ = ["RecordingTransport", "TrafficEntry", "clear_traffic", "record", "traffic"]


@dataclass(frozen=True)
class TrafficEntry:
    """One frame sent to a printer and its answer (either may be empty)."""

    when: float
    printer: str
    sent: bytes
    received: bytes

    @property
    def command(self) -> str:
        """The two-letter command of an EPSON-CTRL frame, or the first bytes."""
        head = self.sent[:2] if self.sent else b""
        return head.decode("latin-1", errors="replace")


#: The last exchanges with any printer, newest last.
_TRAFFIC: deque[TrafficEntry] = deque(maxlen=500)


def traffic() -> list[TrafficEntry]:
    return list(_TRAFFIC)


def clear_traffic() -> None:
    _TRAFFIC.clear()


def record(printer: str, sent: bytes, received: bytes) -> None:
    _TRAFFIC.append(TrafficEntry(time.time(), printer, bytes(sent), bytes(received)))


class RecordingTransport(Transport):
    """A transport that journals its traffic and otherwise behaves as the one it wraps."""

    def __init__(self, inner: Transport, label: str = "") -> None:
        self.inner = inner
        self.info: TransportInfo = inner.info
        self.supports_pjl = bool(getattr(inner, "supports_pjl", True))
        self.label = label or inner.info.description or inner.info.key()

    def open(self) -> None:
        self.inner.open()

    def close(self) -> None:
        self.inner.close()

    def write(self, data: bytes) -> int:
        written = self.inner.write(data)
        record(self.label, data, b"")
        return written

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        answer = self.inner.read(size, timeout)
        if answer:
            last = _TRAFFIC[-1] if _TRAFFIC else None
            if last is not None and last.printer == self.label and last.sent and not last.received:
                # The answer to the frame just written: one exchange, not two.
                _TRAFFIC[-1] = TrafficEntry(last.when, last.printer, last.sent, bytes(answer))
            else:
                record(self.label, b"", answer)
        return answer

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        try:
            answer = self.inner.exchange(data, timeout=timeout, settle=settle)
        except Exception:
            record(self.label, data, b"")
            raise
        record(self.label, data, answer)
        return answer

    def __getattr__(self, name: str) -> Any:
        # model_name, session, client…: whatever the wrapped transport offers.
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)
