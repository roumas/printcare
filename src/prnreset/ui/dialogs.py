# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Dialog windows of the interface."""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from html import escape
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.fleet import PHOTO_SUFFIXES, FleetPrinter
from prnreset.core.photo_search import (
    Fetch,
    PhotoCandidate,
    PhotoSearchError,
    download_photo,
    search_photos,
    web_search_url,
)

PREVIEW = QSize(150, 112)
THUMB = QSize(184, 138)

__all__ = ["PhotoSearchDialog", "PrinterRecordDialog", "save_photo_bytes"]


def save_photo_bytes(data: bytes, suffix: str) -> Path:
    """Write a downloaded picture to a temporary file, for ``Fleet.set_photo``."""
    handle, name = tempfile.mkstemp(prefix="prnreset-photo-", suffix=suffix)
    with open(handle, "wb") as stream:
        stream.write(data)
    return Path(name)


class _PhotoSearchWorker(QThread):
    """Searches Commons and downloads the pictures, off the interface thread."""

    #: One candidate and its picture, as soon as it is downloaded.
    found = Signal(object, bytes)
    #: The search is over: the count, and an error message or "".
    finished_search = Signal(int, str)

    def __init__(self, brand: str, model: str, query: str, fetch: Fetch | None) -> None:
        super().__init__()
        self._args = (brand, model, query, fetch)

    def run(self) -> None:
        run_search(*self._args, self.found.emit, self.finished_search.emit)


def run_search(
    brand: str,
    model: str,
    query: str,
    fetch: Fetch | None,
    on_found: Callable[[PhotoCandidate, bytes], object],
    on_done: Callable[[int, str], object],
) -> None:
    """The search itself; callbacks report each picture, then the end."""
    try:
        candidates = search_photos(brand, model, query=query or None, fetch=fetch)
    except PhotoSearchError as exc:
        on_done(0, str(exc))
        return
    count = 0
    for candidate in candidates:
        try:
            data = download_photo(candidate, fetch=fetch)
        except PhotoSearchError:
            continue
        on_found(candidate, data)
        count += 1
    on_done(count, "")


