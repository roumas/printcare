# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""A single step of the guided procedure.

The step card is the visual unit of the wizard: a title, an ordered list of
localized instructions, an optional image, an optional LED-state hint and a
status line.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n

__all__ = ["StepCard"]


class StepCard(QFrame):
    """Visual card describing one procedure step."""

    def __init__(
        self,
        title: str,
        instructions: list[dict[str, str]],
        *,
        image_path: Path | None = None,
        hint: dict[str, str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("stepCard")
        self.setFrameShape(QFrame.StyledPanel)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        title_label = QLabel(title)
        title_label.setObjectName("stepTitle")
        title_label.setWordWrap(True)
        layout.addWidget(title_label)

        body = QHBoxLayout()
        body.setSpacing(12)

        self.steps = QListWidget()
        self.steps.setFrameShape(QFrame.NoFrame)
        self.steps.setObjectName("stepList")
        self.steps.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for instruction in instructions:
            text = instruction.get(i18n.current_language()) or instruction.get("en", "")
            self.steps.addItem(QListWidgetItem(text))
        # A scroll area asks for 192 px of height by default, which makes
        # every card taller than its text. The list is as tall as its rows.
        self._fit_steps_height()
        body.addWidget(self.steps, 1)

        if image_path and image_path.exists():
            pixmap = QPixmap(str(image_path))
            if not pixmap.isNull():
                image_label = QLabel()
                image_label.setPixmap(pixmap.scaledToWidth(260, Qt.SmoothTransformation))
                image_label.setObjectName("stepImage")
                body.addWidget(image_label)

        layout.addLayout(body)

        if hint:
            hint_text = hint.get(i18n.current_language()) or hint.get("en", "")
            hint_label = QLabel(i18n.t("step.hint", text=hint_text))
            hint_label.setObjectName("stepHint")
            hint_label.setWordWrap(True)
            layout.addWidget(hint_label)

    def _fit_steps_height(self) -> None:
        """Size the list to its rows instead of the 192 px scroll-area default."""
        rows = sum(max(0, self.steps.sizeHintForRow(row)) for row in range(self.steps.count()))
        self.steps.setFixedHeight(rows + 2 * self.steps.frameWidth() + 10)

    def set_status(self, text: str, *, error: bool = False) -> None:
        status = QLabel(text)
        status.setObjectName("stepStatus")
        status.setWordWrap(True)
        status.setStyleSheet("color: #ff6060;" if error else "color: #60c060;")
        layout = self.layout()
        if layout is not None:
            layout.addWidget(status)
