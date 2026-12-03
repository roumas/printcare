# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Epson maintenance parameter database.

The per-model maintenance constants for Epson inkjets — the EEPROM *read
key*, the EEPROM *write key*, the addresses of the waste counters and the
values that reset them — are too numerous to live in the YAML manifests
(there are more than 1 200 models). They live in a compact JSON database
instead, shipped in ``resources/db/epson.json``.

The database is a **derived work**; see ``NOTICE.md`` for its provenance and
licence. It is never edited by hand: ``tools/build_epson_db.py`` regenerates
it from the upstream merged database.

Two levels of data coexist in this project and it is worth keeping them
apart:

``resources/db/epson.json``
    The *protocol parameters*: keys, addresses, reset values. Machine data,
    used by the driver. Thousands of models.

``resources/manifests/``
    The *user documentation*: service-mode procedure, counter labels,
    thresholds, warnings. Human data, shown in the interface. A handful of
    models, each one carefully described.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

__all__ = [
    "EpsonCounterProfile",
    "EpsonModelDatabase",
    "EpsonModelProfile",
    "database",
    "normalize_model_name",
]

DB_PATH = Path(__file__).resolve().parent.parent / "resources" / "db" / "epson.json"

#: Words that carry no information when matching a printer's model name.
_NOISE_WORDS = ("epson", "series", "printer", "inkjet", "all-in-one")


def normalize_model_name(name: str) -> str:
    """Reduce a model name to a comparable form.

    ``"EPSON L3150 Series"``, ``"L3150"`` and ``"l 3150"`` all normalise to
    ``"L3150"``.
    """
    text = name.lower()
    for word in _NOISE_WORDS:
        text = re.sub(rf"\b{re.escape(word)}\b", " ", text)
    return re.sub(r"[^a-z0-9]+", "", text)


@dataclass(frozen=True)
class EpsonCounterProfile:
    """One waste counter of a model.

    ``addresses`` lists the EEPROM cells that make up the counter. The
    counter value is the big-endian integer built from the cells taken in
    **reverse address order**, which is the convention used by the upstream
    databases and validated against two independent sources.
    """

    id: str
    addresses: tuple[int, ...]
    divider: float | None = None

    @property
    def byte_width(self) -> int:
        return len(self.addresses)

    def decode(self, cells: dict[int, int]) -> int | float:
        """Assemble the counter value from the given EEPROM cells.

        Without a divider the result is the raw counter value. With one, the
        result is a percentage rounded to two decimals, exactly like the
        upstream implementation does.
        """
        raw = bytes((cells.get(address, 0) & 0xFF) for address in reversed(self.addresses))
        value = int.from_bytes(raw, "big")
        if self.divider:
            return round(value / self.divider, 2)
        return value


@dataclass(frozen=True)
class EpsonModelProfile:
    """The maintenance parameters of one Epson model."""

    name: str
    read_key: bytes
    write_key: bytes
    reset: dict[int, int] = field(default_factory=dict)
    counters: tuple[EpsonCounterProfile, ...] = ()
    source: str = "unknown"

    @property
    def tracked_addresses(self) -> tuple[int, ...]:
        """Every EEPROM cell this model touches, sorted.

        This is exactly what a backup must capture: the cells that will be
        read and the cells that will be written.
        """
        addresses = set(self.reset)
        for counter in self.counters:
            addresses.update(counter.addresses)
        return tuple(sorted(addresses))

    @property
    def window(self) -> tuple[int, int]:
        """The contiguous address range covered by :attr:`tracked_addresses`."""
        addresses = self.tracked_addresses
        if not addresses:
            return (0, 0)
        return (addresses[0], addresses[-1])

    def counter(self, counter_id: str) -> EpsonCounterProfile | None:
        for counter in self.counters:
            if counter.id == counter_id:
                return counter
        return None


class EpsonModelDatabase:
    """In-memory index of the Epson maintenance database."""

    def __init__(self, profiles: dict[str, EpsonModelProfile]) -> None:
        self._profiles = profiles
        #: Normalised name -> the model names that share it.
        #:
        #: Several models can share a normalised name (``BX305FW`` and
        #: ``BX305FW+`` both normalise to ``bx305fw``), so every key keeps
        #: the whole list: the index must not lose a model.
        self._normalized: dict[str, list[str]] = {}
        for name in profiles:
            self._normalized.setdefault(normalize_model_name(name), []).append(name)

    # ------------------------------------------------------------- accessors

    def __len__(self) -> int:
        return len(self._profiles)

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and self.get(name) is not None

    @property
    def names(self) -> list[str]:
        return sorted(self._profiles)

    def get(self, name: str) -> EpsonModelProfile | None:
        """Return the profile of an exact model name."""
        return self._profiles.get(name)

    def resolve(self, query: str) -> EpsonModelProfile | None:
        """Find the profile matching a printer-reported model name.

        The match is tried in decreasing order of confidence:

        1. exact name,
        2. exact match after normalisation (``"EPSON L3150 Series"``),
        3. prefix match in either direction (``"L3150"`` vs ``"L3150 Series"``).
        """
        if not query:
            return None
        profile = self._profiles.get(query)
        if profile is not None:
            return profile

        needle = normalize_model_name(query)
        if not needle:
            return None

        exact = self._normalized.get(needle)
        if exact:
            # Several models may share a normalised name: the one whose
            # spelling matches the query wins.
            lowered = query.lower()
            for name in exact:
                if name.lower() == lowered:
                    return self._profiles[name]
            return self._profiles[exact[0]]

        # Prefix match: the shortest candidate wins, so "L3150" does not get
        # swallowed by "L31501" when both exist.
        candidates = [
            (len(candidate), len(name), name)
            for candidate, names in self._normalized.items()
            for name in names
            if candidate.startswith(needle) or needle.startswith(candidate)
        ]
        if not candidates:
            return None
        candidates.sort()
        return self._profiles[candidates[0][2]]

    def search(self, query: str) -> list[EpsonModelProfile]:
        """Return every profile whose name contains ``query``."""
        needle = normalize_model_name(query)
        if not needle:
            return []
        return [
            self._profiles[name]
            for candidate, names in self._normalized.items()
            if needle in candidate
            for name in names
        ]


def _parse(document: dict) -> dict[str, EpsonModelProfile]:
    profiles: dict[str, EpsonModelProfile] = {}
    for name, entry in document.get("models", {}).items():
        try:
            read_key = bytes.fromhex(entry["read_key"])
            write_key = bytes.fromhex(entry["write_key"])
            reset = {int(address): int(value) for address, value in entry.get("reset", {}).items()}
            counters = tuple(
                EpsonCounterProfile(
                    id=counter["id"],
                    addresses=tuple(int(a) for a in counter["addresses"]),
                    divider=counter.get("divider"),
                )
                for counter in entry.get("counters", [])
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid database entry for {name!r}: {exc}") from exc
        profiles[name] = EpsonModelProfile(
            name=name,
            read_key=read_key,
            write_key=write_key,
            reset=reset,
            counters=counters,
            source=entry.get("source", "unknown"),
        )
    return profiles


@lru_cache(maxsize=1)
def database() -> EpsonModelDatabase:
    """Load the bundled Epson database (cached)."""
    if not DB_PATH.exists():
        return EpsonModelDatabase({})
    document = json.loads(DB_PATH.read_text(encoding="utf-8"))
    return EpsonModelDatabase(_parse(document))
