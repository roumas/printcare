# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for i18n."""

from __future__ import annotations

from prnreset.core import i18n


def test_translation_falls_back_to_english() -> None:
    i18n.set_language("de")
    # German is not bundled, so the loader falls back to English then to the key.
    assert i18n.translate("app.title") != ""
    i18n.set_language("fr")


def test_french_translation_exists() -> None:
    i18n.set_language("fr")
    assert i18n.translate("nav.detect") == "Détection"
    i18n.set_language("en")
    assert i18n.translate("nav.detect") == "Detection"


def test_placeholder_formatting() -> None:
    i18n.set_language("en")
    text = i18n.translate("read.reset_ok", counter="pad", previous=10, new=0)
    assert "pad" in text
    assert "10" in text


def test_missing_key_returns_key() -> None:
    assert i18n.translate("definitely.missing.key") == "definitely.missing.key"


def test_available_languages_includes_en() -> None:
    assert "en" in i18n.available_languages()
