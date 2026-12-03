# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Table widget listing the counters of a printer."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.driver import CounterReading
from prnreset.core.models import PrinterManifest

__all__ = ["CounterTable"]

COLUMN_ID = 0
COLUMN_LABEL = 1
COLUMN_VALUE = 2
COLUMN_THRESHOLD = 3
COLUMN_SOURCE = 4
COLUMN_WRITABLE = 5


class CounterTable(QWidget):
    """Read-only view of the counters, with a per-row reset button."""

    reset_requested: Callable[[str], None] | None = None

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            [
                i18n.t("counter.column.id"),
                i18n.t("counter.column.label"),
                i18n.t("counter.column.value"),
                i18n.t("counter.column.threshold"),
                i18n.t("counter.column.source"),
                i18n.t("counter.column.action"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COLUMN_LABEL, QHeaderView.Stretch)
        for column in (COLUMN_ID, COLUMN_VALUE, COLUMN_THRESHOLD, COLUMN_SOURCE, COLUMN_WRITABLE):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        layout.addWidget(self.table)

        self.empty_label = QLabel(i18n.t("counter.empty"))
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setVisible(False)
        layout.addWidget(self.empty_label)

    def populate(
        self,
        manifest: PrinterManifest,
        readings: list[CounterReading],
    ) -> None:
        """Fill the table from a manifest and the latest readings."""
        self.table.setRowCount(0)
        reading_map = {r.counter_id: r for r in readings}

        for counter in manifest.counters:
            row = self.table.rowCount()
            self.table.insertRow(row)

            self.table.setItem(row, COLUMN_ID, QTableWidgetItem(counter.id))
            self.table.setItem(
                row,
                COLUMN_LABEL,
                QTableWidgetItem(manifest.localized(counter.label, i18n.current_language())),
            )

            reading = reading_map.get(counter.id)
            if reading is None:
                value_item = QTableWidgetItem("-")
            elif reading.error:
                value_item = QTableWidgetItem(reading.error)
                value_item.setToolTip(reading.error)
                value_item.setForeground(Qt.red)
            elif reading.value is None:
                # The printer knows the part but does not report this value.
                value_item = QTableWidgetItem("-")
            else:
                value_item = QTableWidgetItem(str(reading.value))
            self.table.setItem(row, COLUMN_VALUE, value_item)

            threshold = "-" if counter.threshold is None else str(counter.threshold)
            self.table.setItem(row, COLUMN_THRESHOLD, QTableWidgetItem(threshold))

            self.table.setItem(row, COLUMN_SOURCE, QTableWidgetItem(counter.kind.value))

            if counter.writable:
                button = QPushButton(i18n.t("action.reset"))
                button.setObjectName("resetButton")
                button.clicked.connect(lambda _checked=False, cid=counter.id: self._emit_reset(cid))
                self.table.setCellWidget(row, COLUMN_WRITABLE, button)
            else:
                self.table.setItem(row, COLUMN_WRITABLE, QTableWidgetItem("-"))

        self.empty_label.setVisible(self.table.rowCount() == 0)

    def _emit_reset(self, counter_id: str) -> None:
        if callable(self.reset_requested):
            self.reset_requested(counter_id)
