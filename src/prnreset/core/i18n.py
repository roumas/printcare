# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Lightweight i18n helper.

Translations live in JSON files under ``prnreset/resources/i18n``. The loader is
deliberately tiny: no code generation, no Qt dependency, so the CLI and the GUI
share the exact same strings and the same fallback behaviour.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from prnreset.core.paths import user_data_dir

DEFAULT_LANG = "fr"
FALLBACK_LANG = "en"
BUNDLED_I18N_DIR = Path(__file__).resolve().parent.parent / "resources" / "i18n"

_current_lang = DEFAULT_LANG
_catalog: dict[str, dict[str, Any]] = {}


@lru_cache(maxsize=8)
def _load_catalog(lang: str) -> dict[str, Any]:
    candidates = [
        BUNDLED_I18N_DIR / f"{lang}.json",
        user_data_dir() / "i18n" / f"{lang}.json",
    ]
    data: dict[str, Any] = {}
    for path in candidates:
        if not path.exists():
            continue
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(loaded, dict):
            data.update(loaded)
    return data


def available_languages() -> list[str]:
    langs = {FALLBACK_LANG}
    if BUNDLED_I18N_DIR.exists():
        langs.update(p.stem for p in BUNDLED_I18N_DIR.glob("*.json"))
    return sorted(langs)


def set_language(lang: str) -> None:
    global _current_lang
    _current_lang = lang if lang in available_languages() else DEFAULT_LANG


def current_language() -> str:
    return _current_lang


def translate(key: str, lang: str | None = None, /, **kwargs: Any) -> str:
    """Translate ``key``, falling back to English then to the key itself.

    Placeholders use ``{name}`` and are formatted with ``kwargs``.
    """
    target = lang or _current_lang
    catalog = _load_catalog(target)
    value = catalog.get(key)
    if value is None:
        value = _load_catalog(FALLBACK_LANG).get(key)
    if value is None:
        value = key
    if kwargs:
        try:
            return str(value).format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return str(value)
    return str(value)


# Short alias used throughout the code base.
t = translate
