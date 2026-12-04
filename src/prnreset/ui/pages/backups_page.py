# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Backup management page.

A backup is a dated image of the maintenance memory. This page lists them,
compares two images, and restores one into the connected printer when the
safety policy allows it. The restore is what the repair trade calls
"flashing the BIOS": no vendor firmware is sent, only the tracked cells.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.backup import Backup, BackupError, diff_payloads
from prnreset.core.paths import backups_dir

__all__ = ["BackupsPage"]

COL_NAME = 0
COL_MODEL = 1
COL_DATE = 2
COL_FIRMWARE = 3
COL_EVENT = 4
COL_SIZE = 5
COL_DEVICE = 6
#: The faults the printer reported when the backup was taken.
COL_FAULTS = 7


class BackupsPage(QWidget):
    """List, verify, compare and restore backups."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        self.session = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel(i18n.t("backups.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        subtitle = QLabel(i18n.t("backups.subtitle"))
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        toolbar = QHBoxLayout()
        refresh_button = QPushButton(i18n.t("action.refresh"))
        refresh_button.clicked.connect(self.refresh)
        toolbar.addWidget(refresh_button)

        compare_button = QPushButton(i18n.t("backups.compare"))
        compare_button.clicked.connect(self.compare_selected)
        toolbar.addWidget(compare_button)

        self.restore_button = QPushButton(i18n.t("backups.restore"))
        self.restore_button.setObjectName("primaryButton")
        self.restore_button.clicked.connect(self.restore_selected)
        self.restore_button.setEnabled(False)
        toolbar.addWidget(self.restore_button)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            [
                i18n.t("backups.column.name"),
                i18n.t("backups.column.model"),
                i18n.t("backups.column.date"),
                i18n.t("backups.column.firmware"),
                i18n.t("backups.column.event"),
                i18n.t("backups.column.size"),
                i18n.t("backups.column.device"),
                i18n.t("backups.column.faults"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_NAME, QHeaderView.Stretch)
        for column in (
            COL_MODEL,
            COL_DATE,
            COL_FIRMWARE,
            COL_EVENT,
            COL_SIZE,
            COL_DEVICE,
            COL_FAULTS,
        ):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        layout.addWidget(self.table, 1)

        self.status = QLabel("")
        self.status.setObjectName("pageStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    # ------------------------------------------------------------- session

    def set_session(self, session) -> None:
        """Bind the page to the connected printer, enabling restore."""
        self.session = session
        can_restore = bool(getattr(session, "can_restore", False)) if session else False
        self.restore_button.setEnabled(can_restore)
        if session is not None and not can_restore:
            self.status.setText(i18n.t("backups.restore_unsupported"))
        elif session is None:
            self.restore_button.setToolTip(i18n.t("backups.restore_requires_session"))
        self.refresh()

    # ---------------------------------------------------------------- list

    def refresh(self) -> None:
        self.table.setRowCount(0)
        directory = backups_dir()
        for path in sorted(directory.glob("*.prnbak")):
            try:
                backup = Backup.read(path)
            except BackupError:
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, COL_NAME, QTableWidgetItem(path.name))
            self.table.setItem(row, COL_MODEL, QTableWidgetItem(backup.header.display_name))
            self.table.setItem(row, COL_DATE, QTableWidgetItem(backup.header.created_iso))
            self.table.setItem(
                row,
                COL_FIRMWARE,
                QTableWidgetItem(backup.header.firmware_version or "—"),
            )
            self.table.setItem(
                row,
                COL_EVENT,
                QTableWidgetItem(self._event_label(backup.header.event)),
            )
            self.table.setItem(row, COL_SIZE, QTableWidgetItem(str(len(backup.payload))))
            self.table.setItem(row, COL_DEVICE, QTableWidgetItem(backup.header.device_description))
            self.table.setItem(row, COL_FAULTS, self._faults_item(backup))
        if self.table.rowCount() == 0:
            self.status.setText(i18n.t("backups.none"))

    @staticmethod
    def _faults_item(backup: Backup) -> QTableWidgetItem:
        """What the printer reported when the backup was taken."""
        faults = backup.header.extra.get("faults")
        if faults is None:
            item = QTableWidgetItem("—")
            item.setToolTip(i18n.t("backups.faults_unknown"))
            return item
        if not faults:
            return QTableWidgetItem(i18n.t("backups.faults_none"))
        language = i18n.current_language()
        lines = []
        for fault in faults:
            title = fault.get("title", {})
            text = title.get(language) or title.get("en") or ""
            lines.append(f"{fault.get('code', '')} — {text}".strip(" —"))
        item = QTableWidgetItem(", ".join(str(f.get("code", "")) for f in faults))
        item.setToolTip(
            i18n.t("backups.faults_tip", checked=backup.header.extra.get("faults_checked", ""))
            + "\n"
            + "\n".join(lines)
        )
        return item

    def _event_label(self, event: str) -> str:
        if not event:
            return "—"
        label = i18n.t(f"backups.event.{event}")
        return event if label == f"backups.event.{event}" else label

    def compare_selected(self) -> None:
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        if len(rows) != 2:
            self.status.setText(i18n.t("backups.select_two"))
            return
        paths = [self._path_for_row(rows[0]), self._path_for_row(rows[1])]
        try:
            first = Backup.read(paths[0])
            second = Backup.read(paths[1])
        except BackupError as exc:
            self.status.setText(str(exc))
            return

        report = diff_payloads(first.payload, second.payload)
        self.status.setText(
            i18n.t("backups.diff_result", count=report.changed_count, summary=report.summary())
        )
        if report.changed:
            preview = "\n".join(
                f"0x{d.offset:04X}: {d.before:02X} -> {d.after:02X}" for d in report.changed[:40]
            )
            self.status.setText(self.status.text() + "\n" + preview)

    # ------------------------------------------------------------- restore

    def restore_selected(self) -> None:
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        if len(rows) != 1:
            self.status.setText(i18n.t("backups.select_one"))
            return
        if self.session is None:
            self.status.setText(i18n.t("backups.restore_requires_session"))
            return
        if not getattr(self.session, "can_restore", False):
            self.status.setText(i18n.t("backups.restore_unsupported"))
            return

        path = self._path_for_row(rows[0])
        try:
            backup = Backup.read(path)
        except BackupError as exc:
            self.status.setText(str(exc))
            return
        if not backup.verify():
            self.status.setText(i18n.t("backups.restore_corrupted"))
            return

        device_key = self.session.device.device_key
        if not self.main_window.policy.is_armed_for(device_key):
            self.status.setText(i18n.t("backups.restore_requires_live"))
            return

        same_device = backup.header.device_key == device_key
        if not same_device and not self._confirm_foreign(backup):
            self.status.setText(i18n.t("backups.restore_cancelled"))
            return

        try:
            outcome = self.session.restore_backup(backup, allow_foreign=not same_device)
        except Exception as exc:
            self.status.setText(i18n.t("backups.restore_failed", error=str(exc)))
            return

        self.status.setText(
            i18n.t(
                "backups.restore_ok",
                written=outcome.written_count,
                failed=outcome.failed_count,
                path=outcome.pre_backup_path or "—",
            )
        )
        self.refresh()

    def _confirm_foreign(self, backup: Backup) -> bool:
        box = QMessageBox(
            QMessageBox.Warning,
            i18n.t("backups.foreign_title"),
            i18n.t(
                "backups.foreign_body",
                model=backup.header.display_name,
                date=backup.header.created_iso,
                device=backup.header.device_description or "—",
            ),
            parent=self,
        )
        box.setIcon(QMessageBox.Warning)
        box.setStandardButtons(QMessageBox.Cancel | QMessageBox.Ok)
        box.button(QMessageBox.Ok).setText(i18n.t("backups.foreign_confirm"))
        box.button(QMessageBox.Cancel).setText(i18n.t("action.cancel"))
        box.setDefaultButton(QMessageBox.Cancel)
        return box.exec() == QMessageBox.Ok

    def _path_for_row(self, row: int) -> Path:
        item = self.table.item(row, COL_NAME)
        return backups_dir() / (item.text() if item else "")
