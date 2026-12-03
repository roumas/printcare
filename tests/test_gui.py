# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Smoke tests for the GUI.

These run offscreen and need no display. They catch the class of bugs that
only appear when the widgets are actually instantiated (wrong argument types,
missing attributes, broken layout code).
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6", reason="the GUI extra is not installed")

from PySide6.QtWidgets import QApplication

from prnreset.core import i18n
from prnreset.ui.main_window import MainWindow
from prnreset.ui.widgets.step_card import StepCard


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is not None:
        return existing
    return QApplication([])


@pytest.fixture
def window(app):
    win = MainWindow()
    yield win
    win.close()


def test_window_builds(window) -> None:
    assert window.stack.count() == 5


def test_every_page_loads(window) -> None:
    for index in range(window.stack.count()):
        window.set_page(index)
        assert window.stack.currentIndex() == index


def test_manifests_are_registered(window) -> None:
    assert len(window.registry.manifests) >= 4
    assert not window.registry.report.errors


def test_procedure_renders_every_model(window) -> None:
    for manifest_id in window.registry.manifests:
        window.procedure_page.select_manifest(manifest_id)
        assert window.procedure_page.steps_layout.count() > 0


def test_procedure_renders_in_a_single_language(window) -> None:
    """A regression guard: the steps once mixed FR and EN in one list."""
    i18n.set_language("fr")
    try:
        window.procedure_page.select_manifest("epson.et-2750")
        for index in range(window.procedure_page.steps_layout.count()):
            widget = window.procedure_page.steps_layout.itemAt(index).widget()
            if not isinstance(widget, StepCard):
                continue
            for row in range(widget.steps.count()):
                text = widget.steps.item(row).text()
                assert "Turn the printer" not in text
                assert "Hold the" not in text
    finally:
        i18n.set_language("en")


def test_models_page_populates(window) -> None:
    window.models_page.refresh()
    assert window.models_page.table.rowCount() == len(window.registry.manifests)


def test_safety_banner_reflects_the_policy(window) -> None:
    assert window.policy.dry_run is True
    window.safety_banner.refresh()
    text = window.safety_banner.state_label.text()
    # The wording depends on the active language; check the meaning, not the
    # exact string, so this test does not depend on the i18n state.
    assert text == i18n.t("banner.dry_run")


def test_backup_page_handles_an_empty_directory(window, tmp_path, monkeypatch) -> None:
    from prnreset.core import paths

    monkeypatch.setattr(paths, "backups_dir", lambda: tmp_path)
    monkeypatch.setattr("prnreset.ui.pages.backups_page.backups_dir", lambda: tmp_path)
    window.backups_page.refresh()
    assert window.backups_page.table.rowCount() == 0
