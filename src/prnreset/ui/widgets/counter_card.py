# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""A card showing one counter and its level.

The card is the readable view of a counter: the label, the value in a
large type, and a gauge that says at a glance whether the part is in
good shape. The table below it carries the precise values.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.levels import (
    LEVEL_CRITICAL,
    LEVEL_OK,
    LEVEL_UNKNOWN,
    LEVEL_WARN,
    LevelVerdict,
    judge_level,
)
from prnreset.core.models import CounterSpec
from prnreset.ui.widgets.level_gauge import LevelGauge

__all__ = ["CounterCard"]

#: The words of the states, in the order of the seriousness.
STATE_WORDS = {
    LEVEL_OK: "counter.state_ok",
    LEVEL_WARN: "counter.state_warn",
    LEVEL_CRITICAL: "counter.state_critical",
}


class CounterCard(QFrame):
    """One counter, with its gauge."""

    def __init__(
        self,
        counter: CounterSpec,
        *,
        label: str,
        value: object = None,
        error: str | None = None,
        writable: bool = False,
        on_reset: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.counter = counter
        self.setObjectName("counterCard")
        self.setFrameShape(QFrame.NoFrame)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setMinimumHeight(132)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(6)

        self.title = QLabel(label)
        self.title.setObjectName("counterCardTitle")
        self.title.setWordWrap(True)
        layout.addWidget(self.title)

        row = QHBoxLayout()
        row.setSpacing(8)

        self.value_label = QLabel("-")
        self.value_label.setObjectName("counterCardValue")
        row.addWidget(self.value_label)

        self.state_label = QLabel("")
        self.state_label.setObjectName("counterCardState")
        row.addWidget(self.state_label)
        row.addStretch(1)
        layout.addLayout(row)

        self.gauge = LevelGauge()
        self.gauge.setObjectName("counterGauge")
        self.gauge.setFixedHeight(12)
        layout.addWidget(self.gauge)

        self.footnote = QLabel("")
        self.footnote.setObjectName("counterCardNote")
        layout.addWidget(self.footnote)

        if writable and on_reset is not None:
            self.button: QPushButton | None = QPushButton(i18n.t("action.reset"))
            self.button.setObjectName("resetButton")
            self.button.setCursor(Qt.PointingHandCursor)
            self.button.clicked.connect(lambda: on_reset(counter.id))
            layout.addWidget(self.button, 0, Qt.AlignLeft)
        else:
            self.button = None

        self.set_value(value, error)

    def set_value(self, value: object, error: str | None = None) -> None:
        """Show a reading, and judge it."""
        if error:
            self.value_label.setText("-")
            self.value_label.setProperty("state", LEVEL_UNKNOWN)
            self.state_label.setText(error)
            self.footnote.setText("")
            self.gauge.clear_level()
            self._restyle()
            return

        if value is None:
            self.value_label.setText("-")
            self.value_label.setProperty("state", LEVEL_UNKNOWN)
            self.state_label.setText("")
            self.footnote.setText(i18n.t("counter.not_reported"))
            self.gauge.clear_level()
            self._restyle()
            return

        self.value_label.setText(self._format(value))
        verdict = judge_level(self.counter, value)
        self._apply_verdict(verdict)

    def _apply_verdict(self, verdict: LevelVerdict) -> None:
        self.value_label.setProperty("state", verdict.state)
        if verdict.percent is None:
            # A part reported as « OK » has no percentage: the value
            # itself is the whole message, so there is nothing to add on
            # its right and no bar to draw.
            self.state_label.setText("")
            self.footnote.setText(i18n.t("counter.no_percentage"))
            self.gauge.clear_level()
        else:
            self.state_label.setText(i18n.t(STATE_WORDS.get(verdict.state, "counter.state_ok")))
            self.footnote.setText(
                i18n.t("counter.level_remaining")
                if verdict.remaining
                else i18n.t("counter.level_consumed")
            )
            self.gauge.set_level(
                verdict.percent,
                verdict.state,
                remaining=verdict.remaining,
            )
        self._restyle()

    def _format(self, value: object) -> str:
        unit = self.counter.unit
        if isinstance(value, (int, float)) and unit == "%":
            return f"{value:g} %"
        return str(value)

    def _restyle(self) -> None:
        """Let the stylesheet pick up the new state property."""
        self.value_label.style().unpolish(self.value_label)
        self.value_label.style().polish(self.value_label)
