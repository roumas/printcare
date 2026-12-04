# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Maintenance page: illustrated guides for the routine care of a printer.

On the left, the guides (nozzle check, head cleaning, alignment, refill,
waste pads, rollers, paper jam, toner), filtered by type of printer. On
the right, the selected guide one step at a time, with an animation that
shows what happens inside the machine, the tools needed, the warnings and
the menu path for the brand of the connected printer.
"""

from __future__ import annotations

from html import escape
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.guides import Guide, guides_for, printer_type
from prnreset.ui.widgets.guide_anim import GuideAnimation

if TYPE_CHECKING:
    from prnreset.ui.main_window import MainWindow

__all__ = ["MaintenancePage"]

ROLE_GUIDE = Qt.ItemDataRole.UserRole + 1
ICONS = {
    "nozzle_check": "🔍",
    "head_cleaning": "🧽",
    "head_alignment": "📐",
    "ink_refill": "🧴",
    "waste_pads": "🧻",
    "roller_cleaning": "⚙️",
    "paper_jam": "📄",
    "toner_drum": "🖨️",
    "compatible_cartridges": "🔄",
}


class MaintenancePage(QWidget):
    """The guides, a list on the left and the selected one on the right."""

    def __init__(self, main_window: MainWindow) -> None:
        super().__init__()
        self.main_window = main_window
        self._brand = ""
        self._guide: Guide | None = None
        self._step = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 18)
        outer.setSpacing(12)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel(i18n.t("maintenance.title"))
        title.setObjectName("pageTitle")
        titles.addWidget(title)
        subtitle = QLabel(i18n.t("maintenance.subtitle"))
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        titles.addWidget(subtitle)
        head.addLayout(titles, 1)
        self.filter = QComboBox()
        self.filter.addItem(i18n.t("maintenance.filter.all"), None)
        self.filter.addItem(i18n.t("maintenance.filter.inkjet"), "inkjet")
        self.filter.addItem(i18n.t("maintenance.filter.laser"), "laser")
        self.filter.currentIndexChanged.connect(self._fill_list)
        head.addWidget(self.filter, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(16)
        self.list = QListWidget()
        self.list.setObjectName("guideList")
        self.list.setFixedWidth(270)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setWordWrap(True)
        self.list.currentItemChanged.connect(self._on_selected)
        body.addWidget(self.list)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        detail = QFrame()
        detail.setObjectName("guideDetail")
        layout = QVBoxLayout(detail)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)

        self.guide_title = QLabel("")
        self.guide_title.setObjectName("guideTitle")
        self.guide_title.setWordWrap(True)
        layout.addWidget(self.guide_title)
        self.meta = QLabel("")
        self.meta.setObjectName("guideMeta")
        self.meta.setWordWrap(True)
        layout.addWidget(self.meta)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setObjectName("guideSummary")
        layout.addWidget(self.summary)

        self.animation = GuideAnimation()
        # Short enough to keep the step and its buttons in view.
        self.animation.setFixedHeight(220)
        layout.addWidget(self.animation)

        step_box = QFrame()
        step_box.setObjectName("guideStep")
        step_layout = QVBoxLayout(step_box)
        step_layout.setContentsMargins(16, 12, 16, 12)
        step_layout.setSpacing(6)
        self.step_counter = QLabel("")
        self.step_counter.setObjectName("guideStepCounter")
        step_layout.addWidget(self.step_counter)
        self.step_title = QLabel("")
        self.step_title.setObjectName("guideStepTitle")
        self.step_title.setWordWrap(True)
        step_layout.addWidget(self.step_title)
        self.step_text = QLabel("")
        self.step_text.setWordWrap(True)
        self.step_text.setObjectName("guideStepText")
        step_layout.addWidget(self.step_text)
        nav = QHBoxLayout()
        self.dots = QLabel("")
        self.dots.setObjectName("guideDots")
        nav.addWidget(self.dots, 1)
        self.prev_button = QPushButton("←  " + i18n.t("maintenance.prev"))
        self.prev_button.clicked.connect(self.previous_step)
        nav.addWidget(self.prev_button)
        self.next_button = QPushButton(i18n.t("maintenance.next") + "  →")
        self.next_button.setObjectName("primaryButton")
        self.next_button.clicked.connect(self.next_step)
        nav.addWidget(self.next_button)
        step_layout.addLayout(nav)
        layout.addWidget(step_box)

        self.tools = QLabel("")
        self.tools.setWordWrap(True)
        self.tools.setObjectName("guideInfo")
        layout.addWidget(self.tools)
        self.brand_tip = QLabel("")
        self.brand_tip.setWordWrap(True)
        self.brand_tip.setObjectName("guideBrand")
        layout.addWidget(self.brand_tip)
        self.warnings = QLabel("")
        self.warnings.setWordWrap(True)
        self.warnings.setObjectName("guideWarning")
        layout.addWidget(self.warnings)
        layout.addStretch(1)
        scroll.setWidget(detail)
        body.addWidget(scroll, 1)
        outer.addLayout(body, 1)

        self._fill_list()

    # ------------------------------------------------------------ content

    @staticmethod
    def _lang() -> str:
        return i18n.current_language()

    def set_session(self, session: Any) -> None:
        """A printer became active: its type filters the list, its brand the tips."""
        manifest = getattr(session, "manifest", None)
        self._brand = str(getattr(manifest, "brand", "") or "")
        kind = printer_type(self._brand) if self._brand else None
        index = self.filter.findData(kind)
        if index >= 0 and index != self.filter.currentIndex():
            self.filter.setCurrentIndex(index)  # refills the list
        else:
            self._render()

    def _fill_list(self) -> None:
        current = self._guide.id if self._guide else None
        self.list.blockSignals(True)
        self.list.clear()
        lang = self._lang()
        for guide in guides_for(self.filter.currentData()):
            icon = ICONS.get(guide.id, "•")
            item = QListWidgetItem(f"{icon}  {guide.t(guide.title, lang)}")
            item.setData(ROLE_GUIDE, guide)
            item.setToolTip(guide.t(guide.summary, lang))
            self.list.addItem(item)
        self.list.blockSignals(False)
        rows = [self.list.item(i).data(ROLE_GUIDE).id for i in range(self.list.count())]
        self.list.setCurrentRow(rows.index(current) if current in rows else 0)

    def _on_selected(self, item: QListWidgetItem | None, _previous: object = None) -> None:
        self._guide = item.data(ROLE_GUIDE) if item is not None else None
        self._step = 0
        self._render()

    def show_guide(self, guide_id: str) -> bool:
        """Open one guide by its id (from another page or a menu)."""
        for attempt in range(2):
            for row in range(self.list.count()):
                if self.list.item(row).data(ROLE_GUIDE).id == guide_id:
                    self.list.setCurrentRow(row)
                    return True
            if attempt == 0 and self.filter.currentIndex() != 0:
                self.filter.setCurrentIndex(0)
        return False

    def next_step(self) -> None:
        if self._guide and self._step < len(self._guide.steps) - 1:
            self._step += 1
            self._render()

    def previous_step(self) -> None:
        if self._step > 0:
            self._step -= 1
            self._render()

    def _render(self) -> None:
        guide = self._guide
        if guide is None:
            return
        lang = self._lang()
        self.guide_title.setText(guide.t(guide.title, lang))
        difficulty = i18n.t(f"maintenance.difficulty.{guide.difficulty}")
        self.meta.setText(
            "  ·  ".join(
                (
                    i18n.t("maintenance.duration", minutes=guide.minutes),
                    difficulty,
                    i18n.t("maintenance.step_count", count=len(guide.steps)),
                )
            )
        )
        self.summary.setText(guide.t(guide.summary, lang))

        total = len(guide.steps)
        step = guide.steps[self._step] if total else None
        self.animation.set_kind(guide.step_animation(self._step) if total else guide.animation)
        self.step_counter.setText(i18n.t("maintenance.step", n=self._step + 1, total=total))
        self.step_title.setText(guide.t(step.title, lang) if step else "")
        self.step_text.setText(guide.t(step.text, lang) if step else "")
        self.dots.setText(" ".join("●" if i == self._step else "○" for i in range(total)))
        self.prev_button.setEnabled(self._step > 0)
        self.next_button.setEnabled(self._step < total - 1)

        tools = [guide.t(tool, lang) for tool in guide.tools]
        self.tools.setText(
            f"<b>{escape(i18n.t('maintenance.tools'))}</b> {escape(' · '.join(tools))}"
            if tools
            else ""
        )
        self.tools.setVisible(bool(tools))

        tips = []
        if self._brand and guide.brand_tip(self._brand, lang):
            tips = [guide.brand_tip(self._brand, lang)]
        else:
            tips = [guide.t(text, lang) for text in guide.brands.values()]
        self.brand_tip.setText(
            f"<b>{escape(i18n.t('maintenance.brands'))}</b><br>"
            + "<br>".join(escape(tip) for tip in tips)
            if tips
            else ""
        )
        self.brand_tip.setVisible(bool(tips))

        warnings = [guide.t(text, lang) for text in guide.warnings]
        self.warnings.setText(
            f"<b>⚠ {escape(i18n.t('maintenance.warnings'))}</b><br>"
            + "<br>".join(f"• {escape(w)}" for w in warnings)
            if warnings
            else ""
        )
        self.warnings.setVisible(bool(warnings))
