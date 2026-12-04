# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Main window: a stacked page per workflow step.

Layout
------
* Menu bar: drop-down menus for every action, with keyboard shortcuts.
* Top bar: safety state (dry-run / live) and the selected device.
* Left sidebar: navigation, grouped in sections. The technician section
  only shows in technician mode.
* Center: the current page. The first one is the animated welcome page.

The safety state is always visible. There is no way to be "somewhere else" in
the app and not know whether writes are armed.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QMouseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.audit import AuditLog
from prnreset.core.branding import AUTHOR
from prnreset.core.fleet import Fleet
from prnreset.core.journal import PrinterJournal
from prnreset.core.manifest import Registry, build_registry
from prnreset.core.paths import backups_dir, user_data_dir
from prnreset.core.preferences import Preferences, load_preferences, save_preferences
from prnreset.core.safety import RiskLevel, SafetyPolicy
from prnreset.ui.logo import logo_pixmap, wordmark_html
from prnreset.ui.pages.backups_page import BackupsPage
from prnreset.ui.pages.detect_page import DetectPage
from prnreset.ui.pages.developer_page import DeveloperPage
from prnreset.ui.pages.firmware_page import FirmwarePage
from prnreset.ui.pages.fleet_page import FleetPage
from prnreset.ui.pages.journal_page import JournalPage
from prnreset.ui.pages.live_mode_page import LiveModePage
from prnreset.ui.pages.maintenance_page import MaintenancePage
from prnreset.ui.pages.model_page import ModelsPage
from prnreset.ui.pages.procedure_page import ProcedurePage
from prnreset.ui.pages.read_page import ReadPage
from prnreset.ui.pages.troubleshoot_page import TroubleshootPage
from prnreset.ui.pages.warnings_page import WarningsPage
from prnreset.ui.pages.welcome_page import WelcomePage
from prnreset.ui.widgets.safety_banner import SafetyBanner

__all__ = ["NAV_SECTIONS", "PAGE_KEYS", "TECHNICIAN_PAGES", "MainWindow"]

#: The pages, in stack order. The index in this tuple is the index in the
#: stack, and the key is what the rest of the interface uses to find a
#: page without hard-coding a number.
PAGE_KEYS: tuple[str, ...] = (
    "welcome",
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
    "fleet",
    "maintenance",
    "developer",
)

#: The navigation, in sections. The welcome page is reached by the home
#: button and the menu, not listed here.
NAV_SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("nav.group.workshop", ("detect", "read", "procedure", "troubleshoot", "maintenance")),
    ("nav.group.fleet", ("fleet", "backups", "journal")),
    ("nav.group.technician", ("live", "firmware")),
    ("nav.group.reference", ("warnings", "models")),
    ("nav.group.developer", ("developer",)),
)

#: Pages shown only in technician mode. They are still reachable from the
#: code (a page may send the operator there), only not listed.
TECHNICIAN_PAGES: frozenset[str] = frozenset({"live", "firmware"})

#: Pages shown only in developer mode.
DEVELOPER_PAGES: frozenset[str] = frozenset({"developer"})

#: Navigation item data roles.
ROLE_KEY = Qt.ItemDataRole.UserRole
ROLE_SECTION = Qt.ItemDataRole.UserRole + 1


