# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Error-code troubleshooting page.

A printer that refuses to work always says something: an Epson status code, a
PJL ``CODE=`` line, or a Printer MIB alert. This page reads those signals,
translates them into a probable cause and a short list of things to try, and
keeps the raw state visible so that an unknown code is still reported instead
of hidden.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.backup import Backup, BackupError
from prnreset.core.faults import CODE_BRANDS, Fault, FaultReport, lookup_code
from prnreset.core.paths import backups_dir
from prnreset.core.session import PrinterSession

__all__ = ["TroubleshootPage", "action_label"]

COLUMN_FIELD = 0
COLUMN_VALUE = 1


def _localized(mapping: dict[str, str]) -> str:
    """Pick the current language, then English, then the first value."""
    language = i18n.current_language()
    return mapping.get(language) or mapping.get("en") or next(iter(mapping.values()), "")


def _guide_title(guide_id: str) -> str:
    from prnreset.core.guides import guides

    language = i18n.current_language()
    for guide in guides():
        if guide.id == guide_id:
            return guide.t(guide.title, language)
    return guide_id


def action_label(action: dict[str, str]) -> str:
    """The text of the button for one action of a fault."""
    kind = action.get("type", "")
    target = action.get("target", "")
    if kind == "guide":
        return i18n.t("troubleshoot.action.guide", title=_guide_title(target))
    if kind == "page":
        return i18n.t(f"troubleshoot.action.page.{target}")
    return i18n.t("troubleshoot.action.backup")


