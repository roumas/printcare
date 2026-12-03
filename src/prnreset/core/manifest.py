# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Manifest loading and the model registry.

Manifests are YAML files. Bundled ones live in ``prnreset/resources/manifests``;
users can add or override manifests in the per-user manifest directory.

Override rules
--------------
* A user file with the same ``id`` as a bundled file replaces it.
* A user file whose filename starts with ``_`` is ignored (private sandbox).
* Malformed files are reported, never silently skipped.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import ValidationError

from prnreset.core.models import PrinterManifest
from prnreset.core.paths import bundled_manifest_dir, community_db_path, user_manifest_dir


class ManifestError(Exception):
    """Raised when a manifest file cannot be loaded or validated."""


@dataclass
class ManifestLoadReport:
    loaded: list[str] = field(default_factory=list)
    overridden: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass
class Registry:
    """In-memory index of every known printer model."""

    manifests: dict[str, PrinterManifest] = field(default_factory=dict)
    report: ManifestLoadReport = field(default_factory=ManifestLoadReport)

    def get(self, manifest_id: str) -> PrinterManifest | None:
        return self.manifests.get(manifest_id)

    def require(self, manifest_id: str) -> PrinterManifest:
        manifest = self.manifests.get(manifest_id)
        if manifest is None:
            raise ManifestError(f"unknown manifest id: {manifest_id!r}")
        return manifest

    def all(self) -> list[PrinterManifest]:
        return sorted(self.manifests.values(), key=lambda m: (m.brand, m.model))

    def by_brand(self, brand: str) -> list[PrinterManifest]:
        return [m for m in self.all() if m.brand.lower() == brand.lower()]

    def brands(self) -> list[str]:
        return sorted({m.brand for m in self.manifests.values()})

    def match(self, query: str) -> list[PrinterManifest]:
        """Fuzzy lookup by id, model, display name or alias.

        Matching is case-insensitive and tolerates separators so that
        ``et 2750``, ``ET-2750`` and ``et_2750`` all match.
        """
        needle = _normalize(query)
        if not needle:
            return []
        exact: list[PrinterManifest] = []
        loose: list[PrinterManifest] = []
        for manifest in self.all():
            candidates = {
                _normalize(manifest.id),
                _normalize(manifest.model),
                _normalize(manifest.display_name),
                *(_normalize(a) for a in manifest.aliases),
            }
            if needle in candidates:
                exact.append(manifest)
            elif any(needle in c for c in candidates if c):
                loose.append(manifest)
        return exact + loose

    def resolve(self, query: str) -> PrinterManifest | None:
        """Find the manifest of a model, falling back to the databases.

        A YAML manifest always wins: the generated ones only exist so that
        the models of the maintenance databases are usable even when nobody
        has described them by hand yet.

        A manifest identifier (``epson.l3150``, ``canon.g6000-series``) is
        accepted as well as a model name.
        """
        matches = self.match(query)
        if matches:
            return matches[0]

        from prnreset.core.canon_manifest import canon_manifest
        from prnreset.core.epson_manifest import epson_manifest

        found = epson_manifest(query) or canon_manifest(query)
        if found is not None:
            return found
        return self.resolve_id(query)

    def resolve_id(self, manifest_id: str) -> PrinterManifest | None:
        """Return a manifest by identifier, generating it when needed.

        The models of the Epson maintenance database and the Canon series of
        the service-mode database have an identifier (``epson.l3150``,
        ``canon.g6000-series``) but no YAML file: they are generated on
        demand so that they can be addressed like any other manifest.
        """
        manifest = self.manifests.get(manifest_id)
        if manifest is not None:
            return manifest

        from prnreset.core.canon_manifest import generated_manifest as canon_generated
        from prnreset.core.epson_manifest import generated_manifest as epson_generated

        return epson_generated(manifest_id) or canon_generated(manifest_id)


def normalize(text: str) -> str:
    """Lower-case a text and strip every separator, for tolerant comparisons.

    ``ET-2750``, ``et 2750`` and ``ET2750`` all normalize to ``et2750``.
    """
    return "".join(ch for ch in text.lower() if ch.isalnum())


def model_slug(name: str) -> str:
    """Turn a model name into a stable identifier fragment.

    The fragment has to be unique for each model: ``BX305FW`` and
    ``BX305FW+`` are two different printers, so the ``+`` is spelled out
    rather than dropped.
    """
    text = name.lower().replace("+", " plus ")
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return slug or "model"


#: Kept for the internal call sites of the module.
_normalize = normalize


def _iter_yaml_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(
        p for p in directory.rglob("*.y*ml") if p.is_file() and not p.name.startswith("_")
    )


def load_manifest_file(path: Path) -> PrinterManifest:
    """Parse and validate a single manifest file."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ManifestError(f"{path.name}: invalid YAML: {exc}") from exc
    except OSError as exc:
        raise ManifestError(f"{path.name}: cannot read: {exc}") from exc

    if not isinstance(raw, dict):
        raise ManifestError(f"{path.name}: top level must be a mapping")

    try:
        return PrinterManifest.model_validate(raw)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        raise ManifestError(f"{path.name}: {details}") from exc


def build_registry(extra_dirs: list[Path] | None = None) -> Registry:
    """Load bundled + user manifests into a :class:`Registry`."""
    registry = Registry()
    directories = [bundled_manifest_dir(), *(extra_dirs or []), user_manifest_dir()]

    for directory in directories:
        for path in _iter_yaml_files(directory):
            try:
                manifest = load_manifest_file(path)
            except ManifestError as exc:
                registry.report.errors.append((str(path), str(exc)))
                continue
            if manifest.id in registry.manifests:
                registry.report.overridden.append(manifest.id)
            else:
                registry.report.loaded.append(manifest.id)
            registry.manifests[manifest.id] = manifest

    return registry


# --------------------------------------------------------------------- community


@dataclass(frozen=True)
class CommunityEntry:
    """A community-contributed observation about a printer model."""

    manifest_id: str
    author: str
    firmware: str
    result: str
    notes: str
    date: str

    @classmethod
    def from_dict(cls, data: dict) -> CommunityEntry:
        return cls(
            manifest_id=str(data.get("manifest_id", "")),
            author=str(data.get("author", "")),
            firmware=str(data.get("firmware", "")),
            result=str(data.get("result", "")),
            notes=str(data.get("notes", "")),
            date=str(data.get("date", "")),
        )


def load_community_entries(path: Path | None = None) -> list[CommunityEntry]:
    """Read the append-only community knowledge file."""
    target = path or community_db_path()
    if not target.exists():
        return []
    entries: list[CommunityEntry] = []
    with target.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(CommunityEntry.from_dict(json.loads(line)))
            except json.JSONDecodeError:
                continue
    return entries


def append_community_entry(entry: CommunityEntry, path: Path | None = None) -> None:
    """Append an entry to the community knowledge file."""
    target = path or community_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "manifest_id": entry.manifest_id,
        "author": entry.author,
        "firmware": entry.firmware,
        "result": entry.result,
        "notes": entry.notes,
        "date": entry.date,
    }
    with target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
