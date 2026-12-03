# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tables describing a maintenance plan before it is applied.

Two views: the counter-level proposal (*this counter would go from 24 % to
0 %*) and the cell-level detail (*these bytes would be written*). Neither
writes anything; they exist so a reset is never a surprise.
"""

from __future__ import annotations

from PySide6.QtGui import QColor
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
from prnreset.core.models import PrinterManifest
from prnreset.core.plan import MaintenancePlan

__all__ = ["CellChangeTable", "ProposalTable"]

PROPOSAL_COUNTER = 0
PROPOSAL_CURRENT = 1
PROPOSAL_PROPOSED = 2
PROPOSAL_ACTION = 3

CELL_ADDRESS = 0
CELL_BEFORE = 1
CELL_AFTER = 2
CELL_REASON = 3

#: The colour of a proposed value, a little stronger than the current one.
PROPOSED_COLOR = QColor("#1d4ed8")
MUTED_COLOR = QColor("#8b93a1")


class ProposalTable(QWidget):
    """One row per counter: current value, proposed value, action."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            [
                i18n.t("read.plan.column.counter"),
                i18n.t("read.plan.column.current"),
                i18n.t("read.plan.column.proposed"),
                i18n.t("read.plan.column.action"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(PROPOSAL_COUNTER, QHeaderView.Stretch)
        for column in (PROPOSAL_CURRENT, PROPOSAL_PROPOSED, PROPOSAL_ACTION):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        header.setStretchLastSection(True)
        self.setMinimumHeight(110)
        layout.addWidget(self.table)

        self.empty_label = QLabel(i18n.t("read.plan.none"))
        self.empty_label.setObjectName("pageSubtitle")
        self.empty_label.setWordWrap(True)
        self.empty_label.setVisible(False)
        layout.addWidget(self.empty_label)

    def populate(self, plan: MaintenancePlan, manifest: PrinterManifest) -> None:
        self.table.setRowCount(0)
        units = {counter.id: counter.unit for counter in manifest.counters}
        labels = {
            counter.id: manifest.localized(counter.label, i18n.current_language())
            for counter in manifest.counters
        }

        for proposal in plan.counters:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(
                row,
                PROPOSAL_COUNTER,
                QTableWidgetItem(labels.get(proposal.counter_id, proposal.counter_id)),
            )
            unit = units.get(proposal.counter_id)

            current_item = QTableWidgetItem(_format(proposal.current, unit))
            current_item.setForeground(MUTED_COLOR)
            self.table.setItem(row, PROPOSAL_CURRENT, current_item)

            proposed_item = QTableWidgetItem(_format(proposal.proposed, unit))
            proposed_item.setForeground(PROPOSED_COLOR)
            self.table.setItem(row, PROPOSAL_PROPOSED, proposed_item)

            action_item = QTableWidgetItem(_action_word(proposal))
            if not proposal.writable:
                action_item.setForeground(MUTED_COLOR)
            self.table.setItem(row, PROPOSAL_ACTION, action_item)

        self.empty_label.setVisible(self.table.rowCount() == 0)
        self._fit_height()

    def _fit_height(self) -> None:
        header = self.table.horizontalHeader().sizeHint().height()
        row_height = self.table.verticalHeader().defaultSectionSize()
        frame = 2 * self.table.frameWidth()
        wanted = header + row_height * self.table.rowCount() + frame + 2
        self.table.setFixedHeight(max(110, min(300, wanted)))


class CellChangeTable(QWidget):
    """The cell-level detail: address, value before, value after, role."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            [
                i18n.t("read.memory.column.address"),
                i18n.t("read.memory.column.before"),
                i18n.t("read.memory.column.after"),
                i18n.t("read.memory.column.reason"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(CELL_REASON, QHeaderView.Stretch)
        for column in (CELL_ADDRESS, CELL_BEFORE, CELL_AFTER):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.setVisible(False)
        layout.addWidget(self.table)

    def populate(self, plan: MaintenancePlan) -> None:
        changes = plan.effective_changes
        self.table.setRowCount(0)
        for change in changes:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(
                row,
                CELL_ADDRESS,
                QTableWidgetItem(f"0x{change.address:04X} ({change.address})"),
            )
            before = "-" if change.before is None else _byte(change.before)
            self.table.setItem(row, CELL_BEFORE, QTableWidgetItem(before))
            after_item = QTableWidgetItem(_byte(change.after))
            after_item.setForeground(PROPOSED_COLOR)
            self.table.setItem(row, CELL_AFTER, after_item)
            self.table.setItem(row, CELL_REASON, QTableWidgetItem(_reason_word(change.reason)))

        self.setVisible(bool(changes))
        self._fit_height()

    def _fit_height(self) -> None:
        header = self.table.horizontalHeader().sizeHint().height()
        row_height = self.table.verticalHeader().defaultSectionSize()
        frame = 2 * self.table.frameWidth()
        wanted = header + row_height * self.table.rowCount() + frame + 2
        self.table.setFixedHeight(max(100, min(260, wanted)))


def _format(value: object, unit: str | None) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)) and unit == "%":
        return f"{value:g} %"
    return str(value)


def _action_word(proposal) -> str:
    if not proposal.writable:
        return i18n.t("read.plan.action.read_only")
    if proposal.proposed is None:
        return "-"
    if proposal.proposed == proposal.current:
        return i18n.t("read.plan.action.unchanged")
    if isinstance(proposal.proposed, (int, float)) and proposal.proposed == 0:
        return i18n.t("read.plan.action.reset")
    return i18n.t("read.plan.action.change")


def _byte(value: int) -> str:
    return f"{value} (0x{value:02X})"


def _reason_word(reason: str) -> str:
    return i18n.t(f"read.memory.reason.{reason}")