class MainWindow(QMainWindow):
    """Application shell."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(i18n.t("app.title"))
        self.resize(1240, 800)

        self.registry: Registry = build_registry()
        self.policy = SafetyPolicy(audit=AuditLog())
        self.policy.confirmation = self._confirm_write
        #: Settings that survive a restart (never the safety mode).
        self.preferences: Preferences = load_preferences()
        # Every launch starts in normal mode: the technician and developer
        # modes are switched on deliberately, each time, never inherited
        # from the last session.
        self.preferences.technician_mode = False
        self.preferences.developer_mode = False
        #: One journal per physical machine, shared by every page.
        self.journal = PrinterJournal()
        #: The registered printers, one folder each.
        self.fleet = Fleet()
        #: The device the user connected to; arming live mode is scoped to it.
        self.current_device_key: str | None = None
        #: The session of that device, shared by the counter, diagnostic and
        #: firmware pages.
        self.current_session = None
        self._tech_actions: list[QAction] = []
        self._dev_actions: list[QAction] = []
        #: Pages visited, for the back and forward buttons.
        self._back: list[str] = []
        self._forward: list[str] = []

        self._build_ui()
        self._build_menu()
        self._apply_technician_mode()
        self._apply_developer_mode()
        self.set_page_by_key("welcome")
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

        self.stack = QStackedWidget()

        self.welcome_page = WelcomePage(self)
        self.detect_page = DetectPage(self)
        self.read_page = ReadPage(self)
        self.procedure_page = ProcedurePage(self)
        self.troubleshoot_page = TroubleshootPage(self)
        self.maintenance_page = MaintenancePage(self)
        self.developer_page = DeveloperPage(self)
        self.firmware_page = FirmwarePage(self)
        self.live_page = LiveModePage(self)
        self.warnings_page = WarningsPage(self)
        self.backups_page = BackupsPage(self)
        self.journal_page = JournalPage(self)
        self.models_page = ModelsPage(self)
        self.fleet_page = FleetPage(self)

        self.pages: dict[str, QWidget] = {
            "welcome": self.welcome_page,
            "detect": self.detect_page,
            "read": self.read_page,
            "procedure": self.procedure_page,
            "troubleshoot": self.troubleshoot_page,
            "firmware": self.firmware_page,
            "live": self.live_page,
            "warnings": self.warnings_page,
            "backups": self.backups_page,
            "journal": self.journal_page,
            "models": self.models_page,
            "fleet": self.fleet_page,
            "maintenance": self.maintenance_page,
            "developer": self.developer_page,
        }
        for key in PAGE_KEYS:
            self.stack.addWidget(self.pages[key])

        body_layout.addWidget(self._build_sidebar(), 0)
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
        """The navigation column: a brand, the home button, the sections."""
        sidebar = self.sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sidebar.setFixedWidth(240)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 18, 14, 14)
        layout.setSpacing(4)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        self.brand_logo = QLabel()
        self.brand_logo.setObjectName("brandLogo")
        self.brand_logo.setPixmap(logo_pixmap(34, self.devicePixelRatioF() or 1.0))
        brand_row.addWidget(self.brand_logo)
        brand = QLabel(wordmark_html())
        brand.setObjectName("brandTitle")
        brand.setTextFormat(Qt.TextFormat.RichText)
        brand.setToolTip(i18n.t("app.title"))
        brand_row.addWidget(brand, 1)
        layout.addLayout(brand_row)
        layout.addSpacing(4)
        self.tech_badge = QLabel(i18n.t("tech.badge"))
        self.tech_badge.setObjectName("techBadge")
        self.tech_badge.setToolTip(i18n.t("tech.badge_tip"))
        self.tech_badge.setVisible(False)
        layout.addWidget(self.tech_badge)
        self.dev_badge = QLabel(i18n.t("dev.badge"))
        self.dev_badge.setObjectName("devBadge")
        self.dev_badge.setToolTip(i18n.t("dev.tooltip"))
        self.dev_badge.setVisible(False)
        layout.addWidget(self.dev_badge)

        tagline = self.brand_tagline = QLabel(i18n.t("app.tagline"))
        tagline.setObjectName("brandSubtitle")
        tagline.setWordWrap(True)
        layout.addWidget(tagline)
        layout.addSpacing(10)

        # A way home from anywhere: the navigation list scrolls, this
        # button does not.
        # Back, forward and home: always in view, the list below scrolls.
        history = QHBoxLayout()
        history.setContentsMargins(0, 0, 0, 0)
        history.setSpacing(6)
        self.back_button = QPushButton("←  " + i18n.t("action.back"))
        self.back_button.setObjectName("historyButton")
        self.back_button.setToolTip(i18n.t("action.back_tip"))
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.clicked.connect(self.go_back)
        history.addWidget(self.back_button, 1)
        self.forward_button = QPushButton("→")
        self.forward_button.setObjectName("historyButton")
        self.forward_button.setToolTip(i18n.t("action.forward_tip"))
        self.forward_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.forward_button.setFixedWidth(40)
        self.forward_button.clicked.connect(self.go_forward)
        history.addWidget(self.forward_button)
        layout.addLayout(history)

        self.home_button = QPushButton("🏠  " + i18n.t("action.home"))
        self.home_button.setObjectName("homeButton")
        self.home_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.home_button.clicked.connect(self._go_home)
        layout.addWidget(self.home_button)
        layout.addSpacing(4)

        self.nav = QListWidget()
        self.nav.setObjectName("navList")
        self.nav.setFrameShape(QListWidget.Shape.NoFrame)
        self.nav.setSpacing(1)
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for section_key, keys in NAV_SECTIONS:
            header = QListWidgetItem(i18n.t(section_key).upper())
            # A disabled, unselectable row: the stylesheet paints it as a
            # section title.
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            header.setData(ROLE_SECTION, section_key)
            self.nav.addItem(header)
            for key in keys:
                item = QListWidgetItem(i18n.t(f"nav.{key}"))
                item.setData(ROLE_KEY, key)
                self.nav.addItem(item)
        # A list that receives the keyboard focus selects its first row on
        # its own, which would leave the welcome page at start-up. Mouse
        # only: the keyboard goes through the menu shortcuts (Ctrl+1...).
        self.nav.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.nav.currentItemChanged.connect(self._on_nav_changed)
        layout.addWidget(self.nav, 1)

        self.tech_switch = QCheckBox(i18n.t("tech.switch"))
        self.tech_switch.setObjectName("techSwitch")
        self.tech_switch.setToolTip(i18n.t("tech.tooltip"))
        self.tech_switch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tech_switch.toggled.connect(self.set_technician_mode)
        layout.addWidget(self.tech_switch)
        self.dev_switch = QCheckBox(i18n.t("dev.switch"))
        self.dev_switch.setObjectName("techSwitch")
        self.dev_switch.setToolTip(i18n.t("dev.tooltip"))
        self.dev_switch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dev_switch.toggled.connect(self.set_developer_mode)
        layout.addWidget(self.dev_switch)
        layout.addSpacing(6)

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

    def _go_home(self) -> None:
        """Back to the welcome page."""
        self.set_page_by_key("welcome")

    # ---------------------------------------------------------------- menus

    def _action(
        self,
        menu: QMenu,
        text_key: str,
        slot: Callable[[], object],
        shortcut: str | QKeySequence.StandardKey | None = None,
        *,
        technician: bool = False,
        developer: bool = False,
    ) -> QAction:
        action = QAction(i18n.t(text_key), self)
        if shortcut is not None:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(lambda _checked=False: slot())
        menu.addAction(action)
        if technician:
            self._tech_actions.append(action)
        if developer:
            self._dev_actions.append(action)
        return action

    def _goto(self, key: str) -> Callable[[], None]:
        return lambda: self.set_page_by_key(key)

    def _build_menu(self) -> None:
        bar = self.menuBar()

        # File: the fleet and the folders.
        file_menu = bar.addMenu(i18n.t("menu.file"))
        self._action(file_menu, "menu.register_printer", self._register_printer, "Ctrl+N")
        self._action(file_menu, "menu.open_fleet_folder", self._open_fleet_folder)
        self._action(file_menu, "menu.open_backups_folder", self._open_backups_folder)
        self._action(file_menu, "menu.open_data_folder", self._open_data_folder)
        file_menu.addSeparator()
        self._action(file_menu, "menu.quit", self.close, QKeySequence.StandardKey.Quit)

        # Printer: what is done to the connected machine.
        printer_menu = bar.addMenu(i18n.t("menu.printer"))
        self._action(printer_menu, "menu.scan", self._scan, "F5")
        self._action(printer_menu, "menu.read_counters", self._goto("read"), "Ctrl+R")
        self._action(printer_menu, "menu.backup", self._backup_now, "Ctrl+B")
        self._action(printer_menu, "menu.procedure", self._goto("procedure"))
        self._action(printer_menu, "menu.troubleshoot", self._goto("troubleshoot"), "Ctrl+D")
        self._action(printer_menu, "menu.maintenance", self._goto("maintenance"), "Ctrl+E")
        printer_menu.addSeparator()
        self._action(printer_menu, "menu.live_mode", self._goto("live"), technician=True)
        self._action(printer_menu, "menu.firmware", self._goto("firmware"), technician=True)

        # View: navigation, with one sub-menu per section.
        view_menu = bar.addMenu(i18n.t("menu.view"))
        self._action(view_menu, "menu.back", self.go_back, QKeySequence.StandardKey.Back)
        self._action(view_menu, "menu.forward", self.go_forward, QKeySequence.StandardKey.Forward)
        self._action(view_menu, "menu.home", self._go_home, "Ctrl+H")
        goto_menu = view_menu.addMenu(i18n.t("menu.goto"))
        shortcut_index = 1
        for section_key, keys in NAV_SECTIONS:
            submenu = goto_menu.addMenu(i18n.t(section_key))
            technician_section = all(k in TECHNICIAN_PAGES for k in keys)
            if technician_section:
                self._tech_actions.append(submenu.menuAction())
            if all(k in DEVELOPER_PAGES for k in keys):
                self._dev_actions.append(submenu.menuAction())
            for key in keys:
                shortcut = f"Ctrl+{shortcut_index}" if shortcut_index <= 9 else None
                shortcut_index += 1
                self._action(
                    submenu,
                    f"nav.{key}",
                    self._goto(key),
                    shortcut,
                    technician=key in TECHNICIAN_PAGES,
                    developer=key in DEVELOPER_PAGES,
                )
        view_menu.addSeparator()
        self.tech_action = QAction(i18n.t("tech.switch"), self)
        self.tech_action.setCheckable(True)
        self.tech_action.setShortcut(QKeySequence("Ctrl+T"))
        self.tech_action.toggled.connect(self.set_technician_mode)
        view_menu.addAction(self.tech_action)
        self.fullscreen_action = QAction(i18n.t("menu.fullscreen"), self)
        self.fullscreen_action.setCheckable(True)
        self.fullscreen_action.setShortcut(QKeySequence("F11"))
        self.fullscreen_action.toggled.connect(self._toggle_fullscreen)
        view_menu.addAction(self.fullscreen_action)

        # Tools.
        tools_menu = bar.addMenu(i18n.t("menu.tools"))
        self._action(tools_menu, "menu.refresh", self.refresh_all, "Ctrl+Shift+R")
        self._action(tools_menu, "menu.models", self._goto("models"))
        self._action(tools_menu, "menu.compare_backups", self._goto("backups"))
        self._action(tools_menu, "menu.journal", self._goto("journal"))
        tools_menu.addSeparator()
        self.dev_action = QAction(i18n.t("dev.switch"), self)
        self.dev_action.setCheckable(True)
        self.dev_action.setShortcut(QKeySequence("Ctrl+Shift+D"))
        self.dev_action.setToolTip(i18n.t("dev.tooltip"))
        self.dev_action.toggled.connect(self.set_developer_mode)
        tools_menu.addAction(self.dev_action)

        # Help.
        help_menu = bar.addMenu(i18n.t("menu.help"))
        self._action(help_menu, "menu.warnings", self._goto("warnings"), "F1")
        self._action(help_menu, "menu.welcome", self._go_home)
        help_menu.addSeparator()
        self._action(help_menu, "menu.about", self._show_about)

    # ---------------------------------------------------------- technician

    @property
    def technician_mode(self) -> bool:
        return bool(self.preferences.technician_mode)

    def set_technician_mode(self, enabled: bool) -> None:
        """Show or hide the technician pages and menu entries.

        This is display only: it never arms live mode, and it is the one
        display setting that is remembered across restarts.
        """
        enabled = bool(enabled)
        if self.preferences.technician_mode != enabled:
            self.preferences.technician_mode = enabled
            with contextlib.suppress(OSError):
                save_preferences(self.preferences)
            self.status.showMessage(i18n.t("tech.on" if enabled else "tech.off"), 4000)
        self._apply_technician_mode()

    @property
    def developer_mode(self) -> bool:
        return bool(self.preferences.developer_mode)

    def set_developer_mode(self, enabled: bool) -> None:
        """Show or hide the developer page. Gives no right to write."""
        enabled = bool(enabled)
        if self.preferences.developer_mode != enabled:
            self.preferences.developer_mode = enabled
            with contextlib.suppress(OSError):
                save_preferences(self.preferences)
            self.status.showMessage(i18n.t("dev.on" if enabled else "dev.off"), 4000)
        self._apply_developer_mode()

    def _apply_developer_mode(self) -> None:
        enabled = self.developer_mode
        for widget in (
            self.dev_action,
            self.dev_switch,
            getattr(self.welcome_page, "dev_switch", None),
        ):
            if widget is not None and widget.isChecked() != enabled:
                widget.blockSignals(True)
                widget.setChecked(enabled)
                widget.blockSignals(False)
        for action in self._dev_actions:
            action.setVisible(enabled)
        for row in range(self.nav.count()):
            item = self.nav.item(row)
            key = item.data(ROLE_KEY)
            section = item.data(ROLE_SECTION)
            if key in DEVELOPER_PAGES or section == "nav.group.developer":
                self.nav.setRowHidden(row, not enabled)
        self.dev_badge.setVisible(enabled)
        self.brand_tagline.setVisible(not (enabled or self.technician_mode))
        self._apply_mode_colors()
        self._update_safety_banner()
        if not enabled and self.current_page_key() in DEVELOPER_PAGES:
            self._go_home()

    @property
    def color_mode(self) -> str:
        """The colour of the window: ``normal``, ``technician`` or ``developer``.

        Each mode has its own colour, so the operator always knows where
        they are: indigo for normal, amber for technician, teal for
        developer. With both modes on, amber wins: it is the one that
        warns of changes that carry a risk.
        """
        if self.technician_mode:
            return "technician"
        if self.developer_mode:
            return "developer"
        return "normal"

    def _apply_mode_colors(self) -> None:
        mode = self.color_mode
        for widget in (self.centralWidget(), self.sidebar):
            if widget is not None:
                widget.setProperty("technician", mode == "technician")
                widget.setProperty("developer", mode == "developer")
                widget.style().unpolish(widget)
                widget.style().polish(widget)
                widget.update()
        self.welcome_page.update()

    def _apply_technician_mode(self) -> None:
        enabled = self.technician_mode
        if not enabled and not self.policy.dry_run:
            # Leaving the technician mode never leaves live mode armed.
            self.policy.disarm()
        self._apply_mode_colors()
        self.tech_badge.setVisible(enabled)
        self.brand_tagline.setVisible(not (enabled or self.developer_mode))  # room for the badges
        for widget in (self.tech_switch, getattr(self, "tech_action", None)):
            if widget is not None and widget.isChecked() != enabled:
                widget.blockSignals(True)
                widget.setChecked(enabled)
                widget.blockSignals(False)
        for action in self._tech_actions:
            action.setVisible(enabled)
        for row in range(self.nav.count()):
            item = self.nav.item(row)
            key = item.data(ROLE_KEY)
            section = item.data(ROLE_SECTION)
            if key in DEVELOPER_PAGES or section == "nav.group.developer":
                continue  # the developer mode decides for those rows
            hidden = (key in TECHNICIAN_PAGES) or (section == "nav.group.technician")
            self.nav.setRowHidden(row, hidden and not enabled)
        self.welcome_page.refresh()
        # The technician notes of the faults appear or disappear.
        self.troubleshoot_page.redraw()
        self._update_safety_banner()
        if not enabled and self.current_page_key() in TECHNICIAN_PAGES:
            self._go_home()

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

    def _scan(self) -> None:
        self.set_page_by_key("detect")
        self.detect_page.scan_all()

    def _backup_now(self) -> None:
        self.set_page_by_key("read")
        self.read_page.take_backup()

    def _register_printer(self) -> None:
        self.set_page_by_key("fleet")
        self.fleet_page.register_connected()

    def _open_folder(self, path: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _open_fleet_folder(self) -> None:
        self._open_folder(self.fleet.root)

    def _open_backups_folder(self) -> None:
        self._open_folder(backups_dir())

    def _open_data_folder(self) -> None:
        self._open_folder(user_data_dir())

    def _toggle_fullscreen(self, enabled: bool) -> None:
        if enabled:
            self.showFullScreen()
        else:
            self.showNormal()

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

    # ------------------------------------------------------------ navigation

    def _on_nav_changed(
        self, current: QListWidgetItem | None, _previous: QListWidgetItem | None = None
    ) -> None:
        if current is None:
            return
        key = current.data(ROLE_KEY)
        if key:
            self._show_key(str(key))

    def _show_key(self, key: str, *, record: bool = True) -> None:
        index = PAGE_KEYS.index(key)
        previous = self.current_page_key() if self.stack.count() else None
        if record and previous is not None and previous != key:
            self._back.append(previous)
            del self._back[:-50]
            self._forward.clear()
        self.stack.setCurrentIndex(index)
        self.home_button.setEnabled(key != "welcome")
        self._update_history_buttons()
        # Keep the navigation in step, without re-entering this method.
        self.nav.blockSignals(True)
        row = self._nav_row(key)
        if row is None:
            self.nav.clearSelection()
            self.nav.setCurrentRow(-1)
        else:
            self.nav.setCurrentRow(row)
        self.nav.blockSignals(False)
        page = self.stack.widget(index)
        refresh = getattr(page, "refresh", None)
        if callable(refresh):
            refresh()

    def go_back(self) -> None:
        """Back to the page shown before this one."""
        while self._back:
            key = self._back.pop()
            if key != self.current_page_key():
                self._forward.append(self.current_page_key())
                self._show_key(key, record=False)
                return
        self._update_history_buttons()

    def go_forward(self) -> None:
        while self._forward:
            key = self._forward.pop()
            if key != self.current_page_key():
                self._back.append(self.current_page_key())
                self._show_key(key, record=False)
                return
        self._update_history_buttons()

    def _update_history_buttons(self) -> None:
        if hasattr(self, "back_button"):
            self.back_button.setEnabled(bool(self._back))
            self.forward_button.setEnabled(bool(self._forward))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """The back and forward buttons of a mouse work as in a browser."""
        if event.button() == Qt.MouseButton.BackButton:
            self.go_back()
            return
        if event.button() == Qt.MouseButton.ForwardButton:
            self.go_forward()
            return
        super().mousePressEvent(event)

    def _nav_row(self, key: str) -> int | None:
        for row in range(self.nav.count()):
            if self.nav.item(row).data(ROLE_KEY) == key:
                return row
        return None

    def current_page_key(self) -> str:
        return PAGE_KEYS[self.stack.currentIndex()]

    def refresh_all(self) -> None:
        self.detect_page.scan_all()
        self.models_page.refresh()
        if self.current_session is not None:
            self.troubleshoot_page.refresh()
            self.firmware_page.refresh()
        self.journal_page.refresh()
        self.live_page.refresh()
        self.fleet_page.refresh()
        self.refresh_welcome()
        self._update_safety_banner()

    # -------------------------------------------------------------- sessions

    def connected_sessions(self) -> dict[str, Any]:
        """Every printer connected in this run, by device key."""
        return dict(self.detect_page.sessions)

    def activate_session(self, session: Any) -> None:
        """Make one connected printer the one every page works on.

        Several printers can be connected at once; only one is active.
        Live mode is armed for one machine only, so switching to another
        printer drops it.
        """
        device_key = session.device.device_key
        if not self.policy.dry_run and not self.policy.is_armed_for(device_key):
            self.policy.disarm()
        self.current_session = session
        self.current_device_key = device_key
        self.procedure_page.set_session(session)
        self.read_page.set_session(session)
        self.troubleshoot_page.set_session(session)
        self.maintenance_page.set_session(session)
        self.firmware_page.set_session(session)
        self.backups_page.set_session(session)
        self.fleet_page.set_session(session)
        self.journal_page.refresh()
        self._update_safety_banner()

    def refresh_welcome(self) -> None:
        self.welcome_page.refresh()

    def welcome_figures(self) -> dict[str, int]:
        """The figures of the welcome page: known models, fleet, backups."""
        figures = {"models": 0, "fleet": 0, "backups": 0, "epson": 0, "others": 0, "verified": 0}
        others = [m for m in self.registry.all() if m.brand.lower() != "epson"]
        figures["others"] = len(others)
        figures["verified"] = sum(1 for m in self.registry.all() if m.verified)
        with contextlib.suppress(Exception):  # a missing database only lowers the count
            from prnreset.core.epson_db import database

            figures["epson"] = len(database().names)
        figures["models"] = figures["epson"] + figures["others"]
        with contextlib.suppress(OSError):
            figures["fleet"] = len(self.fleet.printers())
        with contextlib.suppress(OSError):
            figures["backups"] = sum(1 for p in backups_dir().iterdir() if p.is_file())
        return figures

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
        """Select a page by its index in :data:`PAGE_KEYS`."""
        if 0 <= index < len(PAGE_KEYS):
            self._show_key(PAGE_KEYS[index])

    def set_page_by_key(self, key: str) -> None:
        """Select a page by its stable name rather than by its index."""
        if key in PAGE_KEYS:
            self._show_key(key)
