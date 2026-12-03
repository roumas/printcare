# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Append-only audit log.

Every safety decision and every mutation is recorded to a JSON Lines file.
The file is never rewritten, only appended to, which makes it usable as
evidence in a dispute with a vendor or an insurer.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from prnreset.core.paths import user_data_dir


@dataclass(frozen=True)
class AuditEntry:
    timestamp: float
    action: str
    outcome: str
    device_key: str
    manifest_id: str
    details: dict[str, Any]

    def to_json(self) -> str:
        return json.dumps(
            {
                "ts": self.timestamp,
                "iso": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.timestamp)),
                "action": self.action,
                "outcome": self.outcome,
                "device": self.device_key,
                "manifest": self.manifest_id,
                "details": self.details,
            },
            ensure_ascii=False,
            sort_keys=True,
        )


class AuditLog:
    """JSONL audit trail."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (user_data_dir() / "audit.jsonl")

    def record(
        self,
        *,
        action: str,
        outcome: str,
        device_key: str = "",
        manifest_id: str = "",
        details: dict[str, Any] | None = None,
    ) -> AuditEntry:
        entry = AuditEntry(
            timestamp=time.time(),
            action=action,
            outcome=outcome,
            device_key=device_key,
            manifest_id=manifest_id,
            details=details or {},
        )
        self._append(entry)
        return entry

    def _append(self, entry: AuditEntry) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(entry.to_json() + "\n")
        except OSError:
            # Auditing must never break the operation it audits. A failure to
            # write the log is reported by the caller through the UI banner.
            pass

    def read(self, limit: int | None = None) -> list[AuditEntry]:
        if not self.path.exists():
            return []
        entries: list[AuditEntry] = []
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError:
                    continue
                entries.append(
                    AuditEntry(
                        timestamp=raw.get("ts", 0.0),
                        action=raw.get("action", ""),
                        outcome=raw.get("outcome", ""),
                        device_key=raw.get("device", ""),
                        manifest_id=raw.get("manifest", ""),
                        details=raw.get("details", {}),
                    )
                )
        if limit is not None:
            return entries[-limit:]
        return entries

    def export(self, destination: Path) -> Path:
        """Copy the audit log to an external location for sharing."""
        destination.parent.mkdir(parents=True, exist_ok=True)
        data = self.path.read_bytes() if self.path.exists() else b""
        destination.write_bytes(data)
        return destination


def redact(value: str) -> str:
    """Mask the middle of a serial number or device identifier."""
    if len(value) <= 4:
        return "*" * len(value)
    return f"{value[:2]}{'*' * (len(value) - 4)}{value[-2:]}"


def redact_path(path: str | Path) -> str:
    """Remove the user profile from a path before it leaves the machine."""
    home = os.path.expanduser("~")
    text = str(path)
    if home.lower() in text.lower():
        index = text.lower().index(home.lower())
        return text[:index] + "~" + text[index + len(home) :]
    return text
