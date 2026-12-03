# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""What a reset would change, before anything is written.

The counters page has to answer two questions before a write: *what does
the printer's maintenance memory hold right now*, and *what would a reset
change*. The first is the raw storage dump (the "BIOS" of the machine, in
the vocabulary of the repair forums); the second is a plan built from the
manifest and, when the driver knows it, from the model's reset map.

Nothing here writes. A plan is computed from a read-only dump, so it can
be shown in dry-run mode and compared with the next dump after a reset.
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["CellChange", "CounterProposal", "MaintenancePlan"]


@dataclass(frozen=True)
class CellChange:
    """One byte of maintenance memory a reset would overwrite."""

    address: int
    before: int | None
    after: int
    #: ``reset`` for a counter cell, ``flag`` for an overflow flag,
    #: ``write`` for a manifest-declared write.
    reason: str = "reset"

    @property
    def changed(self) -> bool:
        return self.before is not None and self.before != self.after


@dataclass(frozen=True)
class CounterProposal:
    """A counter's current value and the value a reset would give it."""

    counter_id: str
    kind: str
    current: int | float | str | None
    proposed: int | float | str | None
    writable: bool = False


@dataclass
class MaintenancePlan:
    """The read-only dump of one printer and the reset it implies."""

    model: str = ""
    #: Address of ``payload[0]`` in the printer's memory.
    base: int = 0
    payload: bytes = b""
    changes: tuple[CellChange, ...] = ()
    counters: tuple[CounterProposal, ...] = ()
    #: Whether the driver could read the raw maintenance memory at all.
    storage_available: bool = False
    #: Why the memory could not be read, when it could not.
    reason: str = ""
    #: Extra facts about the dump, for the interface.
    notes: dict[str, str] = field(default_factory=dict)

    @property
    def effective_changes(self) -> tuple[CellChange, ...]:
        """The cells whose value would actually change."""
        return tuple(change for change in self.changes if change.changed)

    @property
    def changed_count(self) -> int:
        return len(self.effective_changes)

    @property
    def proposed_counters(self) -> tuple[CounterProposal, ...]:
        """Counters a reset would move to another value."""
        return tuple(
            proposal
            for proposal in self.counters
            if proposal.proposed is not None and proposal.proposed != proposal.current
        )
