# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Raw exchange capture.

This is the contribution tool. It records what actually goes over the wire
between the vendor utility and the printer, which is the missing piece needed
to turn a manifest from "unverified" into "verified".

The capture is stored as a JSON document with the raw bytes in hexadecimal, so
it can be pasted into an issue or a manifest without binary attachments.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from prnreset.core.paths import captures_dir
from prnreset.core.transport import DeviceNotFound, TransportError

__all__ = ["CaptureResult", "capture_exchange", "parse_target"]


@dataclass
class CaptureResult:
    path: Path
    summary: str


def parse_target(kind: str, target: str) -> tuple[str, str]:
    """Split a capture target into ``(kind, identifier)``."""
    if kind == "usb":
        parts = target.split(":")
        if len(parts) == 2:
            return "usb", f"{parts[0]}:{parts[1]}"
        if len(parts) == 3:
            return "usb", f"{parts[0]}:{parts[1]}"
        raise ValueError(f"invalid USB target: {target!r} (expected VID:PID)")
    host, _, port = target.partition(":")
    return "tcp", f"{host}:{port or '9100'}"


def capture_exchange(
    *,
    kind: str,
    identifier: str,
    payload: bytes | None = None,
    duration: float = 3.0,
) -> CaptureResult:
    """Send ``payload`` (if any) and record everything that comes back."""
    from prnreset.core.tcp import TcpTransport
    from prnreset.core.transport import Transport
    from prnreset.core.usb import UsbTransport

    transport: Transport
    if kind == "usb":
        vid_text, _, pid_text = identifier.partition(":")
        transport = UsbTransport(int(vid_text, 16), int(pid_text, 16) if pid_text else None)
    else:
        host, _, port = identifier.partition(":")
        transport = TcpTransport(host, int(port) if port else 9100)

    record: dict[str, object] = {
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "kind": kind,
        "target": identifier,
        "exchanges": [],
    }

    try:
        transport.open()
        if payload:
            sent = transport.write(payload)
            record["sent"] = payload.hex()
            record["sent_bytes"] = sent
        received = transport.exchange(payload or b"", timeout=duration)
        record["received"] = received.hex()
        record["received_bytes"] = len(received)
        record["received_ascii"] = received.decode("latin-1", errors="replace")
    except DeviceNotFound as exc:
        raise TransportError(f"cannot capture: {exc}") from exc
    finally:
        transport.close()

    path = captures_dir() / f"capture-{time.strftime('%Y%m%d-%H%M%S')}-{kind}.json"
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")

    summary = (
        f"sent {record.get('sent_bytes', 0)} bytes, "
        f"received {record.get('received_bytes', 0)} bytes"
    )
    return CaptureResult(path=path, summary=summary)
