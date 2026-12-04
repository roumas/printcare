# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Table of the usage counters of a printer.

Waste counters say how full a pad is; usage counters say how much the machine
has worked — print passes, scans, cleanings. They are read from the same
maintenance memory, but a reset leaves them alone, which the table states
above itself.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.epson_usage import UsageReading

__all__ = ["UsageTable"]

COLUMN_LABEL = 0
COLUMN_VALUE = 1
COLUMN_UNIT = 2

#: Thin space used as the thousands separator, as French typography expects.
THIN_SPACE = "\u202f"


def format_count(value: int) -> str:
    """Format a count with thousands separators, never in scientific notation."""
    return f"{value:,}".replace(",", THIN_SPACE)


class UsageTable(QWidget):
    """Read-only table of the usage counters."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(
            [
                i18n.t("usage.column.counter"),
                i18n.t("usage.column.value"),
                i18n.t("usage.column.unit"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(False)
        self.table.setMinimumHeight(150)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COLUMN_LABEL, QHeaderView.Stretch)
        header.setSectionResizeMode(COLUMN_VALUE, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COLUMN_UNIT, QHeaderView.ResizeToContents)

        layout.addWidget(self.table)

    def populate(self, readings: list[UsageReading]) -> None:
        self.table.setRowCount(0)
        for reading in readings:
            row = self.table.rowCount()
            self.table.insertRow(row)

            label = QTableWidgetItem(i18n.t(f"usage.{reading.counter_id}"))
            label.setData(Qt.UserRole, reading.counter_id)
            self.table.setItem(row, COLUMN_LABEL, label)

            value = QTableWidgetItem(format_count(reading.value))
            value.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(row, COLUMN_VALUE, value)

            unit = i18n.t(f"usage.unit.{reading.unit}") if reading.unit else ""
            self.table.setItem(row, COLUMN_UNIT, QTableWidgetItem(unit))

        self.table.setVisible(bool(readings))
