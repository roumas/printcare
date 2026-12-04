# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Always-visible safety state banner.

The banner is the primary defence against accidental writes: it states the
current mode in plain language and offers the arm/disarm action.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.safety import SafetyPolicy

__all__ = ["SafetyBanner"]


class SafetyBanner(QFrame):
    """Horizontal banner showing dry-run / live state."""

    #: Emitted when the mode changed, so the shell can refresh its status bar.
    mode_changed = Signal()

    def __init__(
        self,
        policy: SafetyPolicy,
        window: QWidget | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.policy = policy
        # The banner is placed in a layout, so its Qt parent is the central
        # widget, not the window. Keep the window itself: it is the object
        # that knows which printer is selected.
        self._window = window
        self.setObjectName("safetyBanner")
        self.setFrameShape(QFrame.NoFrame)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(12)

        self.state_label = QLabel()
        self.state_label.setObjectName("safetyState")
        layout.addWidget(self.state_label, 1)

        self.toggle_button = QPushButton()
        self.toggle_button.setObjectName("safetyToggle")
        self.toggle_button.clicked.connect(self._on_toggle)
        layout.addWidget(self.toggle_button)

        self.refresh()

    def _device_key(self) -> str | None:
        key = getattr(self._window, "current_device_key", None)
        return str(key) if key else None

    def _technician(self) -> bool:
        return bool(getattr(self._window, "technician_mode", False))

    def refresh(self) -> None:
        """Show one of three states.

        * simulation, normal mode: nothing can be written, and arming is not
          offered (it belongs to the technician);
        * simulation, technician mode: still nothing is written, but the
          technician can arm live mode for the selected printer;
        * live mode armed: writes reach the printer.
        """
        device_key = self._device_key()
        developer = bool(getattr(self._window, "developer_mode", False))
        if self.policy.dry_run and not self._technician() and developer:
            # Developer mode: its own colour, and still nothing written.
            self.state_label.setText(i18n.t("banner.dev_dry_run"))
            self.state_label.setStyleSheet("color: #99f6e4; font-weight: 800;")
            self.toggle_button.setVisible(False)
            self.setStyleSheet(
                "QFrame#safetyBanner { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
                " stop:0 #042f2e, stop:1 #115e59); border-bottom: 2px solid #2dd4bf; }"
            )
        elif self.policy.dry_run and not self._technician():
            self.state_label.setText(i18n.t("banner.dry_run"))
            self.state_label.setStyleSheet("color: #a5b4fc; font-weight: 700;")
            self.toggle_button.setVisible(False)
            self.setStyleSheet(
                "QFrame#safetyBanner { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
                " stop:0 #111733, stop:1 #1e1b4b); border-bottom: 2px solid #14b8a6; }"
            )
        elif self.policy.dry_run:
            self.state_label.setText(i18n.t("banner.tech_dry_run"))
            self.state_label.setStyleSheet("color: #fde68a; font-weight: 800;")
            self.toggle_button.setVisible(True)
            self.toggle_button.setText(i18n.t("banner.arm"))
            self.toggle_button.setEnabled(device_key is not None)
            self.toggle_button.setToolTip("" if device_key else i18n.t("banner.no_device"))
            self.setStyleSheet(
                "QFrame#safetyBanner { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
                " stop:0 #3a2106, stop:1 #78350f); border-bottom: 2px solid #f59e0b; }"
            )
        else:
            self.state_label.setText(i18n.t("banner.live", device=self.policy._armed_for or "?"))
            self.state_label.setStyleSheet("color: #ffffff; font-weight: 800;")
            self.toggle_button.setVisible(True)
            self.toggle_button.setText(i18n.t("banner.disarm"))
            self.toggle_button.setEnabled(True)
            self.toggle_button.setToolTip("")
            self.setStyleSheet(
                "QFrame#safetyBanner { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
                " stop:0 #7f1d1d, stop:1 #dc2626); border-bottom: 2px solid #fca5a5; }"
            )

    def _on_toggle(self) -> None:
        if self.policy.dry_run:
            # Arming is scoped to the printer selected in the Detection
            # page: there is nothing to arm before one is connected.
            device_key = self._device_key()
            if not self._technician():
                return  # live mode belongs to the technician mode
            if not device_key:
                self.state_label.setText(i18n.t("banner.no_device"))
                return
            # Arming is the switch that allows real writes: it gets its own
            # confirmation, separate from the per-write policy dialog.
            confirm = getattr(self._window, "_confirm_arm", None)
            if callable(confirm) and not confirm():
                return
            self.policy.arm(device_key)
        else:
            self.policy.disarm()
        self.refresh()
        self.mode_changed.emit()
