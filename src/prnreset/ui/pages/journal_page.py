# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Per-printer maintenance journal page.

A repair shop does not follow a model, it follows a machine. This page lists
every printer the tool has met, shows the dated events of the selected one,
and produces the two artefacts a customer expects: a CSV/JSON export and a
printable intervention report.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.journal import JournalEntry, PrinterRecord
from prnreset.core.paths import reports_dir
from prnreset.core.report import build_report_html, report_filename

__all__ = ["JournalPage"]

COL_DATE = 0
COL_KIND = 1
COL_SUMMARY = 2
COL_FIRMWARE = 3


class JournalPage(QWidget):
    """Machine list, dated event history, exports and printable report."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        self._current_reference = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel(i18n.t("journal.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        self.subtitle = QLabel(i18n.t("journal.subtitle"))
        self.subtitle.setObjectName("pageSubtitle")
        self.subtitle.setWordWrap(True)
        layout.addWidget(self.subtitle)

        toolbar = QHBoxLayout()
        refresh_button = QPushButton(i18n.t("action.refresh"))
        refresh_button.clicked.connect(self.refresh)
        toolbar.addWidget(refresh_button)

        self.report_button = QPushButton(i18n.t("journal.report"))
        self.report_button.setObjectName("primaryButton")
        self.report_button.clicked.connect(self.open_report)
        toolbar.addWidget(self.report_button)

        self.csv_button = QPushButton(i18n.t("journal.export_csv"))
        self.csv_button.clicked.connect(self.export_csv)
        toolbar.addWidget(self.csv_button)

        self.json_button = QPushButton(i18n.t("journal.export_json"))
        self.json_button.clicked.connect(self.export_json)
        toolbar.addWidget(self.json_button)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)

        machines_title = QLabel(i18n.t("journal.machines_title"))
        machines_title.setObjectName("sectionTitle")
        left_layout.addWidget(machines_title)

        self.machine_list = QListWidget()
        self.machine_list.setObjectName("journalMachines")
        self.machine_list.currentItemChanged.connect(self._on_machine_changed)
        left_layout.addWidget(self.machine_list, 1)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)

        self.details = QLabel(i18n.t("journal.select_machine"))
        self.details.setObjectName("journalDetails")
        self.details.setWordWrap(True)
        right_layout.addWidget(self.details)

        events_title = QLabel(i18n.t("journal.events_title"))
        events_title.setObjectName("sectionTitle")
        right_layout.addWidget(events_title)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            [
                i18n.t("journal.column.date"),
                i18n.t("journal.column.kind"),
                i18n.t("journal.column.summary"),
                i18n.t("journal.column.firmware"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_DATE, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_KIND, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_SUMMARY, QHeaderView.Stretch)
        header.setSectionResizeMode(COL_FIRMWARE, QHeaderView.ResizeToContents)
        right_layout.addWidget(self.table, 1)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([280, 700])
        layout.addWidget(splitter, 1)

        self.empty_label = QLabel(i18n.t("journal.empty_body"))
        self.empty_label.setObjectName("pageSubtitle")
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)

        self.status = QLabel("")
        self.status.setObjectName("pageStatus")
        self.status.setWordWrap(True)
        self.status.setVisible(False)
        layout.addWidget(self.status)

        self._update_buttons()

    # ---------------------------------------------------------------- state

    def _journal(self):
        return getattr(self.main_window, "journal", None)

    def refresh(self) -> None:
        """Reload the machine list from disk, keeping the current selection."""
        journal = self._journal()
        previous = self._current_reference
        self.machine_list.blockSignals(True)
        self.machine_list.clear()
        records = journal.machines() if journal is not None else []
        selected_row = -1
        for row, record in enumerate(records):
            item = QListWidgetItem(self._describe_machine(record))
            item.setData(Qt.UserRole, record.reference)
            item.setToolTip(record.reference)
            self.machine_list.addItem(item)
            if record.reference == previous:
                selected_row = row
        self.machine_list.blockSignals(False)

        self.empty_label.setVisible(not records)
        if records:
            if selected_row < 0:
                selected_row = 0
            self.machine_list.setCurrentRow(selected_row)
        else:
            self._current_reference = ""
            self.table.setRowCount(0)
            self.details.setText(i18n.t("journal.select_machine"))
        self._update_buttons()

    def _describe_machine(self, record: PrinterRecord) -> str:
        name = record.display_name
        if record.last_seen_iso:
            return f"{name}\n{i18n.t('journal.last_seen', date=record.last_seen_iso)}"
        return name

    def _selected_reference(self) -> str:
        item = self.machine_list.currentItem()
        if item is None:
            return ""
        return str(item.data(Qt.UserRole) or "")

    def _update_buttons(self) -> None:
        has_selection = bool(self._selected_reference())
        self.report_button.setEnabled(has_selection)
        self.csv_button.setEnabled(has_selection)
        self.json_button.setEnabled(has_selection)

    def _on_machine_changed(self, current: QListWidgetItem | None, _previous) -> None:
        reference = "" if current is None else str(current.data(Qt.UserRole) or "")
        self._current_reference = reference
        journal = self._journal()
        if journal is None or not reference:
            self.table.setRowCount(0)
            self.details.setText(i18n.t("journal.select_machine"))
            self._update_buttons()
            return

        record = journal.record_for(reference)
        entries = journal.entries(reference)
        self._populate_details(record, entries)
        self._populate_events(entries)
        self._update_buttons()

    # -------------------------------------------------------------- display

    def _populate_details(
        self,
        record: PrinterRecord | None,
        entries: list[JournalEntry],
    ) -> None:
        if record is None:
            self.details.setText(i18n.t("journal.select_machine"))
            return
        lines = [
            f"<b>{record.model or record.manifest_id or record.reference}</b>",
            i18n.t("journal.identity.serial", value=record.serial or "—"),
            i18n.t("journal.identity.device", value=record.device_key or "—"),
            i18n.t("journal.identity.firmware", value=record.firmware or "—"),
            i18n.t("journal.identity.first_seen", value=record.first_seen_iso or "—"),
            i18n.t("journal.identity.last_seen", value=record.last_seen_iso or "—"),
            i18n.t("journal.identity.events", value=len(entries)),
        ]
        self.details.setText("<br>".join(lines))

    def _populate_events(self, entries: list[JournalEntry]) -> None:
        self.table.setRowCount(0)
        for entry in reversed(entries):
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, COL_DATE, QTableWidgetItem(entry.iso))
            self.table.setItem(
                row,
                COL_KIND,
                QTableWidgetItem(i18n.t(f"journal.kind.{entry.kind}")),
            )
            self.table.setItem(row, COL_SUMMARY, QTableWidgetItem(entry.summary))
            self.table.setItem(row, COL_FIRMWARE, QTableWidgetItem(entry.firmware))

    # -------------------------------------------------------------- actions

    def _show_status(self, text: str) -> None:
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def export_csv(self) -> None:
        self._export("csv")

    def export_json(self) -> None:
        self._export("json")

    def _export(self, extension: str) -> None:
        journal = self._journal()
        reference = self._selected_reference()
        if journal is None or not reference:
            self._show_status(i18n.t("journal.no_selection"))
            return

        suggested = f"{reference}.{extension}"
        path, _filter = QFileDialog.getSaveFileName(
            self,
            i18n.t(f"journal.export_{extension}"),
            str(Path.home() / suggested),
            i18n.t(f"journal.filter_{extension}"),
        )
        if not path:
            return
        try:
            destination = Path(path)
            if extension == "csv":
                journal.export_csv(reference, destination)
            else:
                journal.export_json(reference, destination)
        except OSError as exc:
            self._show_status(i18n.t("journal.export_failed", error=str(exc)))
            return
        self._show_status(i18n.t("journal.export_saved", path=str(destination)))

    def open_report(self) -> None:
        journal = self._journal()
        reference = self._selected_reference()
        if journal is None or not reference:
            self._show_status(i18n.t("journal.no_selection"))
            return

        record = journal.record_for(reference)
        if record is None:
            self._show_status(i18n.t("journal.no_selection"))
            return
        entries = journal.entries(reference)
        document = build_report_html(record, entries)
        destination = reports_dir() / report_filename(record)
        try:
            destination.write_text(document, encoding="utf-8")
        except OSError as exc:
            self._show_status(i18n.t("journal.report_failed", error=str(exc)))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(destination)))
        self._show_status(i18n.t("journal.report_saved", path=str(destination)))
