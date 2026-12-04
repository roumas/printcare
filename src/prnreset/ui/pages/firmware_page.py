# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Firmware ("BIOS") page.

The page reads the installed revision, points at the manufacturer's official
support page, and verifies a downloaded image by its SHA-256. It deliberately
has no "flash" button: a firmware write is done with the vendor utility, on a
printer that cannot lose power. The page says that in plain language instead
of hiding it behind a warning dialog.
"""

from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.firmware import FileVerification, FirmwareInfo, verify_file
from prnreset.core.session import PrinterSession

__all__ = ["FirmwarePage"]

#: The guided steps, in order. One physical action per step.
GUIDED_STEPS: tuple[str, ...] = (
    "firmware.step.1",
    "firmware.step.2",
    "firmware.step.3",
    "firmware.step.4",
    "firmware.step.5",
)


class _Card(QFrame):
    """A white card with a title and a body."""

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


class FirmwarePage(QWidget):
    """Read the firmware revision and verify a downloaded file."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        self.session: PrinterSession | None = None
        self.info: FirmwareInfo | None = None
        self._file_path = ""
        self._last_verification: FileVerification | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        content = QWidget()
        content.setObjectName("pageContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel(i18n.t("firmware.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        self.subtitle = QLabel(i18n.t("firmware.subtitle"))
        self.subtitle.setObjectName("pageSubtitle")
        self.subtitle.setWordWrap(True)
        layout.addWidget(self.subtitle)

        self.current_card = QFrame()
        self.current_card.setObjectName("firmwareCard")
        self.current_card.setFrameShape(QFrame.NoFrame)
        card_layout = QVBoxLayout(self.current_card)
        card_layout.setContentsMargins(16, 13, 16, 13)
        card_layout.setSpacing(3)

        current_title = QLabel(i18n.t("firmware.current_title"))
        current_title.setObjectName("firmwareLabel")
        card_layout.addWidget(current_title)

        self.version_label = QLabel("—")
        self.version_label.setObjectName("firmwareVersion")
        card_layout.addWidget(self.version_label)

        self.source_label = QLabel("")
        self.source_label.setObjectName("firmwareSource")
        self.source_label.setWordWrap(True)
        card_layout.addWidget(self.source_label)
        layout.addWidget(self.current_card)

        self.official_link = QLabel("")
        self.official_link.setObjectName("officialLink")
        self.official_link.setWordWrap(True)
        self.official_link.setTextFormat(Qt.RichText)
        self.official_link.setOpenExternalLinks(True)
        layout.addWidget(self.official_link)

        layout.addWidget(
            _Card(
                i18n.t("firmware.danger_title"),
                i18n.t("firmware.danger_body"),
                "danger",
            )
        )

        steps_title = QLabel(i18n.t("firmware.steps_title"))
        steps_title.setObjectName("sectionTitle")
        layout.addWidget(steps_title)
        for key in GUIDED_STEPS:
            step = QLabel(i18n.t(key))
            step.setObjectName("firmwareStep")
            step.setWordWrap(True)
            layout.addWidget(step)

        verify_title = QLabel(i18n.t("firmware.file_title"))
        verify_title.setObjectName("sectionTitle")
        layout.addWidget(verify_title)

        file_row = QHBoxLayout()
        self.file_label = QLabel(i18n.t("firmware.no_file"))
        self.file_label.setObjectName("firmwareFile")
        self.file_label.setWordWrap(True)
        file_row.addWidget(self.file_label, 1)

        self.choose_button = QPushButton(i18n.t("firmware.choose"))
        self.choose_button.clicked.connect(self.choose_file)
        file_row.addWidget(self.choose_button)
        layout.addLayout(file_row)

        self.expected_input = QLineEdit()
        self.expected_input.setPlaceholderText(i18n.t("firmware.expected"))
        layout.addWidget(self.expected_input)

        action_row = QHBoxLayout()
        self.verify_button = QPushButton(i18n.t("firmware.verify"))
        self.verify_button.setObjectName("primaryButton")
        self.verify_button.clicked.connect(self.verify_selected)
        action_row.addWidget(self.verify_button)
        action_row.addStretch(1)
        layout.addLayout(action_row)

        self.result = QLabel("")
        self.result.setObjectName("firmwareResult")
        self.result.setWordWrap(True)
        self.result.setVisible(False)
        layout.addWidget(self.result)

        # A dated backup before a firmware update is the safety net: if the
        # revision changes the maintenance memory, the previous state is one
        # file away.
        backup_title = QLabel(i18n.t("firmware.pre_backup_title"))
        backup_title.setObjectName("sectionTitle")
        layout.addWidget(backup_title)

        self.pre_backup_hint = QLabel(i18n.t("firmware.pre_backup_hint"))
        self.pre_backup_hint.setObjectName("pageSubtitle")
        self.pre_backup_hint.setWordWrap(True)
        layout.addWidget(self.pre_backup_hint)

        self.pre_backup_button = QPushButton(i18n.t("firmware.pre_backup_button"))
        self.pre_backup_button.clicked.connect(self.take_pre_backup)
        self.pre_backup_button.setEnabled(False)
        layout.addWidget(self.pre_backup_button, 0, Qt.AlignLeft)

        self.pre_backup_result = QLabel("")
        self.pre_backup_result.setObjectName("firmwareResult")
        self.pre_backup_result.setWordWrap(True)
        self.pre_backup_result.setVisible(False)
        layout.addWidget(self.pre_backup_result)

        # The tool does not flash the image itself, but it does keep the
        # dated record the intervention report needs.
        record_title = QLabel(i18n.t("firmware.record_title"))
        record_title.setObjectName("sectionTitle")
        layout.addWidget(record_title)

        self.record_hint = QLabel(i18n.t("firmware.record_hint"))
        self.record_hint.setObjectName("pageSubtitle")
        self.record_hint.setWordWrap(True)
        layout.addWidget(self.record_hint)

        self.new_version_input = QLineEdit()
        self.new_version_input.setPlaceholderText(i18n.t("firmware.record_placeholder"))
        self.new_version_input.textChanged.connect(self._update_record_button)
        layout.addWidget(self.new_version_input)

        self.notes_input = QLineEdit()
        self.notes_input.setPlaceholderText(i18n.t("firmware.record_notes"))
        layout.addWidget(self.notes_input)

        record_row = QHBoxLayout()
        self.record_button = QPushButton(i18n.t("firmware.record_button"))
        self.record_button.clicked.connect(self.record_update)
        self.record_button.setEnabled(False)
        record_row.addWidget(self.record_button)
        record_row.addStretch(1)
        layout.addLayout(record_row)

        self.record_result = QLabel("")
        self.record_result.setObjectName("firmwareResult")
        self.record_result.setWordWrap(True)
        self.record_result.setVisible(False)
        layout.addWidget(self.record_result)

        flash_title = QLabel(i18n.t("firmware.flash_title"))
        flash_title.setObjectName("sectionTitle")
        layout.addWidget(flash_title)

        self.flash_note = QLabel(i18n.t("firmware.flash_disabled_body"))
        self.flash_note.setObjectName("pageSubtitle")
        self.flash_note.setWordWrap(True)
        layout.addWidget(self.flash_note)

        self.flash_button = QPushButton(i18n.t("firmware.flash_button"))
        self.flash_button.clicked.connect(self.flash_selected)
        self.flash_button.setEnabled(False)
        self.flash_button.setToolTip(i18n.t("firmware.flash_disabled_tip"))
        layout.addWidget(self.flash_button, 0, Qt.AlignLeft)

        layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        self._set_actions_enabled(False)

    # ------------------------------------------------------------- session

    def set_session(self, session: PrinterSession | None) -> None:
        self.session = session
        if session is None:
            self.subtitle.setText(i18n.t("firmware.subtitle"))
            self._show_unknown("")
            self._update_capabilities()
            return
        self.subtitle.setText(i18n.t("firmware.subtitle_device", device=session.device.description))
        self._update_capabilities()
        self.refresh()

    def refresh(self) -> None:
        if self.session is None:
            self._show_unknown("")
            return
        reader = getattr(self.session, "firmware_info", None)
        if not callable(reader):
            self._show_unknown(i18n.t("firmware.unknown"))
            return
        try:
            info = reader()
        except Exception as exc:
            self.info = None
            self._show_unknown(i18n.t("firmware.read_failed", error=str(exc)))
            return

        self.info = info
        if info.known:
            self.version_label.setText(info.current or "—")
            self.source_label.setText(i18n.t("firmware.source", source=info.source))
            self.source_label.setVisible(True)
        else:
            self._show_unknown(i18n.t("firmware.unknown_body"))
        self._set_official_link(info)

    def _show_unknown(self, reason: str) -> None:
        self.version_label.setText(i18n.t("firmware.unknown"))
        self.source_label.setText(reason)
        self.source_label.setVisible(bool(reason))
        url = self.info.official_url if self.info else ""
        if not url and self.session is not None:
            from prnreset.core.firmware import official_url

            url = official_url(self.session.manifest.brand)
        self._set_official_link_url(url, self.session.manifest.brand if self.session else "")

    def _set_official_link(self, info: FirmwareInfo) -> None:
        self._set_official_link_url(info.official_url, info.brand)

    def _set_official_link_url(self, url: str, brand: str) -> None:
        if not url:
            self.official_link.setVisible(False)
            return
        label = i18n.t(
            "firmware.official_link",
            brand=(brand or "constructeur").capitalize(),
        )
        self.official_link.setText(
            f"{i18n.t('firmware.official_body')}<br>"
            f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'
        )
        self.official_link.setVisible(True)

    # ---------------------------------------------------------- verification

    def _set_actions_enabled(self, enabled: bool) -> None:
        self.choose_button.setEnabled(True)
        self.verify_button.setEnabled(enabled)

    def _update_capabilities(self) -> None:
        connected = self.session is not None
        self.pre_backup_button.setEnabled(connected)
        self._update_record_button()
        can_flash = bool(getattr(self.session, "can_flash_firmware", False))
        self.flash_button.setEnabled(can_flash)
        self.flash_note.setText(
            i18n.t("firmware.flash_enabled_body")
            if can_flash
            else i18n.t("firmware.flash_disabled_body")
        )
        self.flash_button.setToolTip("" if can_flash else i18n.t("firmware.flash_disabled_tip"))

    def _update_record_button(self) -> None:
        self.record_button.setEnabled(
            self.session is not None and bool(self.new_version_input.text().strip())
        )

    def take_pre_backup(self) -> None:
        """Capture a dated image before the operator updates the firmware."""
        if self.session is None:
            self._show_pre_backup(i18n.t("firmware.no_session"), error=True)
            return
        try:
            _backup, path = self.session.take_backup_file(
                event="pre-firmware",
                label=i18n.t("journal.label.pre_firmware"),
            )
        except Exception as exc:
            self._show_pre_backup(
                i18n.t("firmware.pre_backup_failed", error=str(exc)),
                error=True,
            )
            return
        self._show_pre_backup(i18n.t("firmware.pre_backup_ok", path=str(path)))

    def _show_pre_backup(self, text: str, *, error: bool = False) -> None:
        self.pre_backup_result.setText(text)
        self.pre_backup_result.setStyleSheet("color: #b91c1c;" if error else "color: #15803d;")
        self.pre_backup_result.setVisible(True)

    def record_update(self) -> None:
        """Journal a firmware update performed with the vendor utility."""
        if self.session is None:
            self._show_record(i18n.t("firmware.no_session"), error=True)
            return
        version = self.new_version_input.text().strip()
        if not version:
            self._show_record(i18n.t("firmware.record_missing"), error=True)
            return
        verification = self._last_verification
        sha = verification.sha256 if verification is not None else ""
        try:
            self.session.record_firmware_update(
                version,
                file_path=self._file_path,
                sha256=sha,
                notes=self.notes_input.text().strip(),
            )
        except Exception as exc:
            self._show_record(i18n.t("firmware.record_failed", error=str(exc)), error=True)
            return
        self._show_record(i18n.t("firmware.recorded", version=version))
        self.new_version_input.clear()
        self.notes_input.clear()
        self.refresh()

    def _show_record(self, text: str, *, error: bool = False) -> None:
        self.record_result.setText(text)
        self.record_result.setStyleSheet("color: #b91c1c;" if error else "color: #15803d;")
        self.record_result.setVisible(True)

    def flash_selected(self) -> None:
        """Send a verified image, when the model profile implements flashing."""
        if self.session is None or not self._file_path:
            self._show_record(i18n.t("firmware.no_file"), error=True)
            return
        verification = self._last_verification
        try:
            outcome = self.session.flash_firmware(
                self._file_path,
                expected_sha256=verification.sha256 if verification else "",
            )
        except Exception as exc:
            self._show_record(i18n.t("firmware.record_failed", error=str(exc)), error=True)
            return
        self._show_record(
            i18n.t("firmware.recorded", version=outcome.message or "—"),
            error=not outcome.applied,
        )

    def choose_file(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self,
            i18n.t("firmware.choose"),
            "",
            i18n.t("firmware.file_filter"),
        )
        if not path:
            return
        self._file_path = path
        self.file_label.setText(i18n.t("firmware.selected_file", name=Path(path).name))
        self._set_actions_enabled(True)
        self._show_result(None)
        # Compute the hash at once: it is the number the user came for.
        self.verify_selected()

    def verify_selected(self) -> None:
        if not self._file_path:
            self._last_verification = None
            self._show_result(None, error=i18n.t("firmware.no_file"))
            return
        verification = verify_file(self._file_path, self.expected_input.text())
        self._last_verification = verification
        self._show_result(verification)

    def _show_result(
        self,
        verification: FileVerification | None,
        *,
        error: str = "",
    ) -> None:
        if error:
            self.result.setText(error)
            self.result.setStyleSheet("color: #b91c1c;")
            self.result.setVisible(True)
            return
        if verification is None:
            self.result.setVisible(False)
            return
        if verification.error:
            self.result.setText(i18n.t("firmware.file_failed", error=verification.error))
            self.result.setStyleSheet("color: #b91c1c;")
            self.result.setVisible(True)
            return

        body = i18n.t(
            "firmware.file_result",
            name=Path(verification.path).name,
            size=verification.size,
            sha=verification.sha256,
        )
        if verification.expected:
            if verification.matches:
                self.result.setText(f"{body}\n{i18n.t('firmware.file_ok')}")
                self.result.setStyleSheet("color: #15803d;")
            else:
                self.result.setText(f"{body}\n{i18n.t('firmware.file_mismatch')}")
                self.result.setStyleSheet("color: #b91c1c;")
        else:
            self.result.setText(f"{body}\n{i18n.t('firmware.file_no_expected')}")
            self.result.setStyleSheet("color: #59616f;")
        self.result.setVisible(True)
