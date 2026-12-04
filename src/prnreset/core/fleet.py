# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""The fleet: the printers the operator chose to keep track of.

Each registered printer owns one folder under the user data directory::

    printers/
        epson-et-2750-atelier/
            printer.json        the record: name, model, location, notes...
            photo.jpg           a picture of the machine (optional)
            backups/            copies of its maintenance-memory backups
            documentation/      the technical sheet (PDF) and attached manuals

The folder is the unit: it can be zipped, copied to another PC or handed
to a customer with the machine. Nothing here talks to a printer; the
backups are taken by the session and only *filed* here.

Forgetting a printer never deletes anything: its folder is moved to
``printers/_archives`` so a backup can always be found again.
"""

from __future__ import annotations

import json
import re
import shutil
import time
import unicodedata
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from prnreset.core.paths import printers_dir

__all__ = ["Fleet", "FleetError", "FleetPrinter", "slugify"]

#: Name of the record file inside a printer folder.
RECORD_NAME = "printer.json"
#: Sub-folder holding the copies of the backups.
BACKUPS_NAME = "backups"
#: Sub-folder holding the technical sheet and the attached documents.
DOCUMENTATION_NAME = "documentation"
#: Base name of the machine photo; the suffix is the source's.
PHOTO_NAME = "photo"
PHOTO_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp"})
MAX_PHOTO_BYTES = 25 * 1024 * 1024
DOCUMENT_SUFFIXES = frozenset({".pdf", ".txt", ".md", ".html", ".htm", ".doc", ".docx", ".odt"})
MAX_DOCUMENT_BYTES = 200 * 1024 * 1024
#: Where forgotten printers go. Starts with ``_`` so it is never listed.
ARCHIVES_NAME = "_archives"


class FleetError(RuntimeError):
    """A fleet operation could not be completed."""


def slugify(text: str) -> str:
    """A folder-safe, readable name: ``Epson ET-2750 (atelier)`` -> ``epson-et-2750-atelier``."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_text).strip("-").lower()
    return slug[:60].strip("-") or "imprimante"


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


@dataclass
class FleetPrinter:
    """One registered printer."""

    slug: str
    name: str
    brand: str = ""
    model: str = ""
    manifest_id: str = ""
    #: The key the detection gave the machine (``usb:04b8:0106``,
    #: ``tcp:192.168.0.48:9100``...). Used to recognise it when it is
    #: connected again.
    device_key: str = ""
    description: str = ""
    serial: str = ""
    location: str = ""
    owner: str = ""
    notes: str = ""
    #: File name of the photo inside the printer folder, empty when none.
    photo: str = ""
    #: Author, licence and source of a photo found online, empty otherwise.
    photo_credit: str = ""
    added: str = field(default_factory=_now_iso)
    updated: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FleetPrinter:
        known = {f.name for f in fields(cls)}
        values = {key: str(value) for key, value in data.items() if key in known}
        if not values.get("slug") or not values.get("name"):
            raise FleetError("a printer record needs a slug and a name")
        return cls(**values)


