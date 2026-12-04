# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""A button that pulses to show it is the next thing to click.

A soft coloured halo grows and fades in a loop while the button is
enabled, and stops as soon as it is disabled. During a long action the
button can also show animated dots ("Connexion...") with :meth:`busy`.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QHideEvent, QShowEvent
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QPushButton, QWidget

__all__ = ["PulseButton"]


class PulseButton(QPushButton):
    def __init__(self, text: str, parent: QWidget | None = None, *, color: str = "#14b8a6") -> None:
        super().__init__(text, parent)
        self._text = text
        self._color = QColor(color)
        self._halo = QGraphicsDropShadowEffect(self)
        self._halo.setOffset(0, 0)
        self._halo.setBlurRadius(0)
        self._halo.setColor(self._color)
        self.setGraphicsEffect(self._halo)

        self._pulse = QVariantAnimation(self)
        self._pulse.setStartValue(0.0)
        self._pulse.setKeyValueAt(0.5, 1.0)
        self._pulse.setEndValue(0.0)
        self._pulse.setDuration(1600)
        self._pulse.setLoopCount(-1)
        self._pulse.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._pulse.valueChanged.connect(self._on_pulse)

        self._dots = 0
        self._busy_text = ""
        self._busy_timer = QTimer(self)
        self._busy_timer.setInterval(350)
        self._busy_timer.timeout.connect(self._on_busy_tick)
        self._sync()

    @property
    def pulsing(self) -> bool:
        return self._pulse.state() == QVariantAnimation.State.Running

    def setText(self, text: str) -> None:
        if not self._busy_timer.isActive():
            self._text = text
        super().setText(text)

    def busy(self, text: str) -> None:
        """Show ``text`` with animated dots until :meth:`done` is called."""
        self._busy_text = text
        self._dots = 0
        self._busy_timer.start()
        self._on_busy_tick()

    def done(self) -> None:
        self._busy_timer.stop()
        super().setText(self._text)

    def _on_busy_tick(self) -> None:
        self._dots = (self._dots + 1) % 4
        super().setText(self._busy_text + "." * self._dots + " " * (3 - self._dots))

    def _on_pulse(self, value: object) -> None:
        strength = float(value)  # type: ignore[arg-type]
        self._halo.setBlurRadius(8 + 26 * strength)
        color = QColor(self._color)
        color.setAlphaF(0.35 + 0.6 * strength)
        self._halo.setColor(color)

    def _sync(self) -> None:
        if self.isEnabled() and self.isVisible():
            if not self.pulsing:
                self._pulse.start()
        else:
            self._pulse.stop()
            self._halo.setBlurRadius(0)

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.EnabledChange:
            self._sync()
        super().changeEvent(event)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._sync()

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self._sync()
