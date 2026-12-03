# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Counter reading page.

Shows the counters of the connected printer and lets the user trigger a reset
(one counter at a time, always through the safety policy).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.session import PrinterSession
from prnreset.core.transport import TransportError
from prnreset.ui.widgets.counter_card import CounterCard
from prnreset.ui.widgets.counter_table import CounterTable

__all__ = ["ReadPage"]


class ReadPage(QWidget):
    """Read the counters and request a reset."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        self.session: PrinterSession | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # The page scrolls: with many counters, the cards and the table
        # together can be taller than the window, and nothing must ever
        # be clipped at the bottom.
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

        # The cards: one per counter, with its gauge.
        self.cards_host = QWidget()
        self.cards_layout = QGridLayout(self.cards_host)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(12)
        layout.addWidget(self.cards_host)

        self.counter_table = CounterTable()
        self.counter_table.reset_requested = self.request_reset

        # The confirmations come before the technical table: they guard
        # the reset buttons of the cards, so they must stay in view, while
        # the table is only the detailed view and may sit lower.
        self.physical_check = QCheckBox(i18n.t("read.physical_replaced"))
        self.physical_check.setToolTip(i18n.t("read.physical_replaced_tip"))
        layout.addWidget(self.physical_check)

        self.leased_check = QCheckBox(i18n.t("read.leased_device"))
        layout.addWidget(self.leased_check)

        layout.addWidget(self.counter_table)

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

    def set_session(self, session: PrinterSession | None) -> None:
        self.session = session
        if session is not None:
            self.subtitle.setText(i18n.t("read.subtitle_device", device=session.device.description))
        self.refresh()

    def refresh(self) -> None:
        if self.session is None:
            self.counter_table.populate(self._empty_manifest(), [])
            self._clear_cards()
            self._show_status(i18n.t("read.no_session"))
            return
        try:
            readings = self.session.refresh_counters()
        except TransportError as exc:
            self._show_status(str(exc))
            return
        # Keep a message from a backup or a reset: only collapse the label
        # when there is nothing to show.
        self.status.setVisible(bool(self.status.text()))
        self.counter_table.populate(self.session.manifest, readings)
        self._populate_cards(readings)
        # The cards and the table change the height of the page: run the
        # layout now, otherwise the widgets below keep the geometry they
        # had before the table was sized and overlap it.
        layout = self.content.layout()
        if layout is not None:
            layout.activate()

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

    def take_backup(self) -> None:
        if self.session is None:
            self._show_status(i18n.t("read.no_session"))
            return
        try:
            backup = self.session.take_backup()
        except TransportError as exc:
            self._show_status(str(exc))
            return
        from prnreset.core.backup import default_backup_name
        from prnreset.core.paths import backups_dir

        path = backups_dir() / default_backup_name(
            self.session.manifest.id, self.session.device.device_key
        )
        backup.write(path)
        self._show_status(i18n.t("read.backup_saved", path=str(path)))

    def request_reset(self, counter_id: str) -> None:
        """Reset one counter, honouring the safety policy."""
        if self.session is None:
            return
        try:
            outcome = self.session.write_counter(
                counter_id,
                physical_part_replaced=self.physical_check.isChecked(),
                on_leased_or_shared_device=self.leased_check.isChecked(),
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

    @staticmethod
    def _empty_manifest():
        from prnreset.core.models import PrinterManifest

        return PrinterManifest(
            id="empty",
            brand="",
            model="",
            display_name="",
        )
