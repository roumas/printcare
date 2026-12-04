# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Welcome page: an animated presentation of the tool, in 3D.

The background is painted, not an image: a slowly drifting gradient, soft
light blobs and a star field in depth. On the right, a printer in 3D spins
in, then sways gently, prints a sheet over and over, follows the mouse
pointer, and is circled by a ring of lights. The text arrives in
sequence (title, typed tagline, feature chips, figures) the first time the
page is shown.

The animation only runs while the page is visible, so it costs nothing
once the operator is at work on another page.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
    QEvent,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QColor,
    QHideEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QRadialGradient,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.ui.logo import logo_pixmap, wordmark_html
from prnreset.ui.widgets.scene3d import PrinterScene, StarField

if TYPE_CHECKING:
    from prnreset.ui.main_window import MainWindow

__all__ = ["WelcomePage"]

#: Frame interval of the background animation, in milliseconds.
FRAME_MS = 33

#: The feature chips: i18n key prefix of each.
FEATURES: tuple[str, ...] = (
    "welcome.feature.detect",
    "welcome.feature.models",
    "welcome.feature.safety",
    "welcome.feature.fleet",
)


class WelcomePage(QWidget):
    """The first page: what the tool does, and where to start."""

    def __init__(self, main_window: MainWindow) -> None:
        super().__init__()
        self.main_window = main_window
        self.setObjectName("welcomePage")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

        self._scene = PrinterScene()
        self._stars = StarField()
        #: Pointer position over the page, -1..1 on each axis, smoothed.
        self._tilt_target = (0.0, 0.0)
        self._tilt = (0.0, 0.0)
        self._intro_clock = QElapsedTimer()
        self.setMouseTracking(True)
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self._intro_played = False
        self._intro_animations: list[QPropertyAnimation] = []
        self._typed = 0
        self._type_timer = QTimer(self)
        self._type_timer.setInterval(28)
        self._type_timer.timeout.connect(self._type_step)

        self._build()

    # ------------------------------------------------------------ layout

    def _build(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(56, 44, 40, 40)
        outer.setSpacing(24)

        text = QVBoxLayout()
        text.setSpacing(10)
        outer.addLayout(text, 11)

        #: The right half is left empty for the painted printer.
        self.art_area = QWidget()
        self.art_area.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.art_area.setStyleSheet("background: transparent;")
        outer.addWidget(self.art_area, 9)

        text.addStretch(2)

        self.kicker = QLabel(i18n.t("welcome.kicker"))
        self.kicker.setObjectName("welcomeKicker")
        text.addWidget(self.kicker)

        # The logo and the name, faded in together.
        self.title = QWidget()
        title_row = QHBoxLayout(self.title)
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(16)
        self.logo = QLabel()
        self.logo.setObjectName("welcomeLogo")
        self.logo.setPixmap(logo_pixmap(64, self.devicePixelRatioF() or 1.0))
        title_row.addWidget(self.logo)
        self.title_label = QLabel(wordmark_html())
        self.title_label.setObjectName("welcomeTitle")
        self.title_label.setTextFormat(Qt.TextFormat.RichText)
        title_row.addWidget(self.title_label)
        title_row.addStretch(1)
        text.addWidget(self.title)

        self._tagline_text = i18n.t("welcome.tagline")
        self.tagline = QLabel(self._tagline_text)
        self.tagline.setObjectName("welcomeTagline")
        self.tagline.setWordWrap(True)
        self.tagline.setMinimumHeight(52)
        self.tagline.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        text.addWidget(self.tagline)

        text.addSpacing(10)

        chips = QGridLayout()
        chips.setHorizontalSpacing(12)
        chips.setVerticalSpacing(12)
        self.chips: list[QFrame] = []
        for index, key in enumerate(FEATURES):
            chip = QFrame()
            chip.setObjectName("welcomeChip")
            chip_layout = QVBoxLayout(chip)
            chip_layout.setContentsMargins(14, 11, 14, 12)
            chip_layout.setSpacing(3)
            title = QLabel(i18n.t(f"{key}.title"))
            title.setObjectName("welcomeChipTitle")
            body = QLabel(i18n.t(f"{key}.body"))
            body.setObjectName("welcomeChipBody")
            body.setWordWrap(True)
            chip_layout.addWidget(title)
            chip_layout.addWidget(body)
            chips.addWidget(chip, index // 2, index % 2)
            self.chips.append(chip)
        text.addLayout(chips)

        text.addSpacing(14)

        stats = QHBoxLayout()
        stats.setContentsMargins(0, 0, 0, 0)
        stats.setSpacing(34)
        self.stat_models = self._stat(stats, "welcome.stat.models")
        self.stat_fleet = self._stat(stats, "welcome.stat.fleet")
        self.stat_backups = self._stat(stats, "welcome.stat.backups")
        stats.addStretch(1)
        self.stats_host = QWidget()
        self.stats_host.setLayout(stats)
        text.addWidget(self.stats_host)

        text.addSpacing(16)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(12)
        self.start_button = QPushButton(i18n.t("welcome.start"))
        self.start_button.setObjectName("welcomePrimary")
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.clicked.connect(lambda: self.main_window.set_page_by_key("detect"))
        actions.addWidget(self.start_button)

        self.fleet_button = QPushButton(i18n.t("welcome.fleet"))
        self.fleet_button.setObjectName("welcomeSecondary")
        self.fleet_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fleet_button.clicked.connect(lambda: self.main_window.set_page_by_key("fleet"))
        actions.addWidget(self.fleet_button)
        actions.addStretch(1)
        self.actions_host = QWidget()
        self.actions_host.setLayout(actions)
        text.addWidget(self.actions_host)

        self.tech_switch = QCheckBox(i18n.t("welcome.technician"))
        self.tech_switch.setObjectName("techSwitch")
        self.tech_switch.setToolTip(i18n.t("tech.tooltip"))
        self.tech_switch.toggled.connect(self.main_window.set_technician_mode)
        text.addWidget(self.tech_switch)
        self.dev_switch = QCheckBox(i18n.t("dev.switch"))
        self.dev_switch.setObjectName("techSwitch")
        self.dev_switch.setToolTip(i18n.t("dev.tooltip"))
        self.dev_switch.toggled.connect(self.main_window.set_developer_mode)
        text.addWidget(self.dev_switch)

        text.addStretch(3)

        self._fading = [
            self.kicker,
            self.title,
            self.tagline,
            *self.chips,
            self.stats_host,
            self.actions_host,
            self.tech_switch,
            self.dev_switch,
        ]

    def _stat(self, layout: QHBoxLayout, key: str) -> QLabel:
        box = QVBoxLayout()
        box.setSpacing(0)
        value = QLabel("—")
        value.setObjectName("welcomeStatValue")
        label = QLabel(i18n.t(key))
        label.setObjectName("welcomeStatLabel")
        box.addWidget(value)
        box.addWidget(label)
        layout.addLayout(box)
        return value

    # ------------------------------------------------------------- state

    def refresh(self) -> None:
        """Update the figures; called by the shell when the page is shown."""
        figures = self.main_window.welcome_figures()
        self.stat_models.setText(_thousands(figures.get("models", 0)))
        self.stats_host.setToolTip(
            i18n.t(
                "welcome.stat.models_tip",
                epson=_thousands(figures.get("epson", 0)),
                others=figures.get("others", 0),
                verified=figures.get("verified", 0),
            )
        )
        self.stat_fleet.setText(_thousands(figures.get("fleet", 0)))
        self.stat_backups.setText(_thousands(figures.get("backups", 0)))
        self.tech_switch.blockSignals(True)
        self.tech_switch.setChecked(self.main_window.technician_mode)
        self.tech_switch.blockSignals(False)
        self.dev_switch.blockSignals(True)
        self.dev_switch.setChecked(bool(getattr(self.main_window, "developer_mode", False)))
        self.dev_switch.blockSignals(False)

    # ------------------------------------------------------------- intro

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._timer.start()
        if not self._intro_played:
            self._intro_played = True
            self._play_intro()

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        # Ease the tilt towards the pointer, so the machine turns smoothly.
        tx, ty = self._tilt_target
        x, y = self._tilt
        self._tilt = (x + (tx - x) * 0.08, y + (ty - y) * 0.08)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        w, h = max(1, self.width()), max(1, self.height())
        self._tilt_target = (
            max(-1.0, min(1.0, (pos.x() / w - 0.6) * 2.4)),
            max(-1.0, min(1.0, (pos.y() / h - 0.5) * 2.0)),
        )
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._tilt_target = (0.0, 0.0)
        super().leaveEvent(event)

    def _play_intro(self) -> None:
        self._intro_clock.start()
        """Fade the blocks in one after the other, and type the tagline."""
        self._intro_animations.clear()
        for order, widget in enumerate(self._fading):
            effect = QGraphicsOpacityEffect(widget)
            effect.setOpacity(0.0)
            widget.setGraphicsEffect(effect)
            animation = QPropertyAnimation(effect, b"opacity", self)
            animation.setDuration(650)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            # Remove the effect at the end: an opacity effect renders the
            # widget off screen, which blurs text a little.
            animation.finished.connect(lambda w=widget: w.setGraphicsEffect(None))
            self._intro_animations.append(animation)
            QTimer.singleShot(120 + order * 110, animation.start)
        self._typed = 0
        self.tagline.setText("")
        QTimer.singleShot(420, self._type_timer.start)

    def _type_step(self) -> None:
        self._typed += 2
        self.tagline.setText(self._tagline_text[: self._typed])
        if self._typed >= len(self._tagline_text):
            self.tagline.setText(self._tagline_text)
            self._type_timer.stop()

    # ---------------------------------------------------------- painting

    def paintEvent(self, event: QPaintEvent) -> None:
        t = self._clock.elapsed() / 1000.0
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        self._paint_background(painter, rect, t)
        self._stars.paint(painter, rect, t)
        art = QRectF(self.art_area.geometry())
        if art.width() > 160 and art.height() > 160:
            intro = self._intro_clock.elapsed() / 1800.0 if self._intro_clock.isValid() else 1.0
            self._scene.paint(painter, art, t, tilt=self._tilt, intro=min(1.0, intro))
        painter.end()

    def _paint_background(self, painter: QPainter, rect: QRectF, t: float) -> None:
        shift = 0.5 + 0.5 * math.sin(t * 0.15)
        mode = str(getattr(self.main_window, "color_mode", "normal"))
        # Each mode has its colour, like the rest of the window: indigo for
        # normal, amber and copper for technician, teal for developer.
        stops, colors = {
            "technician": (("#120a03", "#2b1708", "#5a2d0c"), ("#f59e0b", "#ef4444", "#fbbf24")),
            "developer": (("#02100f", "#06302c", "#0c4a44"), ("#14b8a6", "#22d3ee", "#34d399")),
        }.get(mode, (("#070b1a", "#151a3a", "#2a1d5c"), ("#6366f1", "#14b8a6", "#a855f7")))
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0.0, QColor(stops[0]))
        gradient.setColorAt(0.45 + 0.1 * shift, QColor(stops[1]))
        gradient.setColorAt(1.0, QColor(stops[2]))
        painter.fillRect(rect, gradient)

        # Three soft lights drifting on slow, different orbits.
        blobs = (
            (colors[0], 0.25, 0.30, 0.42, 0.11, 0.0),
            (colors[1], 0.80, 0.75, 0.38, 0.08, 2.1),
            (colors[2], 0.70, 0.18, 0.30, 0.13, 4.2),
        )
        size = max(rect.width(), rect.height())
        for color, cx, cy, radius, speed, phase in blobs:
            x = rect.width() * (cx + 0.06 * math.sin(t * speed * 2 + phase))
            y = rect.height() * (cy + 0.07 * math.cos(t * speed * 1.6 + phase))
            r = size * radius
            glow = QRadialGradient(QPointF(x, y), r)
            inner = QColor(color)
            inner.setAlpha(70)
            outer = QColor(color)
            outer.setAlpha(0)
            glow.setColorAt(0.0, inner)
            glow.setColorAt(1.0, outer)
            painter.fillRect(rect, glow)

        # A faint grid, like a technical drawing.
        pen = QPen(QColor(255, 255, 255, 9))
        pen.setWidthF(1.0)
        painter.setPen(pen)
        step = 48
        offset = (t * 6) % step
        x = -offset
        while x < rect.width():
            painter.drawLine(QPointF(x, 0), QPointF(x, rect.height()))
            x += step
        y = -offset
        while y < rect.height():
            painter.drawLine(QPointF(0, y), QPointF(rect.width(), y))
            y += step


def _thousands(value: int) -> str:
    return f"{value:,}".replace(",", "\N{NARROW NO-BREAK SPACE}")
