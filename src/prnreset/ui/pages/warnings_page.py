# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Warnings page: what the tool does, and what it cannot undo.

The page is deliberately plain. It is the one screen a user should read
before arming live mode, so it states the physical facts — a reset does
not clean anything, a write can be interrupted, a lease is a contract —
rather than hiding them in a dialog nobody reads.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n

__all__ = ["WarningsPage"]

#: One entry per warning: the i18n key prefix, and how serious it is.
WARNINGS: tuple[tuple[str, str], ...] = (
    ("warnings.card.backup", "caution"),
    ("warnings.card.part", "danger"),
    ("warnings.card.power", "danger"),
    ("warnings.card.live", "caution"),
    ("warnings.card.warranty", "info"),
    ("warnings.card.canon", "info"),
    ("warnings.card.firmware", "caution"),
    ("warnings.card.ink", "info"),
)


class _WarningCard(QFrame):
    """One warning: a coloured edge, a title, a paragraph."""

    def __init__(self, title: str, body: str, tone: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("warningCard")
        self.setProperty("tone", tone)
        self.setFrameShape(QFrame.NoFrame)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 13, 16, 13)
        layout.setSpacing(5)

        title_label = QLabel(title)
        title_label.setObjectName("warningTitle")
        title_label.setWordWrap(True)
        layout.addWidget(title_label)

        body_label = QLabel(body)
        body_label.setObjectName("warningBody")
        body_label.setWordWrap(True)
        layout.addWidget(body_label)


class WarningsPage(QWidget):
    """The list of warnings, always readable, never modal."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        content = QWidget()
        content.setObjectName("pageContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel(i18n.t("warnings.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        subtitle = QLabel(i18n.t("warnings.subtitle"))
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        for key, tone in WARNINGS:
            layout.addWidget(
                _WarningCard(
                    i18n.t(f"{key}.title"),
                    i18n.t(f"{key}.body"),
                    tone,
                )
            )

        layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        outer.addWidget(scroll)
