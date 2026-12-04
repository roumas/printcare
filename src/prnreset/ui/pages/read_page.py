# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Counter reading page.

Shows the counters of the connected printer, the raw maintenance memory
(the "BIOS" of the machine) and the modifications a reset would make,
before anything is written.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.driver import Driver
from prnreset.core.plan import MaintenancePlan
from prnreset.core.session import PrinterSession
from prnreset.core.transport import TransportError
from prnreset.ui.widgets.counter_card import CounterCard
from prnreset.ui.widgets.counter_table import CounterTable
from prnreset.ui.widgets.ink_card import InkCard
from prnreset.ui.widgets.memory_view import MemoryView
from prnreset.ui.widgets.plan_table import CellChangeTable, ProposalTable
from prnreset.ui.widgets.usage_table import UsageTable

__all__ = ["ReadPage"]


class ReadPage(QWidget):
    """Read the counters, show the memory, and request a reset."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        self.session: PrinterSession | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # The page scrolls: with many counters, the cards, the plan and the
        # memory dump together are taller than the window, and nothing must
        # ever be clipped at the bottom.
        self.content = QWidget()
        self.content.setObjectName("pageContent")
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel(i18n.t("read.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        self.subtitle = QLabel(i18n.t("read.subtitle"))
        self.subtitle.setObjectName("pageSubtitle")
        self.subtitle.setWordWrap(True)
        layout.addWidget(self.subtitle)

        toolbar = QHBoxLayout()
        self.refresh_button = QPushButton(i18n.t("action.refresh"))
        self.refresh_button.setObjectName("primaryButton")
        self.refresh_button.clicked.connect(self.refresh)
        toolbar.addWidget(self.refresh_button)

        self.backup_button = QPushButton(i18n.t("action.backup"))
        self.backup_button.clicked.connect(self.take_backup)
        toolbar.addWidget(self.backup_button)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        self.cartridge_check = QCheckBox(i18n.t("read.cartridge_toggle"))
        self.cartridge_check.setToolTip(i18n.t("read.cartridge_toggle_tip"))
        self.cartridge_check.setChecked(self._cartridges_ignored())
        self.cartridge_check.toggled.connect(self._on_cartridge_toggled)
        layout.addWidget(self.cartridge_check)

        self.empty_panel = self._build_empty_panel()
        layout.addWidget(self.empty_panel)

        self.data_host = QWidget()
        data = QVBoxLayout(self.data_host)
        data.setContentsMargins(0, 0, 0, 0)
        data.setSpacing(10)
        layout.addWidget(self.data_host)

        # The cards: one per counter, with its gauge.
        self.cards_host = QWidget()
        self.cards_layout = QGridLayout(self.cards_host)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(12)
        data.addWidget(self.cards_host)

        # The ink cartridges: a second set of gauges, read from the status
        # block rather than from the EEPROM.
        self.ink_title = QLabel(i18n.t("ink.title"))
        self.ink_title.setObjectName("sectionTitle")
        data.addWidget(self.ink_title)

        self.ink_hint = QLabel(i18n.t("ink.subtitle"))
        self.ink_hint.setObjectName("pageSubtitle")
        self.ink_hint.setWordWrap(True)
        data.addWidget(self.ink_hint)

        self.ink_host = QWidget()
        self.ink_layout = QGridLayout(self.ink_host)
        self.ink_layout.setContentsMargins(0, 0, 0, 0)
        self.ink_layout.setSpacing(10)
        data.addWidget(self.ink_host)

        # The usage counters: how much the machine has worked.
        self.usage_title = QLabel(i18n.t("usage.title"))
        self.usage_title.setObjectName("sectionTitle")
        data.addWidget(self.usage_title)

        self.usage_hint = QLabel(i18n.t("usage.subtitle"))
        self.usage_hint.setObjectName("pageSubtitle")
        self.usage_hint.setWordWrap(True)
        data.addWidget(self.usage_hint)

        self.usage_table = UsageTable()
        data.addWidget(self.usage_table)

        # The confirmations come before the technical tables: they guard
        # the reset buttons of the cards, so they must stay in view.
        self.physical_check = QCheckBox(i18n.t("read.physical_replaced"))
        self.physical_check.setToolTip(i18n.t("read.physical_replaced_tip"))
        data.addWidget(self.physical_check)

        self.leased_check = QCheckBox(i18n.t("read.leased_device"))
        data.addWidget(self.leased_check)

        # What a reset would do, counter by counter.
        self.plan_title = QLabel(i18n.t("read.plan.title"))
        self.plan_title.setObjectName("sectionTitle")
        data.addWidget(self.plan_title)

        self.plan_hint = QLabel(i18n.t("read.plan.hint_dry"))
        self.plan_hint.setObjectName("pageSubtitle")
        self.plan_hint.setWordWrap(True)
        data.addWidget(self.plan_hint)

        self.proposal_table = ProposalTable()
        data.addWidget(self.proposal_table)

        self.plan_summary = QLabel("")
        self.plan_summary.setObjectName("planSummary")
        self.plan_summary.setWordWrap(True)
        data.addWidget(self.plan_summary)

        # The raw memory, then the cells the plan touches.
        self.memory_title = QLabel(i18n.t("read.memory.title"))
        self.memory_title.setObjectName("sectionTitle")
        data.addWidget(self.memory_title)

        self.memory_hint = QLabel(i18n.t("read.memory.hint_empty"))
        self.memory_hint.setObjectName("pageSubtitle")
        self.memory_hint.setWordWrap(True)
        data.addWidget(self.memory_hint)

        self.memory_view = MemoryView()
        data.addWidget(self.memory_view)

        self.cell_table = CellChangeTable()
        data.addWidget(self.cell_table)

        self.memory_detail = QLabel("")
        self.memory_detail.setObjectName("memoryDetail")
        self.memory_detail.setWordWrap(True)
        self.memory_detail.setVisible(False)
        data.addWidget(self.memory_detail)

        # The detailed view of every counter, identifier and source.
        self.counter_table = CounterTable()
        self.counter_table.reset_requested = self.request_reset
        data.addWidget(self.counter_table)

        self.status = QLabel("")
        self.status.setObjectName("pageStatus")
        self.status.setWordWrap(True)
        self.status.setVisible(False)
        layout.addWidget(self.status)

        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self.content)
        outer.addWidget(scroll)

        layout.addStretch(1)
        self._show_empty_state()

    def _build_empty_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("emptyState")
        panel.setFrameShape(QFrame.NoFrame)

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(8)

        title = QLabel(i18n.t("read.empty_title"))
        title.setObjectName("emptyTitle")
        layout.addWidget(title)

        body = QLabel(i18n.t("read.empty_body"))
        body.setObjectName("emptyBody")
        body.setWordWrap(True)
        layout.addWidget(body)

        self.empty_button = QPushButton(i18n.t("action.go_detect"))
        self.empty_button.setObjectName("primaryButton")
        self.empty_button.setCursor(Qt.PointingHandCursor)
        self.empty_button.clicked.connect(lambda: self.main_window.set_page_by_key("detect"))
        layout.addWidget(self.empty_button, 0, Qt.AlignLeft)

        return panel

    def set_session(self, session: PrinterSession | None) -> None:
        self.session = session
        self.refresh_button.setEnabled(session is not None)
        self.backup_button.setEnabled(session is not None)
        if session is not None:
            self.subtitle.setText(i18n.t("read.subtitle_device", device=session.device.description))
            self.empty_panel.setVisible(False)
            self.data_host.setVisible(True)
        else:
            self.subtitle.setText(i18n.t("read.subtitle"))
            self._show_empty_state()
        self.refresh()

    def refresh(self) -> None:
        if self.session is None:
            self._show_empty_state()
            return
        try:
            readings = self.session.refresh_counters()
            plan = self.session.maintenance_plan()
        except TransportError as exc:
            self._show_status(str(exc))
            return
        # Keep a message from a backup or a reset: only collapse the label
        # when there is nothing to show.
        self.status.setVisible(bool(self.status.text()))
        self.counter_table.populate(self.session.manifest, readings)
        self._populate_cards(readings)
        self._populate_ink()
        self._populate_usage()
        self._populate_plan(plan)
        # The cards and the tables change the height of the page: run the
        # layout now, otherwise the widgets below keep the geometry they
        # had before the tables were sized and overlap them.
        layout = self.content.layout()
        if layout is not None:
            layout.activate()

    def _show_empty_state(self) -> None:
        """No connection: explain what to do instead of showing a hole."""
        self.empty_panel.setVisible(True)
        self.data_host.setVisible(False)
        self._clear_cards()
        self._clear_ink()
        self._set_usage_visible(False)
        self._show_status("")

    def _show_status(self, text: str) -> None:
        """Show a message, or collapse the label when there is nothing to say."""
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def _clear_cards(self) -> None:
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            if item is None:
                continue
            widget = item.widget()
            if widget is not None:
                # Detaching the widget hides it at once: a deferred
                # deletion would leave the old cards on screen until the
                # event loop comes back.
                widget.setParent(None)
                widget.deleteLater()

    def _populate_cards(self, readings) -> None:
        """One card per counter, with its gauge."""
        self._clear_cards()
        if self.session is None:
            return

        reading_map = {reading.counter_id: reading for reading in readings}
        language = i18n.current_language()
        columns = 3
        for index, counter in enumerate(self.session.manifest.counters):
            reading = reading_map.get(counter.id)
            card = CounterCard(
                counter,
                label=self.session.manifest.localized(counter.label, language),
                value=None if reading is None else reading.value,
                error=None if reading is None else reading.error,
                writable=counter.writable,
                on_reset=self.request_reset,
            )
            self.cards_layout.addWidget(card, index // columns, index % columns)
        for column in range(columns):
            self.cards_layout.setColumnStretch(column, 1)

    def update_mode_hint(self) -> None:
        """Reflect the current safety mode above the proposal table."""
        self.plan_hint.setText(
            i18n.t("read.plan.hint_live")
            if not self.main_window.policy.dry_run
            else i18n.t("read.plan.hint_dry")
        )

    # ------------------------------------------------------- ink and usage

    def _aux(self, name: str):
        """Call an optional session reader without breaking the page.

        The read page works with a real :class:`PrinterSession`, but the
        tests and the CLI pass small stand-ins that only implement the
        counter reads. A missing or failing auxiliary reader must leave its
        section empty, never take the whole page down.
        """
        if self.session is None:
            return None
        reader = getattr(self.session, name, None)
        if not callable(reader):
            return None
        try:
            return reader()
        except Exception:
            return None

    def _clear_ink(self) -> None:
        while self.ink_layout.count():
            item = self.ink_layout.takeAt(0)
            if item is None:
                continue
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _cartridges_ignored(self) -> bool:
        preferences = getattr(self.main_window, "preferences", None)
        return bool(getattr(preferences, "ignore_cartridge_detection", False))

    def _on_cartridge_toggled(self, checked: bool) -> None:
        """Persist the choice and stop showing ink levels at once."""
        self.main_window.set_ignore_cartridges(checked)
        if checked:
            self._clear_ink()
            self._set_ink_visible(False)
        else:
            self._populate_ink()

    def _set_ink_visible(self, visible: bool) -> None:
        self.ink_title.setVisible(visible)
        self.ink_hint.setVisible(visible)
        self.ink_host.setVisible(visible)

    def _populate_ink(self) -> None:
        """One card per cartridge, when the printer reports its inks."""
        self._clear_ink()
        if self._cartridges_ignored():
            # The operator chose to use third-party cartridges: the levels
            # the firmware reports are meaningless, so they are not shown.
            self._set_ink_visible(False)
            return
        inks = self._aux("ink_levels") or []
        self._set_ink_visible(bool(inks))
        if not inks:
            return
        columns = 3
        for index, ink in enumerate(inks):
            self.ink_layout.addWidget(InkCard(ink), index // columns, index % columns)
        for column in range(columns):
            self.ink_layout.setColumnStretch(column, 1)

    def _set_usage_visible(self, visible: bool) -> None:
        self.usage_title.setVisible(visible)
        self.usage_hint.setVisible(visible)
        self.usage_table.setVisible(visible)

    def _populate_usage(self) -> None:
        readings = self._aux("usage_readings") or []
        self._set_usage_visible(bool(readings))
        self.usage_table.populate(readings)
        self.usage_table.setVisible(bool(readings))

    def _populate_plan(self, plan: MaintenancePlan) -> None:
        if self.session is None:
            return

        self.proposal_table.populate(plan, self.session.manifest)
        self.update_mode_hint()

        if plan.storage_available:
            self.memory_view.setVisible(True)
            self.memory_view.set_plan(plan)
            self.cell_table.populate(plan)
            self.memory_hint.setText(
                i18n.t(
                    "read.memory.hint",
                    count=len(plan.payload),
                    base=f"0x{plan.base:04X}",
                )
            )
            self.memory_detail.setVisible(False)
            if plan.changed_count:
                self.plan_summary.setText(
                    i18n.t(
                        "read.plan.summary",
                        counters=len(plan.proposed_counters),
                        cells=plan.changed_count,
                    )
                )
            else:
                self.plan_summary.setText(i18n.t("read.plan.no_effective_changes"))
        else:
            self.memory_view.setVisible(False)
            self.memory_view.clear_plan()
            self.cell_table.populate(plan)
            self.memory_hint.setText(i18n.t("read.memory.unavailable_body"))
            driver = self.session.driver
            if type(driver).read_storage is Driver.read_storage:
                # The driver has no raw-storage reader at all: say so in
                # French, instead of showing the English exception text.
                self.memory_detail.setText(
                    i18n.t(
                        "read.memory.unsupported_driver",
                        brand=self.session.manifest.brand.capitalize(),
                    )
                )
            elif plan.reason:
                self.memory_detail.setText(i18n.t("read.memory.technical", reason=plan.reason))
            else:
                self.memory_detail.setText("")
            self.memory_detail.setVisible(bool(self.memory_detail.text()))
            self.plan_summary.setText(i18n.t("read.plan.no_automatic_change"))

    def take_backup(self) -> None:
        if self.session is None:
            self._show_status(i18n.t("read.no_session"))
            return
        try:
            _backup, path = self.session.take_backup_file(event="backup")
        except Exception as exc:
            self._show_status(str(exc))
            return
        message = i18n.t("read.backup_saved", path=str(path))
        # A registered printer keeps a copy of each backup in its folder.
        fleet_page = getattr(self.main_window, "fleet_page", None)
        filed = fleet_page.file_backup_if_registered(path) if fleet_page else None
        if filed:
            message += " " + i18n.t("fleet.backup_filed", path=filed)
        self._show_status(message)

    def request_reset(self, counter_id: str) -> None:
        """Reset one counter, honouring the safety policy."""
        if self.session is None:
            return
        leased = self.leased_check.isChecked()
        owner_consent = False
        if leased:
            # A leased or page-billed machine: its counters may be a billing
            # instrument. The operator must say, each time, that they may.
            answer = QMessageBox.question(
                self,
                i18n.t("read.owner_consent_title"),
                i18n.t("read.owner_consent_body"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            owner_consent = answer == QMessageBox.StandardButton.Yes
        try:
            outcome = self.session.write_counter(
                counter_id,
                physical_part_replaced=self.physical_check.isChecked(),
                on_leased_or_shared_device=leased,
                owner_consent=owner_consent,
            )
        except Exception as exc:
            self._show_status(i18n.t("read.reset_failed", error=str(exc)))
            return

        if outcome.dry_run:
            self._show_status(
                i18n.t(
                    "read.reset_dry_run",
                    counter=counter_id,
                    previous=outcome.previous_value,
                    new=outcome.new_value,
                )
            )
        elif outcome.applied:
            self._show_status(
                i18n.t(
                    "read.reset_ok" if outcome.verified else "read.reset_unverified",
                    counter=counter_id,
                    previous=outcome.previous_value,
                    new=outcome.new_value,
                )
            )
        else:
            self._show_status(i18n.t("read.reset_failed", error=outcome.message or counter_id))
        self.refresh()
