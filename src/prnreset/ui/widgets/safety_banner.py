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

    def refresh(self) -> None:
        device_key = self._device_key()
        if self.policy.dry_run:
            self.state_label.setText(i18n.t("banner.dry_run"))
            self.state_label.setStyleSheet("color: #f0a020; font-weight: 600;")
            self.toggle_button.setText(i18n.t("banner.arm"))
            self.toggle_button.setEnabled(device_key is not None)
            self.toggle_button.setToolTip("" if device_key else i18n.t("banner.no_device"))
            self.setStyleSheet("background-color: #3a2f10;")
        else:
            self.state_label.setText(i18n.t("banner.live", device=self.policy._armed_for or "?"))
            self.state_label.setStyleSheet("color: #ff6060; font-weight: 700;")
            self.toggle_button.setText(i18n.t("banner.disarm"))
            self.toggle_button.setEnabled(True)
            self.toggle_button.setToolTip("")
            self.setStyleSheet("background-color: #401818;")

    def _on_toggle(self) -> None:
        if self.policy.dry_run:
            # Arming is scoped to the printer selected in the Detection
            # page: there is nothing to arm before one is connected.
            device_key = self._device_key()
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
