# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Qt application bootstrap."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QLocale, QTranslator
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from prnreset.core import i18n
from prnreset.ui.main_window import MainWindow
from prnreset.version import __version__

__all__ = ["build_app", "main"]

STYLE_PATH = Path(__file__).resolve().parent.parent / "resources" / "style.qss"


def _light_palette() -> QPalette:
    """An explicit light palette, whatever the Windows theme is.

    Fusion follows the system theme: on a machine set to dark mode it
    hands a dark palette to every widget the stylesheet does not paint
    (a text area, a list, a scroll viewport). The interface is light by
    design, so the palette is stated here instead of being inherited.
    """
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#eef1f6"))
    palette.setColor(QPalette.WindowText, QColor("#16181d"))
    palette.setColor(QPalette.Base, QColor("#ffffff"))
    palette.setColor(QPalette.AlternateBase, QColor("#fafbfd"))
    palette.setColor(QPalette.ToolTipBase, QColor("#1f2430"))
    palette.setColor(QPalette.ToolTipText, QColor("#f2f4f8"))
    palette.setColor(QPalette.Text, QColor("#16181d"))
    palette.setColor(QPalette.Button, QColor("#ffffff"))
    palette.setColor(QPalette.ButtonText, QColor("#2b313d"))
    palette.setColor(QPalette.BrightText, QColor("#b91c1c"))
    palette.setColor(QPalette.Link, QColor("#2563eb"))
    palette.setColor(QPalette.Highlight, QColor("#2563eb"))
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.PlaceholderText, QColor("#9aa3b2"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor("#a8b0bd"))
    return palette


def build_app(argv: list[str] | None = None) -> QApplication:
    """Create and configure the ``QApplication``."""
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("prn-reset-hub")
    app.setApplicationDisplayName("prn-reset-hub")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("prn-reset-hub")

    locale = QLocale.system().name()
    lang = locale.split("_")[0].lower()
    i18n.set_language(lang if lang in i18n.available_languages() else i18n.DEFAULT_LANG)

    translator = QTranslator()
    qt_dir = QLocale(lang).name()
    if translator.load("qtbase_" + qt_dir, ":/translations"):
        app.installTranslator(translator)

    app.setStyle("Fusion")
    app.setPalette(_light_palette())
    if STYLE_PATH.exists():
        app.setStyleSheet(STYLE_PATH.read_text(encoding="utf-8"))
    return app


def main() -> int:
    app = build_app()
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
