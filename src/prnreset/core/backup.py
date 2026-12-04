# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Backup snapshots: create, compare, restore.

A backup is a single file containing a header (JSON) plus the raw payload
(bytes). The header records which device and manifest produced it, so a restore
refuses to write back to a different printer.

File layout::

    offset 0   magic       b"PRNRST01"
    offset 8   header_len  uint32 little endian
    offset 12  header     UTF-8 JSON
    ...        payload    raw bytes

The format is versioned. A future format change bumps the magic.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAGIC = b"PRNRST01"
HEADER_LEN_SIZE = 4


class BackupError(Exception):
    """Raised when a backup file is malformed or incompatible."""


@dataclass
class BackupHeader:
    created: float
    created_iso: str
    manifest_id: str
    display_name: str
    device_key: str
    device_description: str
    payload_size: int
    payload_sha256: str
    tool_version: str
    kind: str = "eeprom"
    notes: str = ""
    #: Firmware revision reported by the printer when the backup was taken.
    #: Empty when the printer did not report one.
    firmware_version: str = ""
    #: Why the backup was taken: ``backup``, ``pre-restore``, ``pre-firmware``.
    event: str = "backup"
    #: Free-form label shown in the backup list.
    label: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "created": self.created,
            "created_iso": self.created_iso,
            "manifest_id": self.manifest_id,
            "display_name": self.display_name,
            "device_key": self.device_key,
            "device_description": self.device_description,
            "payload_size": self.payload_size,
            "payload_sha256": self.payload_sha256,
            "tool_version": self.tool_version,
            "kind": self.kind,
            "notes": self.notes,
            "firmware_version": self.firmware_version,
            "event": self.event,
            "label": self.label,
            "extra": self.extra,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BackupHeader:
        return cls(
            created=float(data.get("created", 0.0)),
            created_iso=str(data.get("created_iso", "")),
            manifest_id=str(data.get("manifest_id", "")),
            display_name=str(data.get("display_name", "")),
            device_key=str(data.get("device_key", "")),
            device_description=str(data.get("device_description", "")),
            payload_size=int(data.get("payload_size", 0)),
            payload_sha256=str(data.get("payload_sha256", "")),
            tool_version=str(data.get("tool_version", "")),
            kind=str(data.get("kind", "eeprom")),
            notes=str(data.get("notes", "")),
            firmware_version=str(data.get("firmware_version", "")),
            event=str(data.get("event", "backup")),
            label=str(data.get("label", "")),
            extra=data.get("extra", {}) or {},
        )


