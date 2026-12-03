# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Supported models page.

A catalogue of every printer model the project knows about, with its
verification status, its counters and the way its manufacturer expects it to
be controlled.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n

__all__ = ["ModelsPage"]

COL_BRAND = 0
COL_MODEL = 1
COL_COUNTERS = 2
COL_STATUS = 3
COL_ID = 4


class ModelsPage(QWidget):
    """Catalogue of supported models."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel(i18n.t("models.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        toolbar = QHBoxLayout()
        self.filter_input = QLineEdit()
        self.filter_input.setPlaceholderText(i18n.t("models.filter_placeholder"))
        self.filter_input.textChanged.connect(self._apply_filter)
        toolbar.addWidget(self.filter_input, 1)

        procedure_button = QPushButton(i18n.t("models.show_procedure"))
        procedure_button.clicked.connect(self._show_procedure)
        toolbar.addWidget(procedure_button)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [
                i18n.t("models.column.brand"),
                i18n.t("models.column.model"),
                i18n.t("models.column.counters"),
                i18n.t("models.column.status"),
                i18n.t("models.column.id"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_MODEL, QHeaderView.Stretch)
        for column in (COL_BRAND, COL_COUNTERS, COL_STATUS, COL_ID):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        layout.addWidget(self.table, 1)

        self.details = QTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(160)
        self.details.setObjectName("modelDetails")
        layout.addWidget(self.details)

        self.table.itemSelectionChanged.connect(self._show_details)

    def refresh(self) -> None:
        registry = self.main_window.registry
        self.table.setRowCount(0)
        for manifest in registry.all():
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, COL_BRAND, QTableWidgetItem(manifest.brand))
            self.table.setItem(row, COL_MODEL, QTableWidgetItem(manifest.display_name))
            self.table.setItem(row, COL_COUNTERS, QTableWidgetItem(str(len(manifest.counters))))
            status = (
                i18n.t("models.status.verified")
                if manifest.verified
                else i18n.t("models.status.unverified")
            )
            self.table.setItem(row, COL_STATUS, QTableWidgetItem(status))
            self.table.setItem(row, COL_ID, QTableWidgetItem(manifest.id))
        self._apply_filter(self.filter_input.text())

    def _apply_filter(self, text: str) -> None:
        needle = text.strip().lower()
        for row in range(self.table.rowCount()):
            visible = True
            if needle:
                cells = []
                for col in (COL_BRAND, COL_MODEL, COL_ID):
                    item = self.table.item(row, col)
                    cells.append(item.text().lower() if item else "")
                visible = any(needle in cell for cell in cells)
            self.table.setRowHidden(row, not visible)

    def _current_manifest_id(self) -> str:
        row = self.table.currentRow()
        if row < 0:
            return ""
        item = self.table.item(row, COL_ID)
        return item.text() if item else ""

    def _show_details(self) -> None:
        manifest_id = self._current_manifest_id()
        if not manifest_id:
            self.details.setPlainText("")
            return
        manifest = self.main_window.registry.get(manifest_id)
        if manifest is None:
            return
        lang = i18n.current_language()
        lines = [
            f"{manifest.display_name}  ({manifest.id})",
            "",
            i18n.t("models.details.counters"),
        ]
        for counter in manifest.counters:
            label = manifest.localized(counter.label, lang)
            lines.append(f"  - {label}: {counter.kind.value}  [{counter.id}]")
        if manifest.protocol.notes:
            lines.append("")
            lines.append(i18n.t("models.details.vendor"))
            for note in manifest.protocol.notes:
                lines.append(f"  - {note.get(lang) or note.get('en', '')}")
        if manifest.service_mode.steps:
            lines.append("")
            lines.append(i18n.t("models.details.service_mode"))
            for step in manifest.service_mode.steps:
                lines.append(f"  - {step.get(lang) or step.get('en', '')}")
        self.details.setPlainText("\n".join(lines))

    def _show_procedure(self) -> None:
        manifest_id = self._current_manifest_id()
        if not manifest_id:
            return
        self.main_window.select_manifest(manifest_id)
