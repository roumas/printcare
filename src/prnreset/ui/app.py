# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Qt application bootstrap."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from types import TracebackType

from PySide6.QtCore import QLocale, QTranslator
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox

from prnreset.core import i18n
from prnreset.core.branding import APP_DISPLAY_NAME
from prnreset.ui.logo import logo_icon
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
    palette.setColor(QPalette.Window, QColor("#f3f5fa"))
    palette.setColor(QPalette.WindowText, QColor("#0f172a"))
    palette.setColor(QPalette.Base, QColor("#ffffff"))
    palette.setColor(QPalette.AlternateBase, QColor("#fafbfd"))
    palette.setColor(QPalette.ToolTipBase, QColor("#1f2430"))
    palette.setColor(QPalette.ToolTipText, QColor("#f2f4f8"))
    palette.setColor(QPalette.Text, QColor("#0f172a"))
    palette.setColor(QPalette.Button, QColor("#ffffff"))
    palette.setColor(QPalette.ButtonText, QColor("#2b313d"))
    palette.setColor(QPalette.BrightText, QColor("#b91c1c"))
    palette.setColor(QPalette.Link, QColor("#4f46e5"))
    palette.setColor(QPalette.Highlight, QColor("#4f46e5"))
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.PlaceholderText, QColor("#9aa3b2"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor("#a8b0bd"))
    return palette


def build_app(argv: list[str] | None = None) -> QApplication:
    """Create and configure the ``QApplication``."""
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("prn-reset-hub")
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setWindowIcon(logo_icon())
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


def _crash_log() -> Path:
    from prnreset.core.paths import user_data_dir

    return user_data_dir() / "crash.log"


def _install_crash_reporting() -> None:
    """Never close silently: the GUI has no console to show an error.

    A Python error is written to ``crash.log`` in the data folder and shown
    in a window; a native crash (Qt, a driver) leaves its trace in the same
    file through :mod:`faulthandler`.
    """
    import faulthandler
    import traceback

    log = _crash_log()
    log.parent.mkdir(parents=True, exist_ok=True)
    stream = open(log, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - kept open for faulthandler
    faulthandler.enable(stream)

    def hook(kind: type[BaseException], value: BaseException, trace: TracebackType | None) -> None:
        text = "".join(traceback.format_exception(kind, value, trace))
        stream.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')}\n{text}")
        if sys.__stderr__ is not None:
            sys.__stderr__.write(text)
        if QApplication.instance() is not None:
            QMessageBox.critical(
                None,
                "PrintCare",
                f"Une erreur est survenue. Le détail est enregistré dans :\n{log}\n\n{value}",
            )

    sys.excepthook = hook


def main() -> int:
    _install_crash_reporting()
    app = build_app()
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
