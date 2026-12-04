# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Restoring a dated maintenance-memory backup.

"Flashing the BIOS" in the vocabulary of printer repair means writing the
maintenance memory (the EEPROM/NVRAM image) back into the machine. This is
different from flashing a vendor firmware image: no executable code is sent,
only the cells the tool already knows how to read and write.

The operation is deliberately narrow:

* only the cells the model profile tracks are written;
* every write must be acknowledged, then read back;
* a fresh dated backup is taken before the write;
* live mode must be armed for the same machine;
* the result, including every mismatch, is journaled.

Nothing here decides whether the operation is allowed: the session and the
safety policy do that. This module only carries the result.
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["RestoreOutcome", "RestoreResult"]


@dataclass(frozen=True)
class RestoreResult:
    """What the driver managed to write, and what it could not confirm."""

    written: tuple[int, ...] = ()
    failed: tuple[str, ...] = ()
    message: str = ""

    @property
    def ok(self) -> bool:
        return not self.failed


@dataclass
class RestoreOutcome:
    """The full result of a restore, including the safety backup."""

    applied: bool
    result: RestoreResult = field(default_factory=RestoreResult)
    #: Dated backup taken immediately before the restore.
    pre_backup_path: str = ""
    #: Date of the backup being restored.
    backup_date: str = ""
    message: str = ""

    @property
    def written_count(self) -> int:
        return len(self.result.written)

    @property
    def failed_count(self) -> int:
        return len(self.result.failed)
