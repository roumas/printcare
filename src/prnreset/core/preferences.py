# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""User preferences that must survive a restart.

Only settings that change how the tool reads a printer live here. Anything that
changes what the tool *writes* stays in the safety policy and is never persisted:
a restart must always come back in dry-run mode.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from prnreset.core.paths import user_data_dir

__all__ = ["Preferences", "load_preferences", "save_preferences"]

#: File name under the user data directory.
PREFERENCES_NAME = "preferences.json"


@dataclass
class Preferences:
    """Settings the operator chose once and expects to keep."""

    #: When true, the tool does not read ink levels and does not treat a
    #: cartridge warning as a fault. Useful for a printer fitted with
    #: third-party cartridges that the vendor firmware reports as unknown.
    ignore_cartridge_detection: bool = False
    #: Show the technician pages and menus (firmware, live mode, raw
    #: memory). Display only: it never arms anything, and a restart still
    #: comes back in dry-run mode.
    technician_mode: bool = False
    #: Show the developer page (exchanges, simulated printer, versions).
    #: It gives no right to write: live mode stays the technician's.
    developer_mode: bool = False

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> Preferences:
        return cls(
            ignore_cartridge_detection=bool(data.get("ignore_cartridge_detection", False)),
            technician_mode=bool(data.get("technician_mode", False)),
            developer_mode=bool(data.get("developer_mode", False)),
        )


def _path(path: Path | None = None) -> Path:
    return path or (user_data_dir() / PREFERENCES_NAME)


def load_preferences(path: Path | None = None) -> Preferences:
    """Read the preferences, falling back to the defaults on any error."""
    target = _path(path)
    if not target.exists():
        return Preferences()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return Preferences()
    if not isinstance(data, dict):
        return Preferences()
    return Preferences.from_dict(data)


def save_preferences(preferences: Preferences, path: Path | None = None) -> Path:
    """Write the preferences atomically, so a crash cannot truncate them."""
    target = _path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(preferences.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(target)
    return target