class PhotoSearchDialog(QDialog):
    """Pick a freely licensed photo of the model, found on Wikimedia Commons."""

    ROLE = Qt.ItemDataRole.UserRole + 1

    def __init__(
        self,
        parent: QWidget | None,
        brand: str,
        model: str,
        *,
        fetch: Fetch | None = None,
        threaded: bool = True,
    ) -> None:
        super().__init__(parent)
        self._brand, self._model = brand, model
        self._fetch = fetch
        self._threaded = threaded
        self._worker: _PhotoSearchWorker | None = None
        #: The choice, once the window is accepted.
        self.chosen: PhotoCandidate | None = None
        self.image_data: bytes = b""
        self.setWindowTitle(i18n.t("photo.search.title"))
        self.setModal(True)
        self.resize(720, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        heading = QLabel(i18n.t("photo.search.title"))
        heading.setObjectName("dialogTitle")
        layout.addWidget(heading)
        intro = QLabel(i18n.t("photo.search.intro"))
        intro.setObjectName("pageSubtitle")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        row = QHBoxLayout()
        self.query_edit = QLineEdit()
        label = " ".join(p for p in (brand.capitalize(), model) if p) or "?"
        self.query_edit.setPlaceholderText(i18n.t("photo.search.query_hint", model=label))
        self.query_edit.returnPressed.connect(self.search)
        row.addWidget(self.query_edit, 1)
        self.search_button = QPushButton(i18n.t("photo.search.go"))
        self.search_button.clicked.connect(self.search)
        row.addWidget(self.search_button)
        self.web_button = QPushButton(i18n.t("photo.search.web"))
        self.web_button.setToolTip(i18n.t("photo.search.web_tip"))
        self.web_button.clicked.connect(self._open_web_search)
        row.addWidget(self.web_button)
        layout.addLayout(row)

        self.results = QListWidget()
        self.results.setObjectName("photoResults")
        self.results.setViewMode(QListWidget.ViewMode.IconMode)
        self.results.setIconSize(THUMB)
        self.results.setGridSize(QSize(THUMB.width() + 16, THUMB.height() + 16))
        self.results.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.results.setMovement(QListWidget.Movement.Static)
        self.results.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.results.currentItemChanged.connect(self._show_credit)
        self.results.itemDoubleClicked.connect(lambda _item: self._accept())
        layout.addWidget(self.results, 1)

        self.status = QLabel("")
        self.status.setObjectName("pageSubtitle")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.credit = QLabel("")
        self.credit.setObjectName("photoCredit")
        self.credit.setWordWrap(True)
        layout.addWidget(self.credit)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.use_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.use_button.setText(i18n.t("photo.search.use"))
        self.use_button.setObjectName("primaryButton")
        self.use_button.setEnabled(False)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(i18n.t("action.cancel"))
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def search(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.results.clear()
        self.credit.setText("")
        self.use_button.setEnabled(False)
        self.search_button.setEnabled(False)
        self.status.setText(i18n.t("photo.search.searching"))
        args = (self._brand, self._model, self.query_edit.text().strip(), self._fetch)
        if not self._threaded:
            run_search(*args, self._add_result, self._search_done)
            return
        self._worker = _PhotoSearchWorker(*args)
        self._worker.found.connect(self._add_result)
        self._worker.finished_search.connect(self._search_done)
        self._worker.start()

    def _add_result(self, candidate: PhotoCandidate, data: bytes) -> None:
        pixmap = QPixmap()
        if not pixmap.loadFromData(data):
            return
        thumb = pixmap.scaled(
            THUMB, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        item = QListWidgetItem(QIcon(thumb), "")
        item.setToolTip(candidate.title)
        item.setData(self.ROLE, (candidate, data))
        self.results.addItem(item)
        if self.results.count() == 1:
            self.results.setCurrentItem(item)

    def _search_done(self, count: int, error: str) -> None:
        self.search_button.setEnabled(True)
        if error:
            self.status.setText(i18n.t("photo.search.failed", error=error))
        elif not self.results.count():
            self.status.setText(i18n.t("photo.search.none"))
        else:
            self.status.setText(i18n.t("photo.search.found", count=self.results.count()))

    def _show_credit(self, item: QListWidgetItem | None, _previous: object = None) -> None:
        payload = item.data(self.ROLE) if item is not None else None
        self.use_button.setEnabled(payload is not None)
        if payload is None:
            self.credit.setText("")
            return
        candidate: PhotoCandidate = payload[0]
        self.credit.setText(
            f"<b>{escape(candidate.title)}</b><br>"
            + escape(
                i18n.t(
                    "photo.search.credit",
                    author=candidate.author or "?",
                    license=candidate.license or "?",
                )
            )
        )

    def _open_web_search(self) -> None:
        QDesktopServices.openUrl(QUrl(web_search_url(self._brand, self._model)))

    def _accept(self) -> None:
        item = self.results.currentItem()
        payload = item.data(self.ROLE) if item is not None else None
        if payload is None:
            return
        self.chosen, self.image_data = payload
        self.accept()

    def done(self, result: int) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(15000)
        super().done(result)


class PrinterRecordDialog(QDialog):
    """Create or edit the record of a printer of the fleet.

    The same window serves both cases: for a new printer it is filled from
    the connected machine and offers to file a first backup at once.
    """

    def __init__(
        self,
        parent: QWidget | None,
        printer: FleetPrinter,
        *,
        new: bool,
        can_backup: bool = False,
        current_photo: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.printer = printer
        self._new = new
        #: A picture chosen in the window, filed by the caller on save.
        self.photo_path: Path | None = None
        #: Credit of a picture found online (author, licence, source).
        self.photo_credit = ""
        self._current_photo = current_photo
        self.setWindowTitle(i18n.t("fleet.dialog.title_new" if new else "fleet.dialog.title_edit"))
        self.setModal(True)
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        heading = QLabel(i18n.t("fleet.dialog.title_new" if new else "fleet.dialog.title_edit"))
        heading.setObjectName("dialogTitle")
        layout.addWidget(heading)

        model = " ".join(part for part in (printer.brand.capitalize(), printer.model) if part)
        if model or printer.device_key:
            info = QLabel(
                i18n.t(
                    "fleet.dialog.machine",
                    model=model or "—",
                    device=printer.device_key or "—",
                )
            )
            info.setObjectName("pageSubtitle")
            info.setWordWrap(True)
            layout.addWidget(info)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(9)

        self.name_edit = QLineEdit(printer.name)
        self.name_edit.setPlaceholderText(i18n.t("fleet.field.name_hint"))
        form.addRow(i18n.t("fleet.field.name"), self.name_edit)

        self.location_edit = QLineEdit(printer.location)
        self.location_edit.setPlaceholderText(i18n.t("fleet.field.location_hint"))
        form.addRow(i18n.t("fleet.field.location"), self.location_edit)

        self.owner_edit = QLineEdit(printer.owner)
        self.owner_edit.setPlaceholderText(i18n.t("fleet.field.owner_hint"))
        form.addRow(i18n.t("fleet.field.owner"), self.owner_edit)

        self.serial_edit = QLineEdit(printer.serial)
        form.addRow(i18n.t("fleet.field.serial"), self.serial_edit)

        self.notes_edit = QPlainTextEdit(printer.notes)
        self.notes_edit.setPlaceholderText(i18n.t("fleet.field.notes_hint"))
        self.notes_edit.setFixedHeight(90)
        form.addRow(i18n.t("fleet.field.notes"), self.notes_edit)

        # The photo: a preview and a button, so the machine is recognised
        # at a glance in the fleet list.
        photo_row = QHBoxLayout()
        photo_row.setSpacing(12)
        self.photo_preview = QLabel()
        self.photo_preview.setObjectName("photoPreview")
        self.photo_preview.setFixedSize(PREVIEW)
        self.photo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        photo_row.addWidget(self.photo_preview)
        self.photo_button = QPushButton(i18n.t("fleet.dialog.choose_photo"))
        self.photo_button.clicked.connect(self._choose_photo)
        photo_row.addWidget(self.photo_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.online_button = QPushButton(i18n.t("fleet.dialog.find_photo"))
        self.online_button.setToolTip(i18n.t("photo.search.intro"))
        self.online_button.clicked.connect(self._find_photo_online)
        photo_row.addWidget(self.online_button, 0, Qt.AlignmentFlag.AlignVCenter)
        photo_row.addStretch(1)
        form.addRow(i18n.t("fleet.field.photo"), photo_row)
        layout.addLayout(form)
        self._show_preview(current_photo)

        self.backup_check = QCheckBox(i18n.t("fleet.dialog.backup_now"))
        self.backup_check.setChecked(can_backup)
        self.backup_check.setEnabled(can_backup)
        if not can_backup:
            self.backup_check.setToolTip(i18n.t("fleet.dialog.backup_unavailable"))
        self.backup_check.setVisible(new)
        layout.addWidget(self.backup_check)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        save = buttons.button(QDialogButtonBox.StandardButton.Save)
        save.setText(i18n.t("fleet.dialog.save"))
        save.setObjectName("primaryButton")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(i18n.t("action.cancel"))
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.name_edit.textChanged.connect(lambda text: save.setEnabled(bool(text.strip())))
        save.setEnabled(bool(printer.name.strip()))

    def _show_preview(self, path: Path | None) -> None:
        pixmap = QPixmap(str(path)) if path else QPixmap()
        if pixmap.isNull():
            self.photo_preview.setText(i18n.t("fleet.dialog.no_photo"))
            self.photo_preview.setPixmap(QPixmap())
            return
        self.photo_preview.setPixmap(
            pixmap.scaled(
                PREVIEW,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _choose_photo(self) -> None:
        patterns = " ".join(f"*{s}" for s in sorted(PHOTO_SUFFIXES))
        filename, _filter = QFileDialog.getOpenFileName(
            self, i18n.t("fleet.photo"), "", f"{i18n.t('fleet.photo_filter')} ({patterns})"
        )
        if filename:
            self.photo_path = Path(filename)
            self.photo_credit = ""
            self._show_preview(self.photo_path)

    def _find_photo_online(self) -> None:
        dialog = PhotoSearchDialog(self, self.printer.brand, self.printer.model)
        dialog.search()
        if dialog.exec() and dialog.chosen is not None:
            self.photo_path = save_photo_bytes(dialog.image_data, dialog.chosen.suffix)
            self.photo_credit = dialog.chosen.credit
            self._show_preview(self.photo_path)

    @property
    def backup_requested(self) -> bool:
        return self._new and self.backup_check.isChecked()

    def _accept(self) -> None:
        self.printer.name = self.name_edit.text().strip()
        self.printer.location = self.location_edit.text().strip()
        self.printer.owner = self.owner_edit.text().strip()
        self.printer.serial = self.serial_edit.text().strip()
        self.printer.notes = self.notes_edit.toPlainText().strip()
        self.accept()
