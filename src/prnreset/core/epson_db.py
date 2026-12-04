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

Two databases are loaded and merged:

``resources/db/epson.json``
    The primary database, merged and cross-validated by the upstream
    ``epson-waste-reset`` project (1 271 models).

``resources/db/epson-ezreset.json``
    The parameters imported from the ``ez-reset`` device catalogue (about
    900 models, of which several hundred are new). Each model keeps the
    name of the source it comes from, so that a disagreement between the
    two can always be traced.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

__all__ = [
    "ComparisonReport",
    "EpsonCounterProfile",
    "EpsonModelDatabase",
    "EpsonModelProfile",
    "EpsonUsageProfile",
    "database",
    "load_database",
    "normalize_model_name",
]

DB_PATH = Path(__file__).resolve().parent.parent / "resources" / "db" / "epson.json"

#: The parameters imported from the ``ez-reset`` device catalogue.
EZRESET_DB_PATH = Path(__file__).resolve().parent.parent / "resources" / "db" / "epson-ezreset.json"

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

    ``filter_note`` keeps the ``<filter>`` element of the upstream
    catalogue, when the counter has one. It describes how a cell shared
    with another counter is split (a nibble mask, for instance). **No
    upstream reader applies it** — the reference generator only copies it
    into its output, and the value is then assembled from the whole cell.
    It is kept here as documentation of the upstream catalogue, and it is
    never used to compute a value.
    """

    id: str
    addresses: tuple[int, ...]
    divider: float | None = None
    filter_note: str | None = None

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
class EpsonUsageProfile:
    """One usage counter of a model.

    Unlike the waste counters, usage counters are assembled as a big-endian
    integer **in the order the addresses are listed**. This convention was
    checked against the XP-700: ``[99, 98, 97, 96]`` gives 57 052 print
    passes, while the reversed order gives an implausible 3.7 billion.
    """

    id: str
    addresses: tuple[int, ...]
    unit: str | None = None

    def decode(self, cells: dict[int, int]) -> int:
        raw = bytes((cells.get(address, 0) & 0xFF) for address in self.addresses)
        return int.from_bytes(raw, "big")


@dataclass(frozen=True)
class EpsonModelProfile:
    """The maintenance parameters of one Epson model."""

    name: str
    read_key: bytes
    write_key: bytes
    reset: dict[int, int] = field(default_factory=dict)
    counters: tuple[EpsonCounterProfile, ...] = ()
    source: str = "unknown"
    #: Completion step: after the reset, these cells are masked.
    #:
    #: Some models keep an overflow flag next to the counters. Zeroing the
    #: counters is not enough: the flag has to be cleared as well. The
    #: value of the cell is read again after the reset and masked with
    #: ``value & mask``, so that the bits that belong to another state are
    #: preserved.
    commit: dict[int, int] = field(default_factory=dict)
    #: Name of the series the model belongs to, when the source says so.
    group: str = ""
    #: Usage counters of the model (print passes, scans, cleanings...).
    #: Filled from the curated catalogue in :mod:`prnreset.core.epson_usage`.
    usage: tuple[EpsonUsageProfile, ...] = ()

    @property
    def tracked_addresses(self) -> tuple[int, ...]:
        """Every EEPROM cell this model touches, sorted.

        This is exactly what a backup must capture: the cells that will be
        read and the cells that will be written.
        """
        addresses = set(self.reset)
        addresses.update(self.commit)
        for counter in self.counters:
            addresses.update(counter.addresses)
        for usage in self.usage:
            addresses.update(usage.addresses)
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

    @property
    def counter_ids(self) -> tuple[str, ...]:
        """The identifiers of the counters of the model, in order."""
        return tuple(counter.id for counter in self.counters)


@dataclass(frozen=True)
class ComparisonReport:
    """The result of comparing two maintenance databases.

    Two independent catalogues describe the same printers. The report tells
    how often they agree, and lists the models where they do not: a
    disagreement is not a bug, but it must never be silent.

    The counters are compared at two levels, because the two catalogues do
    not always cut them the same way:

    ``cells_match``
        The two descriptions use the same EEPROM cells.

    ``layout_match``
        They use the same cells, cut into the same counters, in the same
        order and with the same divider.
    """

    compared: int = 0
    read_key_match: int = 0
    write_key_match: int = 0
    reset_match: int = 0
    reset_subset: int = 0
    cells_match: int = 0
    layout_match: int = 0
    only_in_first: int = 0
    only_in_second: int = 0
    disagreements: tuple[str, ...] = ()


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

    # -------------------------------------------------------------- merging

    def merged_with(self, other: EpsonModelDatabase) -> EpsonModelDatabase:
        """Merge two databases, the first one winning.

        The models are matched by their **exact name**: two printers whose
        names only normalise to the same thing (``BX305FW`` and
        ``BX305FW+``) are two different printers, and neither may hide the
        other.

        The parameters of a model described by both databases are combined
        rather than picked:

        * the read key, the write key and the reset map come from the
          first database: the two catalogues agree on the keys for every
          single model, and the first database resets a superset of the
          cells;
        * the counters come from the description that covers **more
          cells**; on a tie, the description that knows the full scale of
          more counters wins; on a tie on both, the first database wins. A
          counter of the first database that has no divider — no full
          scale — borrows it from the second one when both describe the
          very same cells.
        """
        profiles = dict(self._profiles)
        for name, profile in other._profiles.items():
            profiles[name] = _merge_profiles(profiles.get(name), profile)
        return EpsonModelDatabase(profiles)

    def with_usage(self) -> EpsonModelDatabase:
        """Attach the curated usage counters to every model that has some.

        The merged upstream database carries no statistics, so the usage
        addresses come from :mod:`prnreset.core.epson_usage`, which only
        lists models verified on real hardware. A model without curated
        usage keeps an empty tuple and reports "not available" instead of
        an invented number.
        """
        from prnreset.core.epson_usage import usage_for

        profiles: dict[str, EpsonModelProfile] = {}
        for name, profile in self._profiles.items():
            specs = profile.usage or usage_for(name)
            profiles[name] = replace(profile, usage=specs) if specs else profile
        return EpsonModelDatabase(profiles)

    # ----------------------------------------------------------- comparison

    def compare(self, other: EpsonModelDatabase) -> ComparisonReport:
        """Compare two databases model by model.

        The models are paired on their exact name first, and on their
        normalised name afterwards, which is how a printer-reported name is
        matched to a profile. Every parameter that could make a reset
        write the wrong bytes is compared: the read key, the write key,
        the reset map and the cells of the counters.
        """
        pairs, only_first, only_second = self._pair_with(other)

        read_key_match = 0
        write_key_match = 0
        reset_match = 0
        reset_subset = 0
        cells_match = 0
        layout_match = 0
        disagreements: list[str] = []

        for mine, theirs in pairs:
            if mine.read_key == theirs.read_key:
                read_key_match += 1
            else:
                disagreements.append(
                    f"{mine.name}: read key differs "
                    f"({mine.read_key.hex()} vs {theirs.read_key.hex()})"
                )

            if mine.write_key == theirs.write_key:
                write_key_match += 1
            else:
                disagreements.append(
                    f"{mine.name}: write key differs "
                    f"({mine.write_key.hex()} vs {theirs.write_key.hex()})"
                )

            if mine.reset == theirs.reset:
                reset_match += 1
            elif set(theirs.reset).issubset(mine.reset) and all(
                mine.reset[address] == value for address, value in theirs.reset.items()
            ):
                # The first catalogue resets more cells: a superset, not a
                # contradiction.
                reset_subset += 1
            else:
                disagreements.append(
                    f"{mine.name}: reset map differs "
                    f"({_reset_summary(mine.reset)} vs {_reset_summary(theirs.reset)})"
                )

            if _cells_match(mine.counters, theirs.counters):
                cells_match += 1
            else:
                disagreements.append(
                    f"{mine.name}: counter cells differ "
                    f"({_counter_summary(mine.counters)} vs {_counter_summary(theirs.counters)})"
                )
            if _layout_match(mine.counters, theirs.counters):
                layout_match += 1

        return ComparisonReport(
            compared=len(pairs),
            read_key_match=read_key_match,
            write_key_match=write_key_match,
            reset_match=reset_match,
            reset_subset=reset_subset,
            cells_match=cells_match,
            layout_match=layout_match,
            only_in_first=only_first,
            only_in_second=only_second,
            disagreements=tuple(disagreements),
        )

    def _pair_with(
        self, other: EpsonModelDatabase
    ) -> tuple[list[tuple[EpsonModelProfile, EpsonModelProfile]], int, int]:
        """Pair the models of two databases.

        The exact names are paired first. The models that are left are
        paired on their normalised name, which is how a printer-reported
        name is matched to a profile.
        """
        pairs: list[tuple[EpsonModelProfile, EpsonModelProfile]] = []
        used_first: set[str] = set()
        used_second: set[str] = set()

        for name in sorted(set(self._profiles) & set(other._profiles)):
            pairs.append((self._profiles[name], other._profiles[name]))
            used_first.add(name)
            used_second.add(name)

        rest_first: dict[str, EpsonModelProfile] = {}
        for name, profile in self._profiles.items():
            if name in used_first:
                continue
            rest_first.setdefault(normalize_model_name(name), profile)
        rest_second: dict[str, EpsonModelProfile] = {}
        for name, profile in other._profiles.items():
            if name in used_second:
                continue
            rest_second.setdefault(normalize_model_name(name), profile)

        for key in sorted(set(rest_first) & set(rest_second)):
            pairs.append((rest_first[key], rest_second[key]))
            used_first.add(rest_first[key].name)
            used_second.add(rest_second[key].name)

        return (
            pairs,
            len(self._profiles) - len(used_first),
            len(other._profiles) - len(used_second),
        )


def _merge_profiles(
    mine: EpsonModelProfile | None,
    theirs: EpsonModelProfile,
) -> EpsonModelProfile:
    """Combine the description of one model coming from two databases."""
    if mine is None:
        return theirs

    # The reset map of the first database is a superset of the second
    # one; the cells that only the second one knows about are kept.
    reset = dict(theirs.reset)
    reset.update(mine.reset)

    counters = mine.counters
    from_second = False
    if not counters:
        counters = theirs.counters
        from_second = True
    elif _cell_set(theirs.counters) > _cell_set(mine.counters):
        # The second description knows more cells: it is the better one.
        counters = theirs.counters
        from_second = True
    elif _cell_set(theirs.counters) == _cell_set(mine.counters) and _scaled_count(
        theirs.counters
    ) > _scaled_count(mine.counters):
        # Same cells, but the second description knows the full scale of
        # more counters: a counter without a scale cannot be reported as
        # a wear level.
        counters = theirs.counters
        from_second = True

    if not from_second:
        counters = tuple(_complete_counter(counter, theirs.counters) for counter in counters)

    source = mine.source
    if from_second and theirs.source not in source:
        source = f"{source}+{theirs.source}"

    return EpsonModelProfile(
        name=mine.name,
        read_key=mine.read_key,
        write_key=mine.write_key,
        reset=reset,
        counters=counters,
        source=source,
        commit=mine.commit or theirs.commit,
        group=mine.group or theirs.group,
        usage=mine.usage or theirs.usage,
    )


def _complete_counter(
    counter: EpsonCounterProfile,
    others: tuple[EpsonCounterProfile, ...],
) -> EpsonCounterProfile:
    """Borrow the full scale of a counter the other database describes."""
    if counter.divider is not None:
        return counter
    for other in others:
        if other.addresses == counter.addresses and other.divider is not None:
            return replace(counter, divider=other.divider)
    return counter


def _scaled_count(counters: tuple[EpsonCounterProfile, ...]) -> int:
    """How many counters know their full scale."""
    return sum(1 for counter in counters if counter.divider is not None)


def _cell_set(counters: tuple[EpsonCounterProfile, ...]) -> frozenset[int]:
    """Every EEPROM cell a list of counters uses."""
    return frozenset(address for counter in counters for address in counter.addresses)


def _cells_match(
    mine: tuple[EpsonCounterProfile, ...],
    theirs: tuple[EpsonCounterProfile, ...],
) -> bool:
    """Tell whether two counter descriptions use the same cells."""
    return _cell_set(mine) == _cell_set(theirs)


def _layout_match(
    mine: tuple[EpsonCounterProfile, ...],
    theirs: tuple[EpsonCounterProfile, ...],
) -> bool:
    """Tell whether two counter descriptions agree on everything.

    The order of the cells matters: the value is assembled from the
    reversed list, so two counters made of the same cells in a different
    order do not hold the same value.
    """
    if len(mine) != len(theirs):
        return False
    for left, right in zip(mine, theirs, strict=True):
        if left.addresses != right.addresses:
            return False
        if left.divider is None or right.divider is None:
            if left.divider != right.divider:
                return False
        elif abs(left.divider - right.divider) > 0.01:
            return False
    return True


def _reset_summary(reset: dict[int, int]) -> str:
    """Summarise a reset map, for the comparison report."""
    return f"{len(reset)} cells: " + ",".join(
        f"{address}={value}" for address, value in sorted(reset.items())
    )


def _counter_summary(counters: tuple[EpsonCounterProfile, ...]) -> str:
    """Summarise the cells of a counter list, for the comparison report."""
    return ", ".join(
        f"{counter.id}[{','.join(str(address) for address in counter.addresses)}]"
        for counter in counters
    )


def _parse(document: dict) -> dict[str, EpsonModelProfile]:
    profiles: dict[str, EpsonModelProfile] = {}
    for name, entry in document.get("models", {}).items():
        try:
            read_key = bytes.fromhex(entry["read_key"])
            write_key = bytes.fromhex(entry["write_key"])
            reset = {int(address): int(value) for address, value in entry.get("reset", {}).items()}
            commit = {int(address): int(mask) for address, mask in entry.get("commit", {}).items()}
            counters = tuple(
                EpsonCounterProfile(
                    id=counter["id"],
                    addresses=tuple(int(a) for a in counter["addresses"]),
                    divider=counter.get("divider"),
                    filter_note=counter.get("filter"),
                )
                for counter in entry.get("counters", [])
            )
            usage = tuple(
                EpsonUsageProfile(
                    id=counter["id"],
                    addresses=tuple(int(a) for a in counter["addresses"]),
                    unit=counter.get("unit"),
                )
                for counter in entry.get("usage", [])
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
            commit=commit,
            group=entry.get("group", ""),
            usage=usage,
        )
    return profiles


def load_database(path: Path) -> EpsonModelDatabase:
    """Load one maintenance database from disk.

    A missing file gives an empty database rather than an error: a
    contributor who does not ship the imported catalogue still gets a
    working application.
    """
    if not path.exists():
        return EpsonModelDatabase({})
    document = json.loads(path.read_text(encoding="utf-8"))
    return EpsonModelDatabase(_parse(document))


@lru_cache(maxsize=1)
def database() -> EpsonModelDatabase:
    """Load the bundled Epson databases and merge them (cached).

    The primary database wins: it has been cross-validated upstream. The
    imported catalogue only fills the gaps.
    """
    primary = load_database(DB_PATH)
    secondary = load_database(EZRESET_DB_PATH)
    return primary.merged_with(secondary).with_usage()
