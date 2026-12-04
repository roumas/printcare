# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the persisted user preferences."""

from __future__ import annotations

from prnreset.core.preferences import Preferences, load_preferences, save_preferences


def test_defaults_do_not_hide_cartridge_faults() -> None:
    assert Preferences().ignore_cartridge_detection is False


def test_preferences_round_trip(tmp_path) -> None:
    path = tmp_path / "preferences.json"
    saved = save_preferences(Preferences(ignore_cartridge_detection=True), path)

    assert saved == path
    assert load_preferences(path).ignore_cartridge_detection is True


def test_a_missing_file_falls_back_to_defaults(tmp_path) -> None:
    assert load_preferences(tmp_path / "absent.json").ignore_cartridge_detection is False


def test_a_corrupted_file_falls_back_to_defaults(tmp_path) -> None:
    path = tmp_path / "preferences.json"
    path.write_text("{not json", encoding="utf-8")

    assert load_preferences(path).ignore_cartridge_detection is False


def test_unknown_keys_are_ignored(tmp_path) -> None:
    path = tmp_path / "preferences.json"
    path.write_text('{"ignore_cartridge_detection": true, "future": 1}', encoding="utf-8")

    assert load_preferences(path).ignore_cartridge_detection is True
