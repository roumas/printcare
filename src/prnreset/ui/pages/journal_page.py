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
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.documentation import MachineDocuments, official_documents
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
        self._current_record: PrinterRecord | None = None
        self._photo_path: Path | None = None
        self._documents = MachineDocuments()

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

        identity_tools = QHBoxLayout()
        identity_tools.setSpacing(16)
        identity_tools.addLayout(self._build_photo_panel())
        identity_tools.addLayout(self._build_documents_panel(), 1)
        right_layout.addLayout(identity_tools)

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

    # ------------------------------------------------------------- identity

    def _build_photo_panel(self) -> QVBoxLayout:
        panel = QVBoxLayout()
        panel.setSpacing(6)

        title = QLabel(i18n.t("journal.photo.title"))
        title.setObjectName("sectionTitle")
        panel.addWidget(title)

        self.photo = QLabel(i18n.t("journal.photo.none"))
        self.photo.setObjectName("machinePhoto")
        self.photo.setFixedSize(200, 150)
        self.photo.setAlignment(Qt.AlignCenter)
        self.photo.setWordWrap(True)
        panel.addWidget(self.photo)

        self.photo_add = QPushButton(i18n.t("journal.photo.add"))
        self.photo_add.clicked.connect(self.add_photo)
        panel.addWidget(self.photo_add)

        buttons = QHBoxLayout()
        buttons.setSpacing(4)
        self.photo_open = QPushButton(i18n.t("journal.photo.open"))
        self.photo_open.clicked.connect(self.open_photo)
        self.photo_remove = QPushButton(i18n.t("journal.photo.remove"))
        self.photo_remove.clicked.connect(self.remove_photo)
        buttons.addWidget(self.photo_open)
        buttons.addWidget(self.photo_remove)
        panel.addLayout(buttons)
        panel.addStretch(1)
        return panel

    def _build_documents_panel(self) -> QVBoxLayout:
        panel = QVBoxLayout()
        panel.setSpacing(6)

        title = QLabel(i18n.t("journal.docs.title"))
        title.setObjectName("sectionTitle")
        panel.addWidget(title)

        self.docs_list = QListWidget()
        self.docs_list.setObjectName("journalDocuments")
        self.docs_list.setMaximumHeight(138)
        self.docs_list.itemDoubleClicked.connect(self._open_document_item)
        self.docs_list.currentItemChanged.connect(lambda *_: self._update_document_buttons())
        panel.addWidget(self.docs_list, 1)

        self.docs_hint = QLabel(i18n.t("journal.docs.none"))
        self.docs_hint.setObjectName("pageSubtitle")
        self.docs_hint.setWordWrap(True)
        panel.addWidget(self.docs_hint)

        buttons = QHBoxLayout()
        buttons.setSpacing(4)
        self.docs_add = QPushButton(i18n.t("journal.docs.add"))
        self.docs_add.clicked.connect(self.add_document)
        self.docs_open = QPushButton(i18n.t("journal.docs.open"))
        self.docs_open.clicked.connect(self.open_document)
        self.docs_remove = QPushButton(i18n.t("journal.docs.remove"))
        self.docs_remove.clicked.connect(self.remove_document)
        buttons.addWidget(self.docs_add)
        buttons.addWidget(self.docs_open)
        buttons.addWidget(self.docs_remove)
        buttons.addStretch(1)
        panel.addLayout(buttons)
        return panel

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
            self._clear_identity()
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
        self.photo_add.setEnabled(has_selection)
        self.photo_open.setEnabled(self._photo_path is not None)
        self.photo_remove.setEnabled(self._photo_path is not None)
        self.docs_add.setEnabled(has_selection)
        self._update_document_buttons()

    def _on_machine_changed(self, current: QListWidgetItem | None, _previous) -> None:
        reference = "" if current is None else str(current.data(Qt.UserRole) or "")
        self._current_reference = reference
        journal = self._journal()
        if journal is None or not reference:
            self.table.setRowCount(0)
            self.details.setText(i18n.t("journal.select_machine"))
            self._clear_identity()
            self._update_buttons()
            return

        record = journal.record_for(reference)
        entries = journal.entries(reference)
        self._current_record = record
        self._populate_details(record, entries)
        self._populate_photo(reference)
        self._populate_documents(record)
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

    def _clear_identity(self) -> None:
        self._current_record = None
        self._photo_path = None
        self.photo.clear()
        self.photo.setText(i18n.t("journal.photo.none"))
        self.photo_add.setText(i18n.t("journal.photo.add"))
        self.docs_list.blockSignals(True)
        self.docs_list.clear()
        self.docs_list.blockSignals(False)
        self.docs_hint.setText(i18n.t("journal.docs.none"))
        self.docs_hint.setVisible(True)
        self._update_document_buttons()

    def _populate_photo(self, reference: str) -> None:
        journal = self._journal()
        path = journal.photo_file(reference) if journal is not None else None
        self._photo_path = path
        if path is None:
            self.photo.clear()
            self.photo.setText(i18n.t("journal.photo.none"))
            self.photo_add.setText(i18n.t("journal.photo.add"))
            return

        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            self.photo.clear()
            self.photo.setText(i18n.t("journal.photo.unreadable"))
            self.photo_add.setText(i18n.t("journal.photo.replace"))
            return

        self.photo.setPixmap(
            pixmap.scaled(
                self.photo.size(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
        )
        self.photo.setToolTip(str(path))
        self.photo_add.setText(i18n.t("journal.photo.replace"))

    def _populate_documents(self, record: PrinterRecord | None) -> None:
        self.docs_list.blockSignals(True)
        self.docs_list.clear()
        try:
            if record is None:
                return
            language = i18n.current_language()
            brand = self._brand_of(record)
            for document in official_documents(
                brand=brand,
                model=record.model or record.manifest_id,
                manifest_id=record.manifest_id,
            ):
                item = QListWidgetItem(
                    i18n.t(
                        "journal.docs.official_item",
                        title=document.localized(language),
                    )
                )
                item.setData(Qt.UserRole, ["official", document.url])
                item.setToolTip(document.url)
                self.docs_list.addItem(item)

            for path in self._documents.list(record.reference):
                item = QListWidgetItem(i18n.t("journal.docs.local_item", name=path.name))
                item.setData(Qt.UserRole, ["local", str(path)])
                item.setToolTip(str(path))
                self.docs_list.addItem(item)
        finally:
            self.docs_list.blockSignals(False)
        self.docs_hint.setVisible(self.docs_list.count() == 0)
        self._update_document_buttons()

    @staticmethod
    def _brand_of(record: PrinterRecord) -> str:
        if "." in record.manifest_id:
            return record.manifest_id.split(".", 1)[0].strip().lower()
        model = (record.model or "").lower()
        for brand in ("epson", "lexmark", "canon", "kyocera", "ricoh", "brother", "hp"):
            if brand in model:
                return brand
        return ""

    def _document_target(self, item: QListWidgetItem | None = None) -> tuple[str, str] | None:
        item = item or self.docs_list.currentItem()
        if item is None:
            return None
        data = item.data(Qt.UserRole)
        if isinstance(data, (list, tuple)) and len(data) == 2:
            return str(data[0]), str(data[1])
        return None

    def _update_document_buttons(self) -> None:
        target = self._document_target()
        self.docs_open.setEnabled(target is not None)
        self.docs_remove.setEnabled(target is not None and target[0] == "local")
        self.docs_add.setEnabled(bool(self._current_reference))

    def _open_document_item(self, item: QListWidgetItem) -> None:
        target = self._document_target(item)
        if target is None:
            return
        kind, value = target
        if kind == "official":
            QDesktopServices.openUrl(QUrl(value))
            return
        path = Path(value)
        if not path.is_file():
            self._show_status(i18n.t("journal.docs.missing", path=str(path)))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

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

    # ----------------------------------------------------------------- photo

    def add_photo(self) -> None:
        reference = self._selected_reference()
        journal = self._journal()
        if journal is None or not reference:
            self._show_status(i18n.t("journal.no_selection"))
            return
        path, _filter = QFileDialog.getOpenFileName(
            self,
            i18n.t("journal.photo.choose"),
            str(Path.home()),
            i18n.t("journal.photo.filter"),
        )
        if not path:
            return
        source = Path(path)
        if QPixmap(str(source)).isNull():
            self._show_status(i18n.t("journal.photo.invalid"))
            return
        try:
            destination = journal.set_photo(reference, source)
        except (OSError, ValueError, KeyError) as exc:
            self._show_status(i18n.t("journal.photo.failed", error=str(exc)))
            return
        self.refresh()
        self._show_status(i18n.t("journal.photo.saved", path=str(destination)))

    def open_photo(self) -> None:
        if self._photo_path is None or not self._photo_path.is_file():
            self._show_status(i18n.t("journal.photo.none"))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._photo_path)))

    def remove_photo(self) -> None:
        reference = self._selected_reference()
        journal = self._journal()
        if journal is None or not reference or self._photo_path is None:
            return
        answer = QMessageBox.question(
            self,
            i18n.t("journal.photo.confirm_title"),
            i18n.t("journal.photo.confirm_body"),
        )
        if answer != QMessageBox.Yes:
            return
        journal.clear_photo(reference)
        self.refresh()
        self._show_status(i18n.t("journal.photo.removed"))

    # ----------------------------------------------------------- documentation

    def add_document(self) -> None:
        reference = self._selected_reference()
        if not reference:
            self._show_status(i18n.t("journal.no_selection"))
            return
        path, _filter = QFileDialog.getOpenFileName(
            self,
            i18n.t("journal.docs.choose"),
            str(Path.home()),
            i18n.t("journal.docs.filter"),
        )
        if not path:
            return
        try:
            destination = self._documents.add(reference, Path(path))
        except (OSError, ValueError) as exc:
            self._show_status(i18n.t("journal.docs.failed", error=str(exc)))
            return
        self._populate_documents(self._current_record)
        self._show_status(i18n.t("journal.docs.saved", path=str(destination)))

    def open_document(self) -> None:
        self._open_document_item(self.docs_list.currentItem())

    def remove_document(self) -> None:
        reference = self._selected_reference()
        target = self._document_target()
        if not reference or target is None or target[0] != "local":
            return
        answer = QMessageBox.question(
            self,
            i18n.t("journal.docs.confirm_title"),
            i18n.t("journal.docs.confirm_body"),
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self._documents.remove(reference, Path(target[1]))
        except (OSError, ValueError) as exc:
            self._show_status(i18n.t("journal.docs.failed", error=str(exc)))
            return
        self._populate_documents(self._current_record)
        self._show_status(i18n.t("journal.docs.removed"))

    # ---------------------------------------------------------------- export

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
        document = build_report_html(
            record,
            entries,
            photo_path=journal.photo_file(reference),
        )
        destination = reports_dir() / report_filename(record)
        try:
            destination.write_text(document, encoding="utf-8")
        except OSError as exc:
            self._show_status(i18n.t("journal.report_failed", error=str(exc)))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(destination)))
        self._show_status(i18n.t("journal.report_saved", path=str(destination)))
