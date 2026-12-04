# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Main window: a stacked page per workflow step.

Layout
------
* Left sidebar: navigation between the workflow steps.
* Top bar: safety state (dry-run / live) and the selected device.
* Center: the current page.

The safety state is always visible. There is no way to be "somewhere else" in
the app and not know whether writes are armed.
"""

from __future__ import annotations

import contextlib

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.audit import AuditLog
from prnreset.core.branding import AUTHOR
from prnreset.core.journal import PrinterJournal
from prnreset.core.manifest import Registry, build_registry
from prnreset.core.preferences import Preferences, load_preferences, save_preferences
from prnreset.core.safety import RiskLevel, SafetyPolicy
from prnreset.ui.pages.backups_page import BackupsPage
from prnreset.ui.pages.detect_page import DetectPage
from prnreset.ui.pages.firmware_page import FirmwarePage
from prnreset.ui.pages.journal_page import JournalPage
from prnreset.ui.pages.live_mode_page import LiveModePage
from prnreset.ui.pages.model_page import ModelsPage
from prnreset.ui.pages.procedure_page import ProcedurePage
from prnreset.ui.pages.read_page import ReadPage
from prnreset.ui.pages.troubleshoot_page import TroubleshootPage
from prnreset.ui.pages.warnings_page import WarningsPage
from prnreset.ui.widgets.safety_banner import SafetyBanner

__all__ = ["MainWindow"]

#: The pages, in navigation order. The index in this tuple is the index in
#: the stack, and the key is what the rest of the interface uses to find a
#: page without hard-coding a number.
PAGE_KEYS: tuple[str, ...] = (
    "detect",
    "read",
    "procedure",
    "troubleshoot",
    "firmware",
    "live",
    "warnings",
    "backups",
    "journal",
    "models",
)


class MainWindow(QMainWindow):
    """Application shell."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(i18n.t("app.title"))
        self.resize(1180, 780)

        self.registry: Registry = build_registry()
        self.policy = SafetyPolicy(audit=AuditLog())
        self.policy.confirmation = self._confirm_write
        #: Settings that survive a restart (never the safety mode).
        self.preferences: Preferences = load_preferences()
        #: One journal per physical machine, shared by every page.
        self.journal = PrinterJournal()
        #: The device the user connected to; arming live mode is scoped to it.
        self.current_device_key: str | None = None
        #: The session of that device, shared by the counter, diagnostic and
        #: firmware pages.
        self.current_session = None

        self._build_ui()
        self._build_menu()
        self._show_page(0)
        self._update_safety_banner()

        # The local network is searched on its own, once the window is
        # on screen: a printer that is plugged into the wall is
        # reachable without the user having to know its address. The
        # scan runs in a worker thread and takes a while, so the
        # interface must be up first.
        QTimer.singleShot(0, self.detect_page.scan_all)

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("centralWidget")
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.safety_banner = SafetyBanner(self.policy, window=self)
        self.safety_banner.mode_changed.connect(self._update_safety_banner)
        layout.addWidget(self.safety_banner)

        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        body_layout.addWidget(self._build_sidebar(), 0)
        layout.addWidget(body, 1)

        self.stack = QStackedWidget()

        self.detect_page = DetectPage(self)
        self.read_page = ReadPage(self)
        self.procedure_page = ProcedurePage(self)
        self.troubleshoot_page = TroubleshootPage(self)
        self.firmware_page = FirmwarePage(self)
        self.live_page = LiveModePage(self)
        self.warnings_page = WarningsPage(self)
        self.backups_page = BackupsPage(self)
        self.journal_page = JournalPage(self)
        self.models_page = ModelsPage(self)

        for page in (
            self.detect_page,
            self.read_page,
            self.procedure_page,
            self.troubleshoot_page,
            self.firmware_page,
            self.live_page,
            self.warnings_page,
            self.backups_page,
            self.journal_page,
            self.models_page,
        ):
            self.stack.addWidget(page)

        body_layout.addWidget(self.stack, 1)
        layout.addWidget(body, 1)

        self.setCentralWidget(central)

        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.status.showMessage(i18n.t("status.ready"))

        if self.registry.report.errors:
            count = len(self.registry.report.errors)
            self.status.showMessage(i18n.t("status.manifest_errors", count=count))
            for path, message in self.registry.report.errors:
                self.statusBar().showMessage(f"{path}: {message}", 8000)

    def _build_sidebar(self) -> QWidget:
        """The navigation column: a brand, a title, and the steps."""
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(232)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(16, 20, 16, 16)
        layout.setSpacing(4)

        brand = QLabel(i18n.t("app.brand"))
        brand.setObjectName("brandTitle")
        layout.addWidget(brand)

        tagline = QLabel(i18n.t("app.tagline"))
        tagline.setObjectName("brandSubtitle")
        tagline.setWordWrap(True)
        layout.addWidget(tagline)

        # A way home from anywhere: the navigation list scrolls, this
        # button does not.
        self.home_button = QPushButton(i18n.t("action.home"))
        self.home_button.setObjectName("homeButton")
        self.home_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowBack))
        self.home_button.setCursor(Qt.PointingHandCursor)
        self.home_button.clicked.connect(self._go_home)
        layout.addWidget(self.home_button)

        layout.addSpacing(14)

        section = QLabel(i18n.t("nav.section"))
        section.setObjectName("navSection")
        layout.addWidget(section)
        layout.addSpacing(6)

        self.nav = QListWidget()
        self.nav.setObjectName("navList")
        self.nav.setFrameShape(QListWidget.NoFrame)
        self.nav.setSpacing(2)
        # Every entry must be visible: with no scrollbar, a clipped list
        # hides its first row without any hint.
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for key in (
            "nav.detect",
            "nav.read",
            "nav.procedure",
            "nav.troubleshoot",
            "nav.firmware",
            "nav.live",
            "nav.warnings",
            "nav.backups",
            "nav.journal",
            "nav.models",
        ):
            item = QListWidgetItem(i18n.t(key))
            self.nav.addItem(item)
        self.nav.currentRowChanged.connect(self._show_page)
        layout.addWidget(self.nav)
        self._fit_nav_height()

        layout.addStretch(1)

        version = QLabel(
            i18n.t(
                "app.version",
                version=__import__("prnreset.version", fromlist=["__version__"]).__version__,
            )
        )
        version.setObjectName("brandSubtitle")
        layout.addWidget(version)

        author = QLabel(i18n.t("app.author", author=AUTHOR))
        author.setObjectName("brandSubtitle")
        layout.addWidget(author)

        return sidebar

    def _fit_nav_height(self) -> None:
        """Give the navigation list exactly the height of its rows.

        Left to its own size hint, the list clips when the font metrics
        grow and, without a scrollbar, silently hides the first entry.
        """
        rows = sum(max(0, self.nav.sizeHintForRow(row)) for row in range(self.nav.count()))
        spacing = self.nav.spacing() * max(0, self.nav.count() - 1)
        frame = 2 * self.nav.frameWidth()
        self.nav.setFixedHeight(rows + spacing + frame + 4)

    def _go_home(self) -> None:
        """Back to the first page, the one that finds the printers."""
        self.nav.setCurrentRow(0)

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu(i18n.t("menu.file"))
        quit_action = QAction(i18n.t("menu.quit"), self)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        tools_menu = self.menuBar().addMenu(i18n.t("menu.tools"))
        refresh_action = QAction(i18n.t("menu.refresh"), self)
        refresh_action.triggered.connect(self.refresh_all)
        tools_menu.addAction(refresh_action)

        help_menu = self.menuBar().addMenu(i18n.t("menu.help"))
        about_action = QAction(i18n.t("menu.about"), self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    # ------------------------------------------------------------- callbacks

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            i18n.t("menu.about"),
            i18n.t(
                "about.text",
                version=__import__("prnreset.version", fromlist=["__version__"]).__version__,
                author=AUTHOR,
            ),
        )

    def _confirm_write(self, *, title: str, body: str, risk: RiskLevel) -> bool:
        """Modal confirmation used by the safety policy."""
        if risk >= RiskLevel.HIGH:
            box = QMessageBox(QMessageBox.Critical, title, body, parent=self)
        else:
            box = QMessageBox(QMessageBox.Warning, title, body, parent=self)
        box.setIcon(QMessageBox.Critical if risk >= RiskLevel.HIGH else QMessageBox.Warning)
        box.setStandardButtons(QMessageBox.Cancel | QMessageBox.Ok)
        box.button(QMessageBox.Ok).setText(i18n.t("action.continue"))
        box.button(QMessageBox.Cancel).setText(i18n.t("action.cancel"))
        box.setDefaultButton(QMessageBox.Cancel)
        return box.exec() == QMessageBox.Ok

    def _confirm_arm(self) -> bool:
        """Ask before arming live mode, the one switch that enables writes."""
        box = QMessageBox(
            QMessageBox.Warning,
            i18n.t("confirm.arm.title"),
            i18n.t("confirm.arm.body"),
            parent=self,
        )
        box.setIcon(QMessageBox.Warning)
        box.setStandardButtons(QMessageBox.Cancel | QMessageBox.Ok)
        box.button(QMessageBox.Ok).setText(i18n.t("action.arm_anyway"))
        box.button(QMessageBox.Cancel).setText(i18n.t("action.cancel"))
        box.setDefaultButton(QMessageBox.Cancel)
        return box.exec() == QMessageBox.Ok

    def _show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self.home_button.setEnabled(index != 0)
        page = self.stack.widget(index)
        refresh = getattr(page, "refresh", None)
        if callable(refresh):
            refresh()

    def refresh_all(self) -> None:
        self.detect_page.scan_all()
        self.models_page.refresh()
        if self.current_session is not None:
            self.troubleshoot_page.refresh()
            self.firmware_page.refresh()
        self.journal_page.refresh()
        self.live_page.refresh()
        self._update_safety_banner()

    # ----------------------------------------------------------- preferences

    def set_ignore_cartridges(self, ignore: bool) -> None:
        """Persist the operator's choice about cartridge surveillance.

        This only changes what the tool reports and displays; it never sends
        anything to the printer. The preference is saved at once so a restart
        does not start nagging again about a supply the operator chose.
        """
        if self.preferences.ignore_cartridge_detection == ignore:
            return
        self.preferences.ignore_cartridge_detection = ignore
        # A read-only data directory must not break the interface: the choice
        # still applies for this session.
        with contextlib.suppress(OSError):
            save_preferences(self.preferences)

    def _update_safety_banner(self) -> None:
        self.safety_banner.refresh()
        if self.policy.dry_run:
            self.status.showMessage(i18n.t("status.dry_run"))
        else:
            self.status.showMessage(i18n.t("status.live", device=self.policy._armed_for or "?"))
        self.read_page.update_mode_hint()
        live_page = getattr(self, "live_page", None)
        if live_page is not None:
            live_page.refresh()

    # ------------------------------------------------------------- accessors

    def select_manifest(self, manifest_id: str) -> None:
        """Called by the models page when the user picks a model."""
        self.procedure_page.select_manifest(manifest_id)
        self.set_page_by_key("procedure")

    def set_page(self, index: int) -> None:
        self.nav.setCurrentRow(index)

    def set_page_by_key(self, key: str) -> None:
        """Select a page by its stable name rather than by its index."""
        try:
            index = PAGE_KEYS.index(key)
        except ValueError:
            return
        self.nav.setCurrentRow(index)
