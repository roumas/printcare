# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Filesystem locations.

Kept in one module so that the GUI, CLI and tests agree on where data lives
and so a contributor can find every path quickly.
"""

from __future__ import annotations

import os
from pathlib import Path

from platformdirs import user_cache_dir as _platform_user_cache_dir
from platformdirs import user_data_dir as _platform_user_data_dir

APP_SLUG = "prnreset"


def user_data_dir() -> Path:
    """Writable directory for backups, manifests and the audit log."""
    override = os.environ.get("PRNRESET_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    return Path(_platform_user_data_dir(APP_SLUG, APP_SLUG, ensure_exists=True))


def user_cache_dir() -> Path:
    override = os.environ.get("PRNRESET_CACHE_DIR")
    if override:
        return Path(override).expanduser().resolve()
    return Path(_platform_user_cache_dir(APP_SLUG, APP_SLUG, ensure_exists=True))


def user_manifest_dir() -> Path:
    """User-installed manifests. Files here override bundled ones."""
    return user_data_dir() / "manifests"


def backups_dir() -> Path:
    path = user_data_dir() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def printers_dir() -> Path:
    """The fleet: one folder per registered printer, with its backups."""
    path = user_data_dir() / "printers"
    path.mkdir(parents=True, exist_ok=True)
    return path


def captures_dir() -> Path:
    path = user_cache_dir() / "captures"
    path.mkdir(parents=True, exist_ok=True)
    return path


def journal_dir() -> Path:
    """Per-printer maintenance journal, one JSONL file per machine."""
    path = user_data_dir() / "journal"
    path.mkdir(parents=True, exist_ok=True)
    return path


def journal_photos_dir() -> Path:
    """Photos attached to the machines of the journal."""
    path = journal_dir() / "photos"
    path.mkdir(parents=True, exist_ok=True)
    return path


def journal_documents_dir() -> Path:
    """Documents attached to the machines of the journal."""
    path = journal_dir() / "documents"
    path.mkdir(parents=True, exist_ok=True)
    return path


def reports_dir() -> Path:
    """Printable intervention reports."""
    path = user_data_dir() / "reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def community_db_path() -> Path:
    return user_data_dir() / "community" / "entries.jsonl"


def bundled_manifest_dir() -> Path:
    """Directory holding the manifests shipped with the package."""
    return Path(__file__).resolve().parent.parent / "resources" / "manifests"
