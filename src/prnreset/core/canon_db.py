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

from prnreset.core.canon_cipher import (
    CanonMethod,
    FunctionBlock,
    ShiftStep,
    parse_hex_bytes,
)

__all__ = [
    "CanonMethod",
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

    ``rows`` keeps the individual rows of the catalogue: a series may have
    several, each with its own cipher method and its own firmware range.
    The method that applies is the one whose range covers the firmware of
    the printer.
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
    rows: tuple[dict[str, object], ...] = ()

    @property
    def series(self) -> str:
        """The series the model belongs to, without the ``series`` word."""
        return self.name.removesuffix(" series")

    def methods(self) -> tuple[int, ...]:
        """The cipher methods the catalogue knows for this series."""
        found: list[int] = []
        for row in self.rows:
            method = row.get("method")
            if isinstance(method, int) and method not in found:
                found.append(method)
        if not found and self.method is not None:
            found.append(self.method)
        return tuple(found)

    def method_for_firmware(self, firmware: int | None) -> int | None:
        """The cipher method that applies to a firmware version.

        The firmware range of a row is compared as a number, the way the
        catalogue writes it (``0x2040`` is 8256).
        """
        if firmware is None:
            return self.method
        for row in self.rows:
            method = row.get("method")
            minimum = row.get("min")
            maximum = row.get("max")
            if not isinstance(method, int):
                continue
            if isinstance(minimum, int) and firmware < minimum:
                continue
            if isinstance(maximum, int) and firmware > maximum:
                continue
            return method
        return self.method


@dataclass
class CanonModelDatabase:
    """In-memory index of the Canon service-mode database."""

    profiles: dict[str, CanonModelProfile] = field(default_factory=dict)
    procedures: dict[str, CanonProcedure] = field(default_factory=dict)
    #: The vendor operations, keyed by ``waste:common``, ``query:normal``…
    #: Each one is a *selector* followed by a *clear*.
    functions: dict[str, dict[str, str]] = field(default_factory=dict)
    #: The cipher tables of each method, keyed by the method number the
    #: ``<printers>`` rows refer to.
    methods: dict[int, CanonMethod] = field(default_factory=dict)
    #: The command prefixes of the maintenance protocol, keyed by command
    #: name (``set_session``, ``get_keyword``…). The ``:action`` entries
    #: hold the direction of the command.
    commands: dict[str, bytes] = field(default_factory=dict)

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

    def method(self, number: int | None) -> CanonMethod | None:
        """Return the cipher tables of a method, by its number."""
        if number is None:
            return None
        return self.methods.get(number)

    def method_of(self, name: str) -> CanonMethod | None:
        """Return the cipher tables of the method a series uses."""
        profile = self.get(name)
        if profile is None:
            return None
        return self.method(profile.method)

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
    dict[int, CanonMethod],
    dict[str, bytes],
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
            rows=tuple(dict(row) for row in entry.get("rows", [])),
        )

    functions = {label: dict(entry) for label, entry in document.get("functions", {}).items()}
    methods = _parse_methods(document.get("methods", {}))
    commands = {
        name: parse_hex_bytes(prefix)
        for name, prefix in document.get("commands", {}).items()
        if not name.endswith(":action")
    }
    return profiles, procedures, functions, methods, commands


def _parse_methods(raw: dict) -> dict[int, CanonMethod]:
    """Build the cipher tables of each method of the catalogue."""
    methods: dict[int, CanonMethod] = {}
    for key, entry in raw.items():
        try:
            number = int(key)
        except (TypeError, ValueError):
            continue

        keyword = entry.get("keyword", {})
        command = entry.get("command", {})

        shift: tuple[tuple[tuple[ShiftStep, ...], ...], ...] = tuple(
            tuple(
                tuple(
                    ShiftStep(sign=action.get("sign", ""), data=int(action.get("data", 0)))
                    for action in program
                )
                for program in array
            )
            for array in command.get("shift", [])
        )

        blocks: dict[int, FunctionBlock] = {}
        for code, block in entry.get("functor_functions", {}).items():
            try:
                block_code = int(str(code), 0)
            except (TypeError, ValueError):
                continue
            blocks[block_code] = FunctionBlock(
                code=block_code,
                special=parse_hex_bytes(block.get("special", "")),
                indexes=tuple(int(token, 0) for token in block.get("indexes", [])),
            )

        methods[number] = CanonMethod(
            handler=int(entry.get("handler", number)),
            functor=int(entry.get("functor", 0)),
            keyword_codes=parse_hex_bytes(keyword.get("codes", "")),
            keyword_index=parse_hex_bytes(keyword.get("index", "")),
            keyword_value=parse_hex_bytes(keyword.get("value", "")),
            command_index=tuple(
                tuple(parse_hex_bytes(array)) for array in command.get("index", [])
            ),
            command_codes=tuple(
                tuple(parse_hex_bytes(array)) for array in command.get("codes", [])
            ),
            command_shift=shift,
            functions=blocks,
        )
    return methods


def load_database(path: Path) -> CanonModelDatabase:
    """Load the Canon database from disk.

    A missing file gives an empty database rather than an error: a
    contributor who does not ship the imported catalogue still gets a
    working application.
    """
    if not path.exists():
        return CanonModelDatabase()
    document = json.loads(path.read_text(encoding="utf-8"))
    profiles, procedures, functions, methods, commands = _parse(document)
    return CanonModelDatabase(
        profiles=profiles,
        procedures=procedures,
        functions=functions,
        methods=methods,
        commands=commands,
    )


@lru_cache(maxsize=1)
def database() -> CanonModelDatabase:
    """Load the bundled Canon database (cached)."""
    return load_database(DB_PATH)