class Fleet:
    """The registered printers, stored as one folder each."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root

    @property
    def root(self) -> Path:
        root = self._root if self._root is not None else printers_dir()
        root.mkdir(parents=True, exist_ok=True)
        return root

    # ------------------------------------------------------------ queries

    def folder(self, slug: str) -> Path:
        return self.root / slug

    def backups_folder(self, slug: str) -> Path:
        path = self.folder(slug) / BACKUPS_NAME
        path.mkdir(parents=True, exist_ok=True)
        return path

    def documentation_folder(self, slug: str) -> Path:
        path = self.folder(slug) / DOCUMENTATION_NAME
        path.mkdir(parents=True, exist_ok=True)
        return path

    def documents(self, slug: str) -> list[Path]:
        """The documents of a printer: the technical sheet first, then by name."""
        folder = self.folder(slug) / DOCUMENTATION_NAME
        if not folder.is_dir():
            return []
        files = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")]
        return sorted(files, key=lambda p: (not p.name.lower().startswith("fiche"), p.name.lower()))

    def photo_file(self, printer: FleetPrinter) -> Path | None:
        if not printer.photo:
            return None
        path = self.folder(printer.slug) / Path(printer.photo).name
        return path if path.is_file() else None

    def printers(self) -> list[FleetPrinter]:
        """Every registered printer, by name. A broken record is skipped."""
        printers: list[FleetPrinter] = []
        for record in sorted(self.root.glob(f"*/{RECORD_NAME}")):
            if record.parent.name.startswith("_"):
                continue
            try:
                data = json.loads(record.read_text(encoding="utf-8"))
                printers.append(FleetPrinter.from_dict(data))
            except (OSError, ValueError, FleetError):
                continue
        return sorted(printers, key=lambda p: p.name.lower())

    def get(self, slug: str) -> FleetPrinter | None:
        return next((p for p in self.printers() if p.slug == slug), None)

    def find_by_device(self, device_key: str) -> FleetPrinter | None:
        if not device_key:
            return None
        return next((p for p in self.printers() if p.device_key == device_key), None)

    def backups(self, slug: str) -> list[Path]:
        """The backup copies of a printer, newest first."""
        folder = self.folder(slug) / BACKUPS_NAME
        if not folder.is_dir():
            return []
        files = [p for p in folder.iterdir() if p.is_file()]
        return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)

    # ------------------------------------------------------------ changes

    def _unique_slug(self, name: str) -> str:
        base = slugify(name)
        slug = base
        index = 2
        while self.folder(slug).exists():
            slug = f"{base}-{index}"
            index += 1
        return slug

    def register(self, name: str, **details: str) -> FleetPrinter:
        """Create the folder and the record of a new printer."""
        name = name.strip()
        if not name:
            raise FleetError("a printer needs a name")
        printer = FleetPrinter(slug=self._unique_slug(name), name=name, **details)
        self.backups_folder(printer.slug)
        self._write(printer)
        return printer

    def update(self, printer: FleetPrinter) -> FleetPrinter:
        if not self.folder(printer.slug).is_dir():
            raise FleetError(f"unknown printer: {printer.slug}")
        if not printer.name.strip():
            raise FleetError("a printer needs a name")
        printer.updated = _now_iso()
        self._write(printer)
        return printer

    def add_backup(self, slug: str, source: Path) -> Path:
        """File a copy of a backup in the printer's folder."""
        if not self.folder(slug).is_dir():
            raise FleetError(f"unknown printer: {slug}")
        target = self.backups_folder(slug) / source.name
        if target.resolve() != source.resolve():
            shutil.copy2(source, target)
        return target

    def set_photo(self, printer: FleetPrinter, source: Path, *, credit: str = "") -> Path:
        """Copy a picture of the machine into its folder (replaces the previous one).

        ``credit`` names the author and licence of a picture found online;
        it is printed under the photo on the technical sheet.
        """
        suffix = source.suffix.lower()
        if suffix not in PHOTO_SUFFIXES:
            raise FleetError(f"unsupported picture format: {suffix or '?'}")
        size = source.stat().st_size
        if size == 0 or size > MAX_PHOTO_BYTES:
            raise FleetError("the picture is empty or too large (25 MB at most)")
        folder = self.folder(printer.slug)
        if not folder.is_dir():
            raise FleetError(f"unknown printer: {printer.slug}")
        target = folder / f"{PHOTO_NAME}{suffix}"
        for old in folder.glob(f"{PHOTO_NAME}.*"):
            if old != target:
                old.unlink()
        if target.resolve() != source.resolve():
            shutil.copy2(source, target)
        printer.photo = target.name
        printer.photo_credit = credit
        self.update(printer)
        return target

    def add_document(self, slug: str, source: Path) -> Path:
        """Copy a manual or a service note into the printer's documentation."""
        suffix = source.suffix.lower()
        if suffix not in DOCUMENT_SUFFIXES:
            raise FleetError(f"unsupported document format: {suffix or '?'}")
        size = source.stat().st_size
        if size == 0 or size > MAX_DOCUMENT_BYTES:
            raise FleetError("the document is empty or too large (200 MB at most)")
        if not self.folder(slug).is_dir():
            raise FleetError(f"unknown printer: {slug}")
        target = self.documentation_folder(slug) / source.name
        if target.resolve() != source.resolve():
            shutil.copy2(source, target)
        return target

    def export_zip(self, slug: str, destination: Path) -> Path:
        """Pack the whole printer folder into one ZIP, to hand over or archive."""
        folder = self.folder(slug)
        if not folder.is_dir():
            raise FleetError(f"unknown printer: {slug}")
        destination.mkdir(parents=True, exist_ok=True)
        base = destination / f"{slug}-{time.strftime('%Y%m%d-%H%M%S')}"
        return Path(shutil.make_archive(str(base), "zip", root_dir=folder.parent, base_dir=slug))

    def forget(self, slug: str) -> Path:
        """Take a printer off the list; its folder is archived, not deleted."""
        folder = self.folder(slug)
        if not folder.is_dir():
            raise FleetError(f"unknown printer: {slug}")
        archives = self.root / ARCHIVES_NAME
        archives.mkdir(parents=True, exist_ok=True)
        target = archives / f"{slug}-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.move(str(folder), str(target))
        return target

    def _write(self, printer: FleetPrinter) -> None:
        record = self.folder(printer.slug) / RECORD_NAME
        temporary = record.with_suffix(".json.tmp")
        temporary.write_bytes(
            (json.dumps(printer.to_dict(), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        )
        temporary.replace(record)