class _FaultCard(QFrame):
    """One explained fault: code, cause, solutions, what to do, source."""

    def __init__(
        self,
        fault: Fault,
        parent: QWidget | None = None,
        *,
        technician: bool = False,
        on_action: Callable[[dict[str, str]], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.action_buttons: list[QPushButton] = []
        self.technician_label: QLabel | None = None
        self.setObjectName("warningCard")
        self.setProperty("tone", fault.severity)
        self.setFrameShape(QFrame.NoFrame)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 13, 16, 13)
        layout.setSpacing(5)

        title = QLabel(_localized(fault.title))
        title.setObjectName("warningTitle")
        title.setWordWrap(True)
        layout.addWidget(title)

        code = QLabel(fault.code)
        code.setObjectName("faultCode")
        layout.addWidget(code)

        cause = QLabel(_localized(fault.cause))
        cause.setObjectName("warningBody")
        cause.setWordWrap(True)
        layout.addWidget(cause)

        if fault.solutions:
            heading = QLabel(i18n.t("troubleshoot.solutions"))
            heading.setObjectName("faultHeading")
            layout.addWidget(heading)
        for solution in fault.solutions:
            item = QLabel(f"• {_localized(solution)}")
            item.setObjectName("faultSolution")
            item.setWordWrap(True)
            layout.addWidget(item)

        if technician and fault.technician:
            heading = QLabel(i18n.t("troubleshoot.technician"))
            heading.setObjectName("faultHeading")
            layout.addWidget(heading)
            self.technician_label = QLabel(_localized(fault.technician))
            self.technician_label.setObjectName("faultTechnician")
            self.technician_label.setWordWrap(True)
            layout.addWidget(self.technician_label)

        if fault.actions and on_action is not None:
            row = QHBoxLayout()
            row.setSpacing(8)
            for action in fault.actions:
                button = QPushButton(action_label(action))
                button.setObjectName("faultAction")
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(lambda _c=False, a=action: on_action(a))
                row.addWidget(button)
                self.action_buttons.append(button)
            row.addStretch(1)
            layout.addLayout(row)

        source = QLabel(
            i18n.t("troubleshoot.lookup.source")
            if fault.source == "lookup"
            else i18n.t("troubleshoot.source", source=fault.source)
        )
        source.setObjectName("faultSource")
        source.setWordWrap(True)
        layout.addWidget(source)


class TroubleshootPage(QWidget):
    """Read the state of the connected printer and explain its codes."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        self.session: PrinterSession | None = None
        self.report: FaultReport | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        content = QWidget()
        content.setObjectName("pageContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel(i18n.t("troubleshoot.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        self.subtitle = QLabel(i18n.t("troubleshoot.subtitle"))
        self.subtitle.setObjectName("pageSubtitle")
        self.subtitle.setWordWrap(True)
        layout.addWidget(self.subtitle)

        toolbar = QHBoxLayout()
        self.run_button = QPushButton(i18n.t("troubleshoot.run"))
        self.run_button.setObjectName("primaryButton")
        self.run_button.clicked.connect(self.refresh)
        toolbar.addWidget(self.run_button)
        self.backup_button = QPushButton(i18n.t("troubleshoot.backup_now"))
        self.backup_button.setToolTip(i18n.t("troubleshoot.backup_now_tip"))
        self.backup_button.clicked.connect(self.save_backup)
        self.backup_button.setEnabled(False)
        toolbar.addWidget(self.backup_button)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        #: The last backup of this printer, and what it recorded.
        self.backup_info = QLabel("")
        self.backup_info.setObjectName("guideInfo")
        self.backup_info.setWordWrap(True)
        self.backup_info.setVisible(False)
        layout.addWidget(self.backup_info)

        self.summary = QLabel("")
        self.summary.setObjectName("pageStatus")
        self.summary.setWordWrap(True)
        self.summary.setVisible(False)
        layout.addWidget(self.summary)

        self.faults_host = QWidget()
        self.faults_layout = QVBoxLayout(self.faults_host)
        self.faults_layout.setContentsMargins(0, 0, 0, 0)
        self.faults_layout.setSpacing(8)
        layout.addWidget(self.faults_host)

        self.status_title = QLabel(i18n.t("troubleshoot.status_title"))
        self.status_title.setObjectName("sectionTitle")
        layout.addWidget(self.status_title)

        self.status_table = QTableWidget(0, 2)
        self.status_table.setHorizontalHeaderLabels(
            [i18n.t("troubleshoot.column.field"), i18n.t("troubleshoot.column.value")]
        )
        self.status_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.status_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.status_table.verticalHeader().setVisible(False)
        self.status_table.horizontalHeader().setSectionResizeMode(
            COLUMN_FIELD, QHeaderView.ResizeToContents
        )
        self.status_table.horizontalHeader().setSectionResizeMode(COLUMN_VALUE, QHeaderView.Stretch)
        self.status_table.setMinimumHeight(150)
        layout.addWidget(self.status_table)

        # Code search: explain a code read on a panel, printer connected or not.
        lookup_title = QLabel(i18n.t("troubleshoot.lookup.title"))
        lookup_title.setObjectName("sectionTitle")
        layout.addWidget(lookup_title)
        lookup_hint = QLabel(i18n.t("troubleshoot.lookup.hint"))
        lookup_hint.setObjectName("pageSubtitle")
        lookup_hint.setWordWrap(True)
        layout.addWidget(lookup_hint)
        lookup_row = QHBoxLayout()
        self.lookup_brand = QComboBox()
        for brand in CODE_BRANDS:
            self.lookup_brand.addItem(i18n.t(f"troubleshoot.lookup.brand.{brand}"), brand)
        lookup_row.addWidget(self.lookup_brand)
        self.lookup_input = QLineEdit()
        self.lookup_input.setPlaceholderText(i18n.t("troubleshoot.lookup.placeholder"))
        self.lookup_input.returnPressed.connect(self.lookup)
        lookup_row.addWidget(self.lookup_input, 1)
        lookup_button = QPushButton(i18n.t("troubleshoot.lookup.search"))
        lookup_button.clicked.connect(self.lookup)
        lookup_row.addWidget(lookup_button)
        layout.addLayout(lookup_row)
        self.lookup_host = QWidget()
        self.lookup_layout = QVBoxLayout(self.lookup_host)
        self.lookup_layout.setContentsMargins(0, 0, 0, 0)
        self.lookup_layout.setSpacing(8)
        layout.addWidget(self.lookup_host)
        self.lookup_faults: list[Fault] = []

        layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        self._show_empty()

    # ------------------------------------------------------------- session

    def set_session(self, session: PrinterSession | None) -> None:
        self.session = session
        self.run_button.setEnabled(session is not None)
        self.backup_button.setEnabled(session is not None)
        if session is None:
            self.subtitle.setText(i18n.t("troubleshoot.subtitle"))
            self._show_empty()
            self._update_backup_info()
            return
        self.subtitle.setText(
            i18n.t("troubleshoot.subtitle_device", device=session.device.description)
        )
        brand = str(getattr(getattr(session, "manifest", None), "brand", "")).lower()
        index = self.lookup_brand.findData(brand)
        if index >= 0:
            self.lookup_brand.setCurrentIndex(index)
        self.refresh()
        self._update_backup_info()

    # ------------------------------------------------------------- actions

    def _technician(self) -> bool:
        return bool(getattr(self.main_window, "technician_mode", False))

    def _card(self, fault: Fault) -> _FaultCard:
        return _FaultCard(fault, technician=self._technician(), on_action=self.run_action)

    def redraw(self) -> None:
        """Draw the cards again, after a change of mode."""
        if self.report is not None and self.report.has_faults:
            self._clear_faults()
            for fault in self.report.faults:
                self.faults_layout.addWidget(self._card(fault))
        self._show_lookup()

    def run_action(self, action: dict[str, str]) -> None:
        """Go where the fault is fixed: a page, a guide, or a backup."""
        kind = action.get("type", "")
        target = action.get("target", "")
        if kind == "guide":
            self.main_window.set_page_by_key("maintenance")
            self.main_window.maintenance_page.show_guide(target)
        elif kind == "page":
            self.main_window.set_page_by_key(target)
        elif kind == "backup":
            self.save_backup()

    def save_backup(self) -> None:
        """Back the printer's memory up, with the faults it reports now."""
        if self.session is None:
            self.summary.setText(i18n.t("troubleshoot.backup_requires_session"))
            self.summary.setVisible(True)
            return
        try:
            _backup, path = self.session.take_backup_file(event="diagnostic")
        except Exception as exc:
            self.summary.setText(i18n.t("troubleshoot.backup_failed", error=str(exc)))
            self.summary.setVisible(True)
            return
        self.summary.setText(i18n.t("troubleshoot.backup_done", name=path.name))
        self.summary.setVisible(True)
        backups_page = getattr(self.main_window, "backups_page", None)
        if backups_page is not None:
            backups_page.refresh()
        self._update_backup_info()

    def _update_backup_info(self) -> None:
        latest = self._latest_backup()
        if self.session is None:
            self.backup_info.setVisible(False)
            return
        if latest is None:
            self.backup_info.setText(i18n.t("troubleshoot.backup_none"))
        else:
            faults = latest.header.extra.get("faults")
            if faults is None:
                recorded = i18n.t("troubleshoot.backup_faults_unknown")
            elif faults:
                recorded = i18n.t(
                    "troubleshoot.backup_faults",
                    faults=", ".join(
                        f"{f.get('code', '')} {_localized(f.get('title', {}))}".strip()
                        for f in faults
                    ),
                )
            else:
                recorded = i18n.t("troubleshoot.backup_faults_none")
            self.backup_info.setText(
                i18n.t(
                    "troubleshoot.backup_last",
                    date=latest.header.created_iso.replace("T", " ")[:16],
                    recorded=recorded,
                )
            )
        self.backup_info.setVisible(True)

    def _latest_backup(self) -> Backup | None:
        """The newest backup of the connected printer."""
        if self.session is None:
            return None
        keys = {getattr(getattr(self.session, "device", None), "device_key", "")}
        info = getattr(getattr(self.session, "transport", None), "info", None)
        if info is not None:
            keys.add(info.key())
        latest: Backup | None = None
        for path in backups_dir().glob("*.prnbak"):
            try:
                backup = Backup.read(path)
            except BackupError:
                continue
            if backup.header.device_key not in keys:
                continue
            if latest is None or backup.header.created > latest.header.created:
                latest = backup
        return latest

    # -------------------------------------------------------------- lookup

    def lookup(self) -> None:
        """Explain the code typed in the search field."""
        brand = str(self.lookup_brand.currentData() or "")
        self.lookup_faults = lookup_code(brand, self.lookup_input.text())
        self._show_lookup()

    def _show_lookup(self) -> None:
        while self.lookup_layout.count():
            item = self.lookup_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        for fault in self.lookup_faults:
            self.lookup_layout.addWidget(self._card(fault))

    # ------------------------------------------------------------- reading

    def refresh(self) -> None:
        if self.session is None:
            self._show_empty()
            return

        self.summary.setText(i18n.t("troubleshoot.scanning"))
        self.summary.setVisible(True)
        preferences = getattr(self.main_window, "preferences", None)
        ignore = bool(getattr(preferences, "ignore_cartridge_detection", False))
        try:
            try:
                report = self.session.fault_report(ignore_cartridges=ignore)
            except TypeError:
                # Small stand-ins used by the tests only implement the
                # historical no-argument reader.
                report = self.session.fault_report()
        except Exception as exc:
            self.report = None
            self._clear_faults()
            self._populate_status({})
            self._show_card(
                i18n.t("troubleshoot.failed_title"),
                i18n.t("troubleshoot.failed", error=str(exc)),
                "danger",
            )
            self.summary.setVisible(False)
            return

        self.report = report
        self.summary.setText(
            i18n.t("troubleshoot.summary_faults", count=len(report.faults))
            if report.has_faults
            else i18n.t("troubleshoot.clean")
        )
        self.summary.setVisible(True)
        self._clear_faults()
        if report.has_faults:
            for fault in report.faults:
                self.faults_layout.addWidget(self._card(fault))
        else:
            self._show_card(
                i18n.t("troubleshoot.clean_title"),
                i18n.t("troubleshoot.clean_body"),
                "info",
            )
        if report.reason and not report.has_faults:
            note = QLabel(report.reason)
            note.setObjectName("faultSource")
            note.setWordWrap(True)
            note.setVisible(False)  # the clean card already says it
            self.faults_layout.addWidget(note)
        self._populate_status(report.status_fields)

    def _populate_status(self, fields: dict[str, str]) -> None:
        self.status_table.setRowCount(0)
        for key, value in fields.items():
            row = self.status_table.rowCount()
            self.status_table.insertRow(row)
            label = i18n.t(f"troubleshoot.field.{key}")
            self.status_table.setItem(row, COLUMN_FIELD, QTableWidgetItem(label))
            self.status_table.setItem(row, COLUMN_VALUE, QTableWidgetItem(str(value)))
        visible = bool(fields)
        self.status_title.setVisible(visible)
        self.status_table.setVisible(visible)

    def _show_card(self, title: str, body: str, tone: str) -> None:
        card = QFrame()
        card.setObjectName("warningCard")
        card.setProperty("tone", tone)
        card.setFrameShape(QFrame.NoFrame)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 13, 16, 13)
        layout.setSpacing(5)
        title_label = QLabel(title)
        title_label.setObjectName("warningTitle")
        title_label.setWordWrap(True)
        layout.addWidget(title_label)
        body_label = QLabel(body)
        body_label.setObjectName("warningBody")
        body_label.setWordWrap(True)
        layout.addWidget(body_label)
        self.faults_layout.addWidget(card)

    def _clear_faults(self) -> None:
        while self.faults_layout.count():
            item = self.faults_layout.takeAt(0)
            if item is None:
                continue
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _show_empty(self) -> None:
        self.report = None
        self.summary.setVisible(False)
        self._clear_faults()
        self._populate_status({})
        self._show_card(
            i18n.t("troubleshoot.empty_title"),
            i18n.t("troubleshoot.empty_body"),
            "info",
        )
