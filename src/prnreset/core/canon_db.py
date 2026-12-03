# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors
#
# The maintenance parameters used here come from the open-source projects
# listed in NOTICE.md.

"""Canon maintenance database.

Canon printers do not expose their waste-ink counter over a documented
protocol. What a repairer needs first is the **physical procedure** that
puts the printer into service mode: a specific sequence of buttons, a
specific number of taps, and a specific LED behaviour that tells whether the
sequence was registered.

This module holds that knowledge in a machine-readable form:

``resources/db/canon.json``
    The service-mode procedure of each Canon family, in French and in
    English, and the vendor protocol capabilities the upstream catalogue
    advertises for each model (the cipher *method*, the firmware range, and
    the list of operations the vendor tool supports).

The database is **documentation**, not a write path. The Canon vendor
protocol is obfuscated and the absorber counter register has not been
identified in a portable way, so this project cannot read the counter back
after a write — and a reset it cannot verify is a reset it does not perform.
See ``docs/research/canon-service-mode.md`` for the details.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

__all__ = [
    "CanonModelDatabase",
    "CanonModelProfile",
    "CanonProcedure",
    "database",
    "load_database",
    "normalize_canon_name",
]

DB_PATH = Path(__file__).resolve().parent.parent / "resources" / "db" / "canon.json"

#: Words that carry no information when matching a printer's model name.
_NOISE_WORDS = ("canon", "series", "printer")


def normalize_canon_name(name: str) -> str:
    """Reduce a model or series name to a comparable key.

    ``G6000 series``, ``G6000`` and ``canon.g6000-series`` all normalize to
    ``g6000``: the brand and the series word carry no information for a
    lookup.
    """
    text = name.lower()
    for word in _NOISE_WORDS:
        text = re.sub(rf"\b{re.escape(word)}\b", " ", text)
    return re.sub(r"[^a-z0-9]+", "", text)


@dataclass(frozen=True)
class CanonProcedure:
    """The service-mode entry procedure of one Canon family.

    ``steps`` holds the ordered physical actions, one localized mapping per
    action (``{"fr": ..., "en": ...}``). ``warnings`` holds what the
    manufacturer states about a wrong execution — a wrong number of taps
    starts a mode that looks like service mode but does not answer service
    commands.

    ``source_text_en`` and ``source_text_ru`` keep the upstream wording, so
    that the transcription can be compared with its source.
    """

    slug: str
    family: str
    taps: int
    hold: str
    tap: str
    steps: tuple[dict[str, str], ...] = ()
    warnings: tuple[dict[str, str], ...] = ()
    source_text_en: tuple[str, ...] = ()
    source_text_ru: tuple[str, ...] = ()

    def step(self, index: int, language: str = "en") -> str:
        """Return one step in the requested language."""
        if index < 0 or index >= len(self.steps):
            return ""
        step = self.steps[index]
        return step.get(language) or step.get("en", "")


@dataclass(frozen=True)
class CanonModelProfile:
    """What the database knows about one Canon series.

    ``procedure`` is the slug of the service-mode procedure to follow.
    ``method`` is the cipher method of the vendor protocol, ``min``/``max``
    the firmware range it applies to, and ``support`` the list of
    operations the vendor tool advertises for the series
    (``query``, ``waste:common``, ``waste:black``…).
    """

    name: str
    display_name: str
    procedure: str
    method: int | None = None
    min: int | None = None
    max: int | None = None
    support: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    source: str = "unknown"

    @property
    def series(self) -> str:
        """The series the model belongs to, without the ``series`` word."""
        return self.name.removesuffix(" series")


@dataclass
class CanonModelDatabase:
    """In-memory index of the Canon service-mode database."""

    profiles: dict[str, CanonModelProfile] = field(default_factory=dict)
    procedures: dict[str, CanonProcedure] = field(default_factory=dict)
    #: The vendor operations, keyed by ``waste:common``, ``query:normal``…
    #: Each one is a *selector* followed by a *clear*.
    functions: dict[str, dict[str, str]] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.profiles)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self.profiles))

    def get(self, name: str) -> CanonModelProfile | None:
        """Return the profile of an exact series name."""
        return self.profiles.get(name)

    def procedure(self, slug: str) -> CanonProcedure | None:
        """Return a service-mode procedure by its slug."""
        return self.procedures.get(slug)

    def resolve(self, query: str) -> CanonModelProfile | None:
        """Find the profile of a series, however it is written.

        The lookup accepts the series name (``G6000 series``), the series
        name without its suffix (``G6000``), and the documented aliases of
        a model that belongs to the series (``G6020``).
        """
        needle = normalize_canon_name(query)
        if not needle:
            return None
        for profile in self.profiles.values():
            if normalize_canon_name(profile.name) == needle:
                return profile
        for profile in self.profiles.values():
            for alias in profile.aliases:
                if normalize_canon_name(alias) == needle:
                    return profile
        return None

    def search(self, query: str) -> list[CanonModelProfile]:
        """Return every profile whose name contains ``query``."""
        needle = query.strip().lower()
        if not needle:
            return []
        return [
            profile
            for name, profile in sorted(self.profiles.items())
            if needle in name.lower() or needle in profile.display_name.lower()
        ]


def _parse(
    document: dict,
) -> tuple[
    dict[str, CanonModelProfile],
    dict[str, CanonProcedure],
    dict[str, dict[str, str]],
]:
    procedures: dict[str, CanonProcedure] = {}
    for slug, entry in document.get("procedures", {}).items():
        procedures[slug] = CanonProcedure(
            slug=slug,
            family=entry.get("family", slug),
            taps=int(entry.get("taps", 0)),
            hold=entry.get("hold", ""),
            tap=entry.get("tap", ""),
            steps=tuple(entry.get("steps", [])),
            warnings=tuple(entry.get("warnings", [])),
            source_text_en=tuple(entry.get("source_text_en", [])),
            source_text_ru=tuple(entry.get("source_text_ru", [])),
        )

    profiles: dict[str, CanonModelProfile] = {}
    for name, entry in document.get("models", {}).items():
        profiles[name] = CanonModelProfile(
            name=name,
            display_name=entry.get("display_name", name),
            procedure=entry.get("procedure", ""),
            method=entry.get("method"),
            min=entry.get("min"),
            max=entry.get("max"),
            support=tuple(entry.get("support", [])),
            aliases=tuple(entry.get("aliases", [])),
            source=entry.get("source", "unknown"),
        )

    functions = {label: dict(entry) for label, entry in document.get("functions", {}).items()}
    return profiles, procedures, functions


def load_database(path: Path) -> CanonModelDatabase:
    """Load the Canon database from disk.

    A missing file gives an empty database rather than an error: a
    contributor who does not ship the imported catalogue still gets a
    working application.
    """
    if not path.exists():
        return CanonModelDatabase()
    document = json.loads(path.read_text(encoding="utf-8"))
    profiles, procedures, functions = _parse(document)
    return CanonModelDatabase(profiles=profiles, procedures=procedures, functions=functions)


@lru_cache(maxsize=1)
def database() -> CanonModelDatabase:
    """Load the bundled Canon database (cached)."""
    return load_database(DB_PATH)
