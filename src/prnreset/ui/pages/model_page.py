# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Supported models page.

A catalogue of every printer model the project knows about, with its
verification status, its counters and the way its manufacturer expects it to
be controlled.

Two sources are listed side by side:

* the **hand-written manifests**, which describe a model thoroughly —
  physical procedure, labels, warnings;
* the **maintenance databases**, which cover more models in a
  machine-readable way only. The Epson database knows the protocol
  parameters of more than 1 200 models; the Canon one knows the
  service-mode procedure of every Canon family. The models they add are
  generated on demand, and are flagged as such.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.canon_db import CanonModelProfile
from prnreset.core.canon_db import database as canon_database
from prnreset.core.epson_db import EpsonModelProfile, database
from prnreset.core.manifest import model_slug, normalize
from prnreset.core.models import PrinterManifest

__all__ = ["ModelsPage"]

COL_BRAND = 0
COL_MODEL = 1
COL_COUNTERS = 2
COL_STATUS = 3
COL_SOURCE = 4
COL_ID = 5

SOURCE_MANIFEST = "manifest"
SOURCE_DATABASE = "database"
SOURCE_CANON_DATABASE = "canon-database"


class ModelsPage(QWidget):
    """Catalogue of supported models."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        #: One entry per table row: the source and the object it describes.
        self._entries: list[tuple[str, object]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel(i18n.t("models.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        toolbar = QHBoxLayout()
        self.filter_input = QLineEdit()
        self.filter_input.setPlaceholderText(i18n.t("models.filter_placeholder"))
        self.filter_input.textChanged.connect(self._apply_filter)
        toolbar.addWidget(self.filter_input, 1)

        self.database_checkbox = QCheckBox(i18n.t("models.include_database"))
        self.database_checkbox.setToolTip(i18n.t("models.include_database_hint"))
        self.database_checkbox.stateChanged.connect(self._on_database_toggled)
        toolbar.addWidget(self.database_checkbox)

        procedure_button = QPushButton(i18n.t("models.show_procedure"))
        procedure_button.clicked.connect(self._show_procedure)
        toolbar.addWidget(procedure_button)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            [
                i18n.t("models.column.brand"),
                i18n.t("models.column.model"),
                i18n.t("models.column.counters"),
                i18n.t("models.column.status"),
                i18n.t("models.column.source"),
                i18n.t("models.column.id"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_MODEL, QHeaderView.Stretch)
        for column in (COL_BRAND, COL_COUNTERS, COL_STATUS, COL_SOURCE, COL_ID):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        layout.addWidget(self.table, 1)

        self.details = QTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(160)
        self.details.setObjectName("modelDetails")
        layout.addWidget(self.details)

        self.table.itemSelectionChanged.connect(self._show_details)

    # ------------------------------------------------------------- populate

    def refresh(self) -> None:
        """Rebuild the catalogue."""
        self._populate()

    def _on_database_toggled(self) -> None:
        self._populate()

    def _populate(self) -> None:
        registry = self.main_window.registry
        self.table.setRowCount(0)
        self._entries = []

        for manifest in registry.all():
            self._add_manifest_row(manifest)

        if self.database_checkbox.isChecked():
            self._add_database_rows()

        self._apply_filter(self.filter_input.text())

    def _add_manifest_row(self, manifest: PrinterManifest) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, COL_BRAND, QTableWidgetItem(manifest.brand))
        self.table.setItem(row, COL_MODEL, QTableWidgetItem(manifest.display_name))
        self.table.setItem(row, COL_COUNTERS, QTableWidgetItem(str(len(manifest.counters))))
        status = (
            i18n.t("models.status.verified")
            if manifest.verified
            else i18n.t("models.status.unverified")
        )
        self.table.setItem(row, COL_STATUS, QTableWidgetItem(status))
        self.table.setItem(row, COL_SOURCE, QTableWidgetItem(i18n.t("models.source.manifest")))
        self.table.setItem(row, COL_ID, QTableWidgetItem(manifest.id))
        self._entries.append((SOURCE_MANIFEST, manifest))

    def _add_database_rows(self) -> None:
        """Add the models of the maintenance databases.

        The models that already have a hand-written manifest are skipped:
        the manifest is the better description.
        """
        self._add_epson_database_rows()
        self._add_canon_database_rows()

    def _add_epson_database_rows(self) -> None:
        registry = self.main_window.registry
        db = database()

        described = {
            normalize(manifest.model)
            for manifest in registry.all()
            if manifest.brand.lower() == "epson"
        }

        for name in db.names:
            if normalize(name) in described:
                continue
            profile = db.get(name)
            if profile is None:
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, COL_BRAND, QTableWidgetItem("epson"))
            self.table.setItem(row, COL_MODEL, QTableWidgetItem(name))
            self.table.setItem(row, COL_COUNTERS, QTableWidgetItem(str(len(profile.counters))))
            self.table.setItem(row, COL_STATUS, QTableWidgetItem(i18n.t("models.status.database")))
            self.table.setItem(row, COL_SOURCE, QTableWidgetItem(i18n.t("models.source.database")))
            self.table.setItem(row, COL_ID, QTableWidgetItem(f"epson.{model_slug(name)}"))
            self._entries.append((SOURCE_DATABASE, profile))

    def _add_canon_database_rows(self) -> None:
        """Add the Canon series the service-mode database knows about."""
        registry = self.main_window.registry
        db = canon_database()

        described = {
            normalize(manifest.model)
            for manifest in registry.all()
            if manifest.brand.lower() == "canon"
        }

        for name in db.names:
            profile = db.get(name)
            if profile is None or normalize(name) in described:
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, COL_BRAND, QTableWidgetItem("canon"))
            self.table.setItem(row, COL_MODEL, QTableWidgetItem(profile.display_name))
            self.table.setItem(row, COL_COUNTERS, QTableWidgetItem("1"))
            self.table.setItem(row, COL_STATUS, QTableWidgetItem(i18n.t("models.status.database")))
            self.table.setItem(
                row, COL_SOURCE, QTableWidgetItem(i18n.t("models.source.canon_database"))
            )
            self.table.setItem(row, COL_ID, QTableWidgetItem(f"canon.{model_slug(name)}"))
            self._entries.append((SOURCE_CANON_DATABASE, profile))

    # --------------------------------------------------------------- filter

    def _apply_filter(self, text: str) -> None:
        needle = text.strip().lower()
        for row in range(self.table.rowCount()):
            visible = True
            if needle:
                cells = []
                for col in (COL_BRAND, COL_MODEL, COL_ID):
                    item = self.table.item(row, col)
                    cells.append(item.text().lower() if item else "")
                visible = any(needle in cell for cell in cells)
            self.table.setRowHidden(row, not visible)

    # -------------------------------------------------------------- details

    def _current_entry(self) -> tuple[str, object] | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._entries):
            return None
        return self._entries[row]

    def _show_details(self) -> None:
        entry = self._current_entry()
        if entry is None:
            self.details.setPlainText("")
            return
        source, payload = entry
        if source == SOURCE_MANIFEST:
            self._show_manifest_details(payload)  # type: ignore[arg-type]
        elif source == SOURCE_CANON_DATABASE:
            self._show_canon_database_details(payload)  # type: ignore[arg-type]
        else:
            self._show_database_details(payload)  # type: ignore[arg-type]

    def _show_manifest_details(self, manifest: PrinterManifest) -> None:
        lang = i18n.current_language()
        lines = [
            f"{manifest.display_name}  ({manifest.id})",
            "",
            i18n.t("models.details.counters"),
        ]
        for counter in manifest.counters:
            label = manifest.localized(counter.label, lang)
            lines.append(f"  - {label}: {counter.kind.value}  [{counter.id}]")
        if manifest.protocol.notes:
            lines.append("")
            lines.append(i18n.t("models.details.vendor"))
            for note in manifest.protocol.notes:
                lines.append(f"  - {note.get(lang) or note.get('en', '')}")
        if manifest.service_mode.steps:
            lines.append("")
            lines.append(i18n.t("models.details.service_mode"))
            for step in manifest.service_mode.steps:
                lines.append(f"  - {step.get(lang) or step.get('en', '')}")
        self.details.setPlainText("\n".join(lines))

    def _show_canon_database_details(self, profile: CanonModelProfile) -> None:
        lang = i18n.current_language()
        db = canon_database()
        procedure = db.procedure(profile.procedure)

        lines = [
            profile.display_name,
            "",
            i18n.t("models.details.source"),
            f"  - {i18n.t('models.source.canon_database')}",
        ]
        if procedure is not None:
            lines.append(f"  - {i18n.t('models.details.taps')}: {procedure.taps}")
            lines.append("")
            lines.append(i18n.t("models.details.procedure"))
            for step in procedure.steps:
                lines.append(f"  - {step.get(lang) or step.get('en', '')}")
        if profile.support:
            lines.append("")
            lines.append(i18n.t("models.details.support"))
            lines.append(f"  - {', '.join(profile.support)}")
        self.details.setPlainText("\n".join(lines))

    def _show_database_details(self, profile: EpsonModelProfile) -> None:
        lines = [
            f"Epson {profile.name}",
            "",
            i18n.t("models.details.source"),
            f"  - {i18n.t('models.source.database')}",
            f"  - {i18n.t('models.details.read_key')}: {profile.read_key.hex()}",
            "",
            i18n.t("models.details.counters"),
        ]
        for counter in profile.counters:
            cells = ", ".join(str(address) for address in counter.addresses)
            divider = counter.divider if counter.divider is not None else "-"
            lines.append(f"  - {counter.id}: {i18n.t('models.details.cells')} {cells}")
            lines.append(f"    {i18n.t('models.details.divider')}: {divider}")
        if profile.reset:
            cells = ", ".join(
                f"{address}={value}" for address, value in sorted(profile.reset.items())
            )
            lines.append("")
            lines.append(i18n.t("models.details.reset_cells"))
            lines.append(f"  - {cells}")
        self.details.setPlainText("\n".join(lines))

    # -------------------------------------------------------------- actions

    def _show_procedure(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._entries):
            return
        manifest_id = self.table.item(row, COL_ID)
        if manifest_id is None:
            return
        self.main_window.select_manifest(manifest_id.text())
