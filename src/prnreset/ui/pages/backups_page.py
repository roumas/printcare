# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Backup management page."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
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
COL_SIZE = 3
COL_DEVICE = 4


class BackupsPage(QWidget):
    """List, verify and compare backups."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel(i18n.t("backups.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        toolbar = QHBoxLayout()
        refresh_button = QPushButton(i18n.t("action.refresh"))
        refresh_button.clicked.connect(self.refresh)
        toolbar.addWidget(refresh_button)

        compare_button = QPushButton(i18n.t("backups.compare"))
        compare_button.clicked.connect(self.compare_selected)
        toolbar.addWidget(compare_button)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [
                i18n.t("backups.column.name"),
                i18n.t("backups.column.model"),
                i18n.t("backups.column.date"),
                i18n.t("backups.column.size"),
                i18n.t("backups.column.device"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_NAME, QHeaderView.Stretch)
        for column in (COL_MODEL, COL_DATE, COL_SIZE, COL_DEVICE):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        layout.addWidget(self.table, 1)

        self.status = QLabel("")
        self.status.setObjectName("pageStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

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
            self.table.setItem(row, COL_SIZE, QTableWidgetItem(str(len(backup.payload))))
            self.table.setItem(row, COL_DEVICE, QTableWidgetItem(backup.header.device_description))
        if self.table.rowCount() == 0:
            self.status.setText(i18n.t("backups.none"))

    def compare_selected(self) -> None:
        rows = sorted(index.row() for index in self.table.selectedIndexes())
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

    def _path_for_row(self, row: int) -> Path:
        item = self.table.item(row, COL_NAME)
        return backups_dir() / (item.text() if item else "")
