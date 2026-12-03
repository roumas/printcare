# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Counter reading page.

Shows the counters of the connected printer and lets the user trigger a reset
(one counter at a time, always through the safety policy).
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.session import PrinterSession
from prnreset.core.transport import TransportError
from prnreset.ui.widgets.counter_table import CounterTable

__all__ = ["ReadPage"]


class ReadPage(QWidget):
    """Read the counters and request a reset."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        self.session: PrinterSession | None = None

        layout = QVBoxLayout(self)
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
        self.refresh_button.clicked.connect(self.refresh)
        toolbar.addWidget(self.refresh_button)

        self.backup_button = QPushButton(i18n.t("action.backup"))
        self.backup_button.clicked.connect(self.take_backup)
        toolbar.addWidget(self.backup_button)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        self.counter_table = CounterTable()
        self.counter_table.reset_requested = self.request_reset
        layout.addWidget(self.counter_table, 1)

        self.physical_check = QCheckBox(i18n.t("read.physical_replaced"))
        self.physical_check.setToolTip(i18n.t("read.physical_replaced_tip"))
        layout.addWidget(self.physical_check)

        self.leased_check = QCheckBox(i18n.t("read.leased_device"))
        layout.addWidget(self.leased_check)

        self.status = QLabel("")
        self.status.setObjectName("pageStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    def set_session(self, session: PrinterSession | None) -> None:
        self.session = session
        if session is not None:
            self.subtitle.setText(i18n.t("read.subtitle_device", device=session.device.description))
        self.refresh()

    def refresh(self) -> None:
        if self.session is None:
            self.counter_table.populate(self._empty_manifest(), [])
            self.status.setText(i18n.t("read.no_session"))
            return
        try:
            readings = self.session.refresh_counters()
        except TransportError as exc:
            self.status.setText(str(exc))
            return
        self.counter_table.populate(self.session.manifest, readings)

    def take_backup(self) -> None:
        if self.session is None:
            self.status.setText(i18n.t("read.no_session"))
            return
        try:
            backup = self.session.take_backup()
        except TransportError as exc:
            self.status.setText(str(exc))
            return
        from prnreset.core.backup import default_backup_name
        from prnreset.core.paths import backups_dir

        path = backups_dir() / default_backup_name(
            self.session.manifest.id, self.session.device.device_key
        )
        backup.write(path)
        self.status.setText(i18n.t("read.backup_saved", path=str(path)))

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
            self.status.setText(i18n.t("read.reset_failed", error=str(exc)))
            return

        if outcome.dry_run:
            self.status.setText(
                i18n.t(
                    "read.reset_dry_run",
                    counter=counter_id,
                    previous=outcome.previous_value,
                    new=outcome.new_value,
                )
            )
        elif outcome.applied:
            self.status.setText(
                i18n.t(
                    "read.reset_ok" if outcome.verified else "read.reset_unverified",
                    counter=counter_id,
                    previous=outcome.previous_value,
                    new=outcome.new_value,
                )
            )
        else:
            self.status.setText(i18n.t("read.reset_failed", error=outcome.message or counter_id))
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
