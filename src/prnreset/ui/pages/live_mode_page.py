# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Live-mode page: what arming does, and what it costs if it goes wrong.

The banner is enough to know *whether* writes are armed. This page explains
*what that means*: the physical precondition, the confirmation on every
write, the read-back, and the fact that arming is scoped to one printer. It
is deliberately readable without a connected printer, because it is meant to
be read before one is armed.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n

__all__ = ["LiveModePage"]

PREREQUISITES: tuple[str, ...] = (
    "live.prereq.1",
    "live.prereq.2",
    "live.prereq.3",
    "live.prereq.4",
)

FLOW: tuple[str, ...] = (
    "live.flow.1",
    "live.flow.2",
    "live.flow.3",
    "live.flow.4",
)


class _Card(QFrame):
    def __init__(self, title: str, body: str, tone: str = "info") -> None:
        super().__init__()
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


class LiveModePage(QWidget):
    """The explanation of live mode, and the current state."""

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

        title = QLabel(i18n.t("live.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        subtitle = QLabel(i18n.t("live.subtitle"))
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        state_card = QFrame()
        state_card.setObjectName("liveStateCard")
        state_card.setFrameShape(QFrame.NoFrame)
        state_layout = QVBoxLayout(state_card)
        state_layout.setContentsMargins(16, 13, 16, 13)
        state_layout.setSpacing(3)

        state_title = QLabel(i18n.t("live.state_title"))
        state_title.setObjectName("firmwareLabel")
        state_layout.addWidget(state_title)

        self.state_label = QLabel("")
        self.state_label.setObjectName("liveState")
        self.state_label.setWordWrap(True)
        state_layout.addWidget(self.state_label)
        layout.addWidget(state_card)

        layout.addWidget(
            _Card(
                i18n.t("live.risk_title"),
                i18n.t("live.risk_body"),
                "danger",
            )
        )

        prereq_title = QLabel(i18n.t("live.prereq_title"))
        prereq_title.setObjectName("sectionTitle")
        layout.addWidget(prereq_title)
        for key in PREREQUISITES:
            item = QLabel(f"☐ {i18n.t(key)}")
            item.setObjectName("liveItem")
            item.setWordWrap(True)
            layout.addWidget(item)

        flow_title = QLabel(i18n.t("live.flow_title"))
        flow_title.setObjectName("sectionTitle")
        layout.addWidget(flow_title)
        for key in FLOW:
            item = QLabel(f"• {i18n.t(key)}")
            item.setObjectName("liveItem")
            item.setWordWrap(True)
            layout.addWidget(item)

        layout.addWidget(
            _Card(
                i18n.t("live.disarm_title"),
                i18n.t("live.disarm_body"),
                "info",
            )
        )

        buttons = QVBoxLayout()
        read_button = QPushButton(i18n.t("live.arm_button"))
        read_button.setObjectName("primaryButton")
        read_button.clicked.connect(lambda: self.main_window.set_page_by_key("read"))
        buttons.addWidget(read_button, 0, Qt.AlignLeft)

        warnings_button = QPushButton(i18n.t("live.warnings_button"))
        warnings_button.clicked.connect(lambda: self.main_window.set_page_by_key("warnings"))
        buttons.addWidget(warnings_button, 0, Qt.AlignLeft)
        layout.addLayout(buttons)

        layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        self.refresh()

    def refresh(self) -> None:
        policy = self.main_window.policy
        if policy.dry_run:
            self.state_label.setText(i18n.t("live.state_dry"))
            self.state_label.setStyleSheet("color: #15803d;")
        else:
            self.state_label.setText(i18n.t("live.state_live", device=policy._armed_for or "?"))
            self.state_label.setStyleSheet("color: #b91c1c;")
