# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Per-printer maintenance journal.

A service technician does not maintain "a printer model": they maintain a
specific machine, with a serial number, a firmware revision and a history.
The audit log answers *what the tool did*; this journal answers *what happened
to this machine* and survives across sessions.

Layout::

    <data>/journal/index.json          one record per machine
    <data>/journal/<reference>.jsonl   append-only events for that machine

The reference is built from the model and the serial number when the printer
reports one, and from the device address otherwise. Once a serial number is
known, the existing reference is reused, so a machine does not get a second
journal when it is reached over another transport.
"""

from __future__ import annotations

import contextlib
import csv
import json
import re
import shutil
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from prnreset.core.paths import journal_dir

__all__ = [
    "PHOTO_SUFFIXES",
    "JournalEntry",
    "PrinterJournal",
    "PrinterRecord",
    "reference_slug",
]

#: Version of the index file. Bumped only on an incompatible change.
INDEX_VERSION = 1

#: Image formats a Qt installation can display without extra plugins.
PHOTO_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp"})

#: A machine photo is a document, not a RAW file: refuse anything unreasonable.
MAX_PHOTO_BYTES = 25 * 1024 * 1024

_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def reference_slug(text: str) -> str:
    """Turn a model and a serial number into a filesystem-safe reference."""
    cleaned = _SAFE_RE.sub("_", (text or "").strip()).strip("._-")
    return (cleaned or "printer")[:96]


@dataclass(frozen=True)
class JournalEntry:
    """One event in the life of one printer."""

    timestamp: float
    iso: str
    kind: str
    summary: str
    device_key: str = ""
    manifest_id: str = ""
    model: str = ""
    serial: str = ""
    firmware: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.timestamp,
            "iso": self.iso,
            "kind": self.kind,
            "summary": self.summary,
            "device": self.device_key,
            "manifest": self.manifest_id,
            "model": self.model,
            "serial": self.serial,
            "firmware": self.firmware,
            "details": self.details,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> JournalEntry:
        timestamp = float(data.get("ts", 0.0))
        return cls(
            timestamp=timestamp,
            iso=str(data.get("iso", "")) or _iso(timestamp),
            kind=str(data.get("kind", "")),
            summary=str(data.get("summary", "")),
            device_key=str(data.get("device", "")),
            manifest_id=str(data.get("manifest", "")),
            model=str(data.get("model", "")),
            serial=str(data.get("serial", "")),
            firmware=str(data.get("firmware", "")),
            details=data.get("details", {}) or {},
        )


@dataclass
class PrinterRecord:
    """The identity and counters of one machine in the journal."""

    reference: str
    manifest_id: str = ""
    model: str = ""
    serial: str = ""
    device_key: str = ""
    firmware: str = ""
    first_seen: float = 0.0
    last_seen: float = 0.0
    event_count: int = 0
    #: File name of the photo inside the journal's ``photos`` directory.
    photo: str = ""

    @property
    def display_name(self) -> str:
        if self.serial:
            return f"{self.model or self.manifest_id} · {self.serial}"
        return self.model or self.manifest_id or self.reference

    @property
    def first_seen_iso(self) -> str:
        return _iso(self.first_seen) if self.first_seen else ""

    @property
    def last_seen_iso(self) -> str:
        return _iso(self.last_seen) if self.last_seen else ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "manifest_id": self.manifest_id,
            "model": self.model,
            "serial": self.serial,
            "device_key": self.device_key,
            "firmware": self.firmware,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "event_count": self.event_count,
            "photo": self.photo,
        }

    @classmethod
    def from_dict(cls, reference: str, data: dict[str, Any]) -> PrinterRecord:
        return cls(
            reference=reference,
            manifest_id=str(data.get("manifest_id", "")),
            model=str(data.get("model", "")),
            serial=str(data.get("serial", "")),
            device_key=str(data.get("device_key", "")),
            firmware=str(data.get("firmware", "")),
            first_seen=float(data.get("first_seen", 0.0)),
            last_seen=float(data.get("last_seen", 0.0)),
            event_count=int(data.get("event_count", 0)),
            photo=str(data.get("photo", "")),
        )


def _iso(timestamp: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(timestamp))


class PrinterJournal:
    """Append-only, per-machine journal with a small index."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or journal_dir()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.base_dir / "index.json"
        self.photos_dir = self.base_dir / "photos"
        self.photos_dir.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- index

    def _read_index(self) -> dict[str, PrinterRecord]:
        if not self.index_path.exists():
            return {}
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        machines = data.get("machines", {}) if isinstance(data, dict) else {}
        if not isinstance(machines, dict):
            return {}
        records: dict[str, PrinterRecord] = {}
        for reference, raw in machines.items():
            if isinstance(raw, dict):
                records[str(reference)] = PrinterRecord.from_dict(str(reference), raw)
        return records

    def _write_index(self, records: dict[str, PrinterRecord]) -> None:
        payload = {
            "version": INDEX_VERSION,
            "machines": {ref: record.to_dict() for ref, record in records.items()},
        }
        temporary = self.index_path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.index_path)

    # ------------------------------------------------------------ references

    def reference_for(
        self,
        *,
        manifest_id: str,
        model: str,
        serial: str = "",
        device_key: str = "",
    ) -> str:
        """Return the stable reference of a machine, creating it if needed.

        A serial number is the strongest identity. When it is known, an
        existing record that already carries it wins, even if it was first
        reached at another address. This is what lets a machine keep one
        journal across USB, Wi-Fi and Ethernet.
        """
        records = self._read_index()
        wanted_serial = (serial or "").strip()
        wanted_device = (device_key or "").strip()

        if wanted_serial:
            for reference, record in records.items():
                if record.serial and record.serial == wanted_serial:
                    return reference

        for reference, record in records.items():
            if wanted_device and record.device_key and record.device_key == wanted_device:
                return reference

        seed = f"{model or manifest_id}-{wanted_serial or wanted_device or 'unknown'}"
        base = reference_slug(seed)
        reference = base
        counter = 2
        while reference in records:
            reference = f"{base}-{counter}"
            counter += 1
        return reference

    # --------------------------------------------------------------- record

    def record(
        self,
        *,
        kind: str,
        summary: str,
        manifest_id: str = "",
        model: str = "",
        serial: str = "",
        device_key: str = "",
        firmware: str = "",
        details: dict[str, Any] | None = None,
        timestamp: float | None = None,
    ) -> JournalEntry:
        """Append one event, creating the machine record on first sight."""
        now = time.time() if timestamp is None else timestamp
        entry = JournalEntry(
            timestamp=now,
            iso=_iso(now),
            kind=kind,
            summary=summary,
            device_key=device_key,
            manifest_id=manifest_id,
            model=model,
            serial=serial,
            firmware=firmware,
            details=details or {},
        )

        records = self._read_index()
        reference = self.reference_for(
            manifest_id=manifest_id,
            model=model,
            serial=serial,
            device_key=device_key,
        )
        record = records.get(reference) or PrinterRecord(reference=reference)
        record.manifest_id = manifest_id or record.manifest_id
        record.model = model or record.model
        record.serial = serial or record.serial
        record.device_key = device_key or record.device_key
        record.firmware = firmware or record.firmware
        record.first_seen = record.first_seen or now
        record.last_seen = now
        record.event_count += 1
        records[reference] = record

        path = self.base_dir / f"{reference}.jsonl"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")
        self._write_index(records)
        return entry

    # ---------------------------------------------------------------- reads

    def machines(self) -> list[PrinterRecord]:
        """Every machine, most recently seen first."""
        return sorted(
            self._read_index().values(),
            key=lambda record: record.last_seen,
            reverse=True,
        )

    def entries(self, reference: str, limit: int | None = None) -> list[JournalEntry]:
        """Read the events of one machine, oldest first."""
        path = self.base_dir / f"{reference}.jsonl"
        if not path.exists():
            return []
        entries: list[JournalEntry] = []
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(raw, dict):
                    entries.append(JournalEntry.from_dict(raw))
        if limit is not None:
            return entries[-limit:]
        return entries

    def record_for(self, reference: str) -> PrinterRecord | None:
        return self._read_index().get(reference)

    # ---------------------------------------------------------------- photo

    def photo_file(self, reference: str) -> Path | None:
        """Absolute path of the machine photo, or ``None`` when it is missing."""
        record = self.record_for(reference)
        if record is None or not record.photo:
            return None
        path = self.photos_dir / Path(record.photo).name
        return path if path.is_file() else None

    def set_photo(self, reference: str, source: Path) -> Path:
        """Copy an image into the journal and remember it for this machine.

        The image is copied rather than referenced so a journal stays readable
        after the operator moves or deletes the original file. Replacing a
        photo removes the previous copy.
        """
        source = Path(source)
        suffix = source.suffix.lower()
        if suffix not in PHOTO_SUFFIXES:
            raise ValueError(f"unsupported image format: {suffix or '(none)'}")
        if not source.is_file():
            raise FileNotFoundError(str(source))
        size = source.stat().st_size
        if size == 0 or size > MAX_PHOTO_BYTES:
            raise ValueError(f"image size out of range: {size} bytes")

        records = self._read_index()
        record = records.get(reference)
        if record is None:
            raise KeyError(reference)

        target = self.photos_dir / f"{reference}{suffix}"
        if source.resolve() != target.resolve():
            shutil.copyfile(source, target)

        previous = record.photo
        record.photo = target.name
        self._write_index(records)
        if previous and previous != target.name:
            with contextlib.suppress(OSError):
                (self.photos_dir / Path(previous).name).unlink()
        return target

    def clear_photo(self, reference: str) -> None:
        """Forget the photo of a machine and delete its copy."""
        records = self._read_index()
        record = records.get(reference)
        if record is None or not record.photo:
            return
        previous = record.photo
        record.photo = ""
        self._write_index(records)
        with contextlib.suppress(OSError):
            (self.photos_dir / Path(previous).name).unlink()

    # --------------------------------------------------------------- export

    def export_json(self, reference: str, destination: Path) -> Path:
        """Export one machine and its events as a standalone JSON document."""
        record = self.record_for(reference)
        document = {
            "version": INDEX_VERSION,
            "machine": (
                {"reference": reference, **record.to_dict()}
                if record is not None
                else {"reference": reference}
            ),
            "events": [entry.to_dict() for entry in self.entries(reference)],
        }
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return destination

    def export_csv(self, reference: str, destination: Path) -> Path:
        """Export the events of one machine as CSV (UTF-8, semicolon separated)."""
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter=";")
            writer.writerow(
                [
                    "date",
                    "type",
                    "resume",
                    "appareil",
                    "modele",
                    "numero_serie",
                    "firmware",
                    "details",
                ]
            )
            for entry in self.entries(reference):
                writer.writerow(
                    [
                        entry.iso,
                        entry.kind,
                        entry.summary,
                        entry.device_key,
                        entry.model,
                        entry.serial,
                        entry.firmware,
                        json.dumps(entry.details, ensure_ascii=False, sort_keys=True),
                    ]
                )
        return destination

    # -------------------------------------------------------------- helpers

    @staticmethod
    def events_of(entries: Iterable[JournalEntry], kind: str) -> list[JournalEntry]:
        return [entry for entry in entries if entry.kind == kind]
