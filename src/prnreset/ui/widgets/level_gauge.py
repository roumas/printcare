# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""A painted level gauge.

The gauge is drawn rather than assembled from widgets: a rounded track
with a rounded fill, a soft shadow and a crisp edge. It is the same
drawing whether it is 8 pixels high in a table row or 120 pixels high
in a card, which is the point of painting it.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from prnreset.core.levels import LEVEL_CRITICAL, LEVEL_OK, LEVEL_UNKNOWN, LEVEL_WARN

__all__ = ["LevelGauge"]

#: The colour of each state.
STATE_COLORS = {
    LEVEL_OK: "#16a34a",
    LEVEL_WARN: "#d97706",
    LEVEL_CRITICAL: "#dc2626",
    LEVEL_UNKNOWN: "#9aa3af",
}

#: The colour of the empty part of the track.
TRACK_COLOR = "#e6e9ef"


class LevelGauge(QWidget):
    """A horizontal bar showing a level between 0 and 100 %."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._percent: float | None = None
        self._state = LEVEL_UNKNOWN
        self._remaining = True
        self.setMinimumHeight(8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_level(self, percent: float | None, state: str, *, remaining: bool = True) -> None:
        """Set what to draw.

        ``percent`` is the share of the bar to fill, ``state`` its
        colour, and ``remaining`` says whether a full bar is good news
        or bad news — it decides which way the gradient goes.
        """
        self._percent = percent
        self._state = state
        self._remaining = remaining
        self.update()

    def clear_level(self) -> None:
        self.set_level(None, LEVEL_UNKNOWN)

    # ------------------------------------------------------------- painting

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        width = self.width()
        height = self.height()
        radius = height / 2.0

        # The track.
        track = QRectF(0, 0, width, height)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(TRACK_COLOR))
        painter.drawRoundedRect(track, radius, radius)

        if self._percent is None:
            return

        color = QColor(STATE_COLORS.get(self._state, STATE_COLORS[LEVEL_UNKNOWN]))
        fill_width = max(height, width * min(100.0, max(0.0, self._percent)) / 100.0)
        fill = QRectF(0, 0, fill_width, height)

        # The shadow of the fill, so that the bar reads as an object
        # rather than as a coloured rectangle.
        shadow = QRectF(fill)
        shadow.translate(0, 1.0)
        painter.setBrush(QColor(0, 0, 0, 28))
        painter.drawRoundedRect(shadow, radius, radius)

        painter.setBrush(color)
        painter.drawRoundedRect(fill, radius, radius)

        # A lighter edge on the top of the fill, for a bit of volume.
        if self._percent > 4:
            highlight = QRectF(
                fill.left() + height * 0.25,
                fill.top() + 1.0,
                fill.width() - height * 0.5,
                height * 0.32,
            )
            painter.setBrush(QColor(255, 255, 255, 70))
            path = QPainterPath()
            path.addRoundedRect(highlight, height * 0.16, height * 0.16)
            painter.drawPath(path)

        # The outline, so that the bar stays visible on a white card.
        painter.setBrush(Qt.NoBrush)
        pen = QPen(QColor(0, 0, 0, 24))
        pen.setWidthF(1.0)
        painter.setPen(pen)
        painter.drawRoundedRect(fill.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
