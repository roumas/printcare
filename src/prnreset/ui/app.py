# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Qt application bootstrap."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QLocale, QTranslator
from PySide6.QtWidgets import QApplication

from prnreset.core import i18n
from prnreset.ui.main_window import MainWindow
from prnreset.version import __version__

__all__ = ["build_app", "main"]

STYLE_PATH = Path(__file__).resolve().parent.parent / "resources" / "style.qss"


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
