# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Always-visible safety state banner.

The banner is the primary defence against accidental writes: it states the
current mode in plain language and offers the arm/disarm action.
"""

from __future__ import annotations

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

    def __init__(self, policy: SafetyPolicy, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.policy = policy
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

    def refresh(self) -> None:
        if self.policy.dry_run:
            self.state_label.setText(i18n.t("banner.dry_run"))
            self.state_label.setStyleSheet("color: #f0a020; font-weight: 600;")
            self.toggle_button.setText(i18n.t("banner.arm"))
            self.toggle_button.setEnabled(True)
            self.setStyleSheet("background-color: #3a2f10;")
        else:
            self.state_label.setText(i18n.t("banner.live", device=self.policy._armed_for or "?"))
            self.state_label.setStyleSheet("color: #ff6060; font-weight: 700;")
            self.toggle_button.setText(i18n.t("banner.disarm"))
            self.toggle_button.setEnabled(True)
            self.setStyleSheet("background-color: #401818;")

    def _on_toggle(self) -> None:
        if self.policy.dry_run:
            # Arming requires picking a device first; the procedure page does
            # that. Here we only arm for the currently selected device.
            device_key = getattr(self.parent(), "current_device_key", None)
            if not device_key:
                self.state_label.setText(i18n.t("banner.no_device"))
                self.refresh()
                return
            self.policy.arm(device_key)
        else:
            self.policy.disarm()
        self.refresh()
