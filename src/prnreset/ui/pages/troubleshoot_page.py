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

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.faults import Fault, FaultReport
from prnreset.core.session import PrinterSession

__all__ = ["TroubleshootPage"]

COLUMN_FIELD = 0
COLUMN_VALUE = 1


def _localized(mapping: dict[str, str]) -> str:
    """Pick the current language, then English, then the first value."""
    language = i18n.current_language()
    return mapping.get(language) or mapping.get("en") or next(iter(mapping.values()), "")


class _FaultCard(QFrame):
    """One explained fault: code, cause, solutions, source."""

    def __init__(self, fault: Fault, parent: QWidget | None = None) -> None:
        super().__init__(parent)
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

        source = QLabel(i18n.t("troubleshoot.source", source=fault.source))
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

        toolbar = QVBoxLayout()
        self.run_button = QPushButton(i18n.t("troubleshoot.run"))
        self.run_button.setObjectName("primaryButton")
        self.run_button.clicked.connect(self.refresh)
        toolbar.addWidget(self.run_button, 0, Qt.AlignLeft)
        layout.addLayout(toolbar)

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
        if session is None:
            self.subtitle.setText(i18n.t("troubleshoot.subtitle"))
            self._show_empty()
            return
        self.subtitle.setText(
            i18n.t("troubleshoot.subtitle_device", device=session.device.description)
        )
        self.refresh()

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
                self.faults_layout.addWidget(_FaultCard(fault))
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
