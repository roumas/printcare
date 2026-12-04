# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""One ink cartridge, with its level.

Ink levels are the thing every inkjet owner looks at first. The card shows
the colour, the name and the percentage, with the same gauge the counters use,
so that "nearly empty" reads at a glance and not only in the number.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.epson_status import InkLevel
from prnreset.core.levels import LEVEL_CRITICAL, LEVEL_OK, LEVEL_UNKNOWN, LEVEL_WARN
from prnreset.ui.widgets.level_gauge import LevelGauge

__all__ = ["InkCard"]

#: The colour of the chip drawn next to the cartridge name.
INK_COLORS: dict[str, str] = {
    "black": "#16181d",
    "matte_black": "#1f2937",
    "cyan": "#06b6d4",
    "magenta": "#db2777",
    "yellow": "#eab308",
    "light_cyan": "#67e8f9",
    "light_magenta": "#f9a8d4",
    "light_black": "#4b5563",
    "light_light_black": "#6b7280",
    "orange": "#f97316",
    "green": "#22c55e",
    "unknown": "#9aa3af",
}


def _state(percent: int | None) -> str:
    """Judge a remaining ink level: low is bad, unlike a waste counter."""
    if percent is None:
        return LEVEL_UNKNOWN
    if percent <= 10:
        return LEVEL_CRITICAL
    if percent <= 25:
        return LEVEL_WARN
    return LEVEL_OK


class InkCard(QFrame):
    """A cartridge, its colour, its level and a gauge."""

    def __init__(self, ink: InkLevel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("inkCard")
        self.setFrameShape(QFrame.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)

        chip = QFrame()
        chip.setObjectName("inkChip")
        chip.setFixedSize(10, 36)
        chip.setStyleSheet(
            f"background-color: {INK_COLORS.get(ink.name, INK_COLORS['unknown'])};"
            " border: none; border-radius: 3px;"
        )
        layout.addWidget(chip)

        body = QVBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(2)

        name = QLabel(i18n.t(f"ink.{ink.name}"))
        name.setObjectName("inkName")
        body.addWidget(name)

        percent_text = (
            i18n.t("ink.percent", percent=ink.percent)
            if ink.percent is not None
            else i18n.t("ink.no_level")
        )
        percent = QLabel(percent_text)
        percent.setObjectName("inkPercent")
        body.addWidget(percent)

        gauge = LevelGauge()
        gauge.setFixedHeight(7)
        gauge.set_level(
            None if ink.percent is None else float(ink.percent),
            _state(ink.percent),
            remaining=True,
        )
        gauge.setToolTip(percent_text)
        body.addWidget(gauge)

        layout.addLayout(body, 1)

        if ink.percent is not None:
            self.setToolTip(
                i18n.t("ink.tooltip", ink=i18n.t(f"ink.{ink.name}"), percent=ink.percent)
            )
