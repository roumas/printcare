# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Table widget listing the counters of a printer.

The table is the precise view: the identifiers, the raw values, where
they come from. The graphic view — one card and one gauge per counter
— lives in :mod:`prnreset.ui.widgets.counter_card`.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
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


class CounterTable(QWidget):
    """Read-only view of the counters."""

    reset_requested: Callable[[str], None] | None = None

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [
                i18n.t("counter.column.id"),
                i18n.t("counter.column.label"),
                i18n.t("counter.column.value"),
                i18n.t("counter.column.threshold"),
                i18n.t("counter.column.source"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COLUMN_LABEL, QHeaderView.Stretch)
        for column in (COLUMN_ID, COLUMN_VALUE, COLUMN_THRESHOLD, COLUMN_SOURCE):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        # Let the last column absorb the leftover width instead of being
        # clipped by the right edge of the table.
        header.setStretchLastSection(True)
        # The table is the detailed view: keep enough room for a handful
        # of rows even when the cards above take the rest of the page.
        self.setMinimumHeight(120)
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
                value_item = QTableWidgetItem(_format_value(reading.value, counter.unit))
            self.table.setItem(row, COLUMN_VALUE, value_item)

            threshold = (
                "-" if counter.threshold is None else _format_value(counter.threshold, counter.unit)
            )
            self.table.setItem(row, COLUMN_THRESHOLD, QTableWidgetItem(threshold))

            self.table.setItem(row, COLUMN_SOURCE, QTableWidgetItem(counter.kind.value))

        self.empty_label.setVisible(self.table.rowCount() == 0)
        self._fit_height()

    def _fit_height(self) -> None:
        """Size the table to its rows instead of letting it stretch.

        A two-row table stretched over half the page reads as a hole.
        The height follows the content, within bounds that keep the
        scrollbar useful when there are many counters.
        """
        header = self.table.horizontalHeader().sizeHint().height()
        row_height = self.table.verticalHeader().defaultSectionSize()
        frame = 2 * self.table.frameWidth()
        wanted = header + row_height * self.table.rowCount() + frame + 2
        self.table.setFixedHeight(max(120, min(360, wanted)))

    def _emit_reset(self, counter_id: str) -> None:
        if callable(self.reset_requested):
            self.reset_requested(counter_id)


def _format_value(value: object, unit: str | None) -> str:
    """Show a number with its unit, the same way the cards do."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)) and unit == "%":
        return f"{value:g} %"
    return str(value)
