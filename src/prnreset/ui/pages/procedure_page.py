# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Guided procedure page.

This is the page that answers the original question: one place that lists
every supported printer with its visual steps and explains how each
manufacturer expects the machine to be controlled.

Layout
------
* Left: the list of supported models, grouped by brand.
* Right: the step cards for the selected model (service mode, counter read,
  reset), each with localized instructions and an image when available.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.session import PrinterSession
from prnreset.core.transport import TransportError
from prnreset.ui.widgets.step_card import StepCard

__all__ = ["ProcedurePage"]

IMAGES_DIR = Path(__file__).resolve().parent.parent.parent / "resources" / "images"


class ProcedurePage(QWidget):
    """Model list + guided steps."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        self.session: PrinterSession | None = None
        self.manifest_id: str = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel(i18n.t("procedure.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        subtitle = QLabel(i18n.t("procedure.subtitle"))
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        splitter = QSplitter(Qt.Horizontal)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left.setMinimumWidth(240)
        left.setMaximumWidth(360)

        self.brand_combo = QComboBox()
        self.brand_combo.currentIndexChanged.connect(self._on_brand_changed)
        left_layout.addWidget(self.brand_combo)

        self.model_list = QListWidget()
        self.model_list.setObjectName("modelList")
        self.model_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.model_list.itemClicked.connect(self._on_model_clicked)
        left_layout.addWidget(self.model_list, 1)
        splitter.addWidget(left)

        right = QScrollArea()
        right.setWidgetResizable(True)
        right.setMinimumWidth(420)
        self.steps_container = QWidget()
        self.steps_layout = QVBoxLayout(self.steps_container)
        self.steps_layout.setAlignment(Qt.AlignTop)
        right.setWidget(self.steps_container)
        splitter.addWidget(right)

        # A fixed proportion from the start: the step cards need the room,
        # and the model list only needs a column. Without this the splitter
        # gives almost everything to the list and the cards overlap in a
        # sliver of width.
        splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([280, 700])
        layout.addWidget(splitter, 1)

        self.status = QLabel("")
        self.status.setObjectName("pageStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self._populate_brands()

    # -------------------------------------------------------------- listing

    def _populate_brands(self) -> None:
        registry = self.main_window.registry
        # Filling the combo emits currentIndexChanged, which would render
        # the steps several times over; the render is done once, below.
        self.brand_combo.blockSignals(True)
        self.brand_combo.clear()
        self.brand_combo.addItem(i18n.t("procedure.all_brands"), "")
        for brand in registry.brands():
            self.brand_combo.addItem(brand, brand)
        self.brand_combo.setCurrentIndex(0)
        self.brand_combo.blockSignals(False)
        self._populate_models("")

    def _on_brand_changed(self, index: int) -> None:
        brand = self.brand_combo.itemData(index)
        self._populate_models(brand or "")

    def _populate_models(self, brand: str) -> None:
        registry = self.main_window.registry
        self.model_list.clear()
        manifests = registry.by_brand(brand) if brand else registry.all()
        for manifest in manifests:
            badge = "" if manifest.verified else i18n.t("procedure.unverified_badge")
            label = f"{manifest.display_name}  {badge}".strip()
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, manifest.id)
            self.model_list.addItem(item)

        # The right pane is the point of the page: selecting the first
        # model (or the connected one) means it is never empty when the
        # page opens.
        if self.model_list.count():
            wanted = self.manifest_id or (self.session.manifest.id if self.session else "")
            row = self._row_for(wanted)
            self.model_list.setCurrentRow(row if row >= 0 else 0)
            item = self.model_list.currentItem()
            if item is not None:
                self._on_model_clicked(item)

    def _row_for(self, manifest_id: str) -> int:
        """The list row holding a manifest, or -1."""
        if not manifest_id:
            return -1
        for row in range(self.model_list.count()):
            item = self.model_list.item(row)
            if item is not None and item.data(Qt.UserRole) == manifest_id:
                return row
        return -1

    def _on_model_clicked(self, item: QListWidgetItem) -> None:
        manifest_id = item.data(Qt.UserRole)
        if manifest_id:
            self.select_manifest(manifest_id)

    # ------------------------------------------------------------ selection

    def select_manifest(self, manifest_id: str) -> None:
        """Show the procedure for a manifest."""
        registry = self.main_window.registry
        manifest = registry.resolve_id(manifest_id)
        if manifest is None:
            return
        self.manifest_id = manifest_id
        self._render_steps(manifest)

    def set_session(self, session: PrinterSession | None) -> None:
        """Adopt the session detected on the previous page."""
        self.session = session
        if session is not None:
            self.manifest_id = session.manifest.id
            row = self._row_for(self.manifest_id)
            if row >= 0:
                self.model_list.setCurrentRow(row)
            self._render_steps(session.manifest)

    # -------------------------------------------------------------- render

    def _render_steps(self, manifest) -> None:
        while self.steps_layout.count():
            item = self.steps_layout.takeAt(0)
            if item is None:
                continue
            widget = item.widget()
            if widget is not None:
                # Detach first: a deferred deletion would leave the old
                # steps visible, drawn over the new ones.
                widget.setParent(None)
                widget.deleteLater()

        lang = i18n.current_language()

        header = QLabel(manifest.display_name)
        header.setObjectName("procedureModelTitle")
        header.setWordWrap(True)
        self.steps_layout.addWidget(header)

        if manifest.notes:
            notes = QLabel(
                "\n".join(note.get(lang) or note.get("en", "") for note in manifest.notes)
            )
            notes.setObjectName("pageSubtitle")
            notes.setWordWrap(True)
            self.steps_layout.addWidget(notes)

        # --- Step 1: identification -------------------------------------
        identity_steps = [
            {
                "fr": "Branchez l'imprimante et lancez une détection.",
                "en": "Connect the printer and run a detection.",
            },
            {
                "fr": "Ouvrez l'onglet « Détection » puis connectez-vous à l'appareil.",
                "en": "Open the « Detection » tab and connect to the device.",
            },
        ]
        self.steps_layout.addWidget(
            StepCard(
                i18n.t("procedure.step.identify"),
                identity_steps,
                image_path=self._image_for(manifest, "identify"),
            )
        )

        # --- Step 2: service mode ---------------------------------------
        if manifest.service_mode.required and manifest.service_mode.steps:
            image = self._image_for(manifest, "service-mode")
            card = StepCard(
                i18n.t("procedure.step.service_mode"),
                list(manifest.service_mode.steps),
                image_path=image,
                hint=manifest.service_mode.detect,
            )
            self.steps_layout.addWidget(card)

            enter_button = QPushButton(i18n.t("action.enter_service_mode"))
            enter_button.clicked.connect(lambda: self._send_service_mode(manifest))
            self.steps_layout.addWidget(enter_button)
        else:
            no_service = StepCard(
                i18n.t("procedure.step.no_service_mode"),
                [
                    {
                        "fr": "Aucune procédure de mode service n'est nécessaire pour ce modèle.",
                        "en": "No service mode procedure is required for this model.",
                    }
                ],
            )
            self.steps_layout.addWidget(no_service)

        # --- Step 3: counters -------------------------------------------
        counter_lines = []
        for counter in manifest.counters:
            label = manifest.localized(counter.label, lang)
            threshold = (
                i18n.t("procedure.threshold", value=counter.threshold)
                if counter.threshold is not None
                else i18n.t("procedure.no_threshold")
            )
            counter_lines.append({"fr": f"{label} — {threshold}", "en": f"{label} — {threshold}"})
        if counter_lines:
            self.steps_layout.addWidget(StepCard(i18n.t("procedure.step.counters"), counter_lines))

        # --- Step 4: how the vendor controls it --------------------------
        control_lines: list[dict[str, str]] = []
        for note in manifest.protocol.notes:
            text = note.get(lang) or note.get("en", "")
            if text.strip():
                control_lines.append({"fr": text, "en": text})
        if manifest.protocol.eeprom_access:
            access = manifest.protocol.eeprom_access
            control_lines.append({"fr": access, "en": access})
        if control_lines:
            self.steps_layout.addWidget(
                StepCard(i18n.t("procedure.step.vendor_control"), control_lines)
            )

        # --- Step 5: firmware caution ------------------------------------
        if manifest.firmware_known_good:
            firmware_lines = [
                {"fr": f"Firmware vérifié : {fw}", "en": f"Verified firmware: {fw}"}
                for fw in manifest.firmware_known_good
            ]
            self.steps_layout.addWidget(StepCard(i18n.t("procedure.step.firmware"), firmware_lines))

        self.steps_layout.addStretch(1)

    def _image_for(self, manifest, key: str) -> Path | None:
        return IMAGES_DIR / manifest.brand / manifest.model.replace(" ", "_") / f"{key}.png"

    # ------------------------------------------------------------- actions

    def _send_service_mode(self, manifest) -> None:
        if self.session is None:
            self.status.setText(i18n.t("procedure.no_session"))
            return
        from prnreset.core.escp import parse_command

        for command in manifest.service_mode.enter_commands:
            try:
                self.session.transport.write(parse_command(command))
            except TransportError as exc:
                self.status.setText(str(exc))
                return
        self.status.setText(i18n.t("procedure.service_mode_sent"))