@dataclass
class Backup:
    """An in-memory backup (header + payload)."""

    header: BackupHeader
    payload: bytes

    def verify(self) -> bool:
        """Check payload integrity against the header checksum."""
        digest = hashlib.sha256(self.payload).hexdigest()
        return digest == self.header.payload_sha256

    def write(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        header_bytes = json.dumps(self.header.to_dict(), ensure_ascii=False).encode("utf-8")
        blob = (
            MAGIC
            + len(header_bytes).to_bytes(HEADER_LEN_SIZE, "little")
            + header_bytes
            + self.payload
        )
        path.write_bytes(blob)
        return path

    @classmethod
    def read(cls, path: Path) -> Backup:
        try:
            blob = path.read_bytes()
        except OSError as exc:
            raise BackupError(f"cannot read {path.name}: {exc}") from exc

        if len(blob) < len(MAGIC) + HEADER_LEN_SIZE:
            raise BackupError(f"{path.name}: file is too short to be a backup")
        if blob[: len(MAGIC)] != MAGIC:
            raise BackupError(f"{path.name}: not a prnreset backup (bad magic)")

        header_len = int.from_bytes(blob[len(MAGIC) : len(MAGIC) + HEADER_LEN_SIZE], "little")
        start = len(MAGIC) + HEADER_LEN_SIZE
        end = start + header_len
        if end > len(blob):
            raise BackupError(f"{path.name}: header length is out of bounds")

        try:
            header_data = json.loads(blob[start:end].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BackupError(f"{path.name}: corrupted header: {exc}") from exc

        payload = blob[end:]
        return cls(header=BackupHeader.from_dict(header_data), payload=payload)


@dataclass(frozen=True)
class ByteDiff:
    offset: int
    before: int
    after: int

    @property
    def changed(self) -> bool:
        return self.before != self.after


@dataclass
class DiffReport:
    """Result of comparing two payloads."""

    changed: list[ByteDiff] = field(default_factory=list)
    identical: bool = True

    @property
    def changed_count(self) -> int:
        return len(self.changed)

    def summary(self) -> str:
        if self.identical:
            return "identical"
        return f"{len(self.changed)} byte(s) changed"


def diff_payloads(before: bytes, after: bytes) -> DiffReport:
    """Byte-level comparison of two payloads.

    Length differences are reported as trailing bytes with ``before`` set to 0.
    """
    report = DiffReport()
    common = min(len(before), len(after))
    for i in range(common):
        if before[i] != after[i]:
            report.changed.append(ByteDiff(offset=i, before=before[i], after=after[i]))
    for i in range(common, len(after)):
        report.changed.append(ByteDiff(offset=i, before=0, after=after[i]))
    for i in range(common, len(before)):
        report.changed.append(ByteDiff(offset=i, before=before[i], after=0))
    report.identical = not report.changed
    return report


def diff_counters(
    before: bytes,
    after: bytes,
    counters: list[tuple[str, int, int, int]],
) -> list[tuple[str, int | str | None, int | str | None]]:
    """Compare decoded counter values.

    ``counters`` is a list of ``(counter_id, offset, width, encoding_id)``
    tuples supplied by the caller so this function stays free of model imports.
    """
    from prnreset.core.codec import decode_value
    from prnreset.core.models import ValueEncoding

    results: list[tuple[str, int | str | None, int | str | None]] = []
    for counter_id, offset, _width, encoding_id in counters:
        encoding = ValueEncoding(encoding_id)
        try:
            old = decode_value(before, offset, encoding)
        except ValueError:
            old = None
        try:
            new = decode_value(after, offset, encoding)
        except ValueError:
            new = None
        results.append((counter_id, old, new))
    return results


def create_backup(
    payload: bytes,
    *,
    manifest_id: str,
    display_name: str,
    device_key: str,
    device_description: str,
    tool_version: str,
    kind: str = "eeprom",
    notes: str = "",
    firmware_version: str = "",
    event: str = "backup",
    label: str = "",
    extra: dict[str, Any] | None = None,
) -> Backup:
    """Build a :class:`Backup` from a raw payload."""
    now = time.time()
    header = BackupHeader(
        created=now,
        created_iso=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)),
        manifest_id=manifest_id,
        display_name=display_name,
        device_key=device_key,
        device_description=device_description,
        payload_size=len(payload),
        payload_sha256=hashlib.sha256(payload).hexdigest(),
        tool_version=tool_version,
        kind=kind,
        notes=notes,
        firmware_version=firmware_version,
        event=event,
        label=label,
        extra=extra or {},
    )
    return Backup(header=header, payload=payload)


def default_backup_name(manifest_id: str, device_key: str, event: str = "") -> str:
    """Build a filesystem-safe backup filename.

    The timestamp makes every backup a dated file, which is what the
    maintenance journal and the restore dialog refer to. ``event`` adds a
    short prefix (``pre-restore``, ``pre-firmware``) so the reason is visible
    in the file name itself.
    """
    stamp = time.strftime("%Y%m%d-%H%M%S")
    safe_id = "".join(c if c.isalnum() or c in "-_." else "_" for c in manifest_id)
    safe_device = "".join(c if c.isalnum() or c in "-_." else "_" for c in device_key)[-24:]
    safe_event = "".join(c if c.isalnum() or c in "-_." else "_" for c in event)
    prefix = f"{safe_event}_" if safe_event else ""
    return f"{prefix}{safe_id}_{safe_device}_{stamp}.prnbak"
