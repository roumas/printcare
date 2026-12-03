# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Device detection page.

Lists printers found on the USB bus and, on request, on the local network.
Selecting a device connects to it, identifies it and matches it against the
known manifests.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.discovery import DiscoveredDevice, discover_network, discover_usb
from prnreset.core.driver import get_driver
from prnreset.core.manifest import ManifestError
from prnreset.core.session import PrinterSession, build_transport

__all__ = ["DetectPage"]

COL_KIND = 0
COL_DESCRIPTION = 1
COL_MANUFACTURER = 2
COL_MATCH = 3
COL_KEY = 4


class DetectPage(QWidget):
    """Find and select a printer."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        self.devices: list[DiscoveredDevice] = []
        self.sessions: dict[str, PrinterSession] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        title = QLabel(i18n.t("detect.title"))
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        subtitle = QLabel(i18n.t("detect.subtitle"))
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        toolbar = QHBoxLayout()
        self.usb_button = QPushButton(i18n.t("detect.scan_usb"))
        self.usb_button.clicked.connect(self.scan_usb)
        toolbar.addWidget(self.usb_button)

        toolbar.addWidget(QLabel(i18n.t("detect.network_label")))
        self.network_input = QLineEdit()
        self.network_input.setPlaceholderText(i18n.t("detect.network_placeholder"))
        toolbar.addWidget(self.network_input, 1)

        self.network_button = QPushButton(i18n.t("detect.scan_network"))
        self.network_button.clicked.connect(self.scan_network)
        toolbar.addWidget(self.network_button)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [
                i18n.t("detect.column.kind"),
                i18n.t("detect.column.device"),
                i18n.t("detect.column.manufacturer"),
                i18n.t("detect.column.match"),
                i18n.t("detect.column.key"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_DESCRIPTION, QHeaderView.Stretch)
        for column in (COL_KIND, COL_MANUFACTURER, COL_MATCH, COL_KEY):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        layout.addWidget(self.table, 1)

        self.status = QLabel("")
        self.status.setObjectName("pageStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.connect_button = QPushButton(i18n.t("detect.connect"))
        self.connect_button.setEnabled(False)
        self.connect_button.clicked.connect(self.connect_selected)
        layout.addWidget(self.connect_button)

        self.table.itemSelectionChanged.connect(self._on_selection)

    # ------------------------------------------------------------- scanning

    def refresh(self) -> None:
        """Called when the page becomes visible."""
        if not self.devices:
            self.scan_usb()

    def scan_usb(self) -> None:
        self.status.setText(i18n.t("detect.scanning_usb"))
        self.devices = discover_usb()
        self._populate()

    def scan_network(self) -> None:
        raw = self.network_input.text().strip()
        if not raw:
            self.status.setText(i18n.t("detect.network_required"))
            return
        hosts = [part.strip() for part in raw.replace(";", ",").split(",") if part.strip()]
        self.status.setText(i18n.t("detect.scanning_network", count=len(hosts)))
        found = discover_network(hosts)
        self.devices.extend(found)
        self._populate()
        self.status.setText(i18n.t("detect.network_done", found=len(found)))

    def _populate(self) -> None:
        self.table.setRowCount(0)
        for device in self.devices:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, COL_KIND, QTableWidgetItem(device.kind.upper()))
            self.table.setItem(row, COL_DESCRIPTION, QTableWidgetItem(device.description))
            self.table.setItem(row, COL_MANUFACTURER, QTableWidgetItem(device.manufacturer))
            self.table.setItem(row, COL_MATCH, QTableWidgetItem("-"))
            self.table.setItem(row, COL_KEY, QTableWidgetItem(device.device_key))
        self.connect_button.setEnabled(bool(self.devices))
        if not self.devices:
            self.status.setText(i18n.t("detect.no_devices"))

    def _on_selection(self) -> None:
        self.connect_button.setEnabled(self.table.currentRow() >= 0)

    # ------------------------------------------------------------ connecting

    def connect_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self.devices):
            return
        device = self.devices[row]

        self.status.setText(i18n.t("detect.connecting", device=device.description))
        self.connect_button.setEnabled(False)

        try:
            session = self._build_session(device)
            detection = session.connect()
        except ManifestError as exc:
            self.status.setText(str(exc))
            self.connect_button.setEnabled(True)
            return
        except Exception as exc:
            self.status.setText(i18n.t("detect.connect_failed", error=str(exc)))
            self.connect_button.setEnabled(True)
            return

        self.sessions[device.device_key] = session
        self.main_window.current_session = session
        self.main_window.current_device_key = device.device_key

        if detection.matched:
            self.status.setText(
                i18n.t(
                    "detect.connected",
                    device=detection.describe(),
                    model=detection.manifest_id,
                )
            )
            self.table.setItem(row, COL_MATCH, QTableWidgetItem(detection.manifest_id))
        else:
            self.status.setText(i18n.t("detect.connected_unmatched", device=detection.describe()))
            self.table.setItem(row, COL_MATCH, QTableWidgetItem(i18n.t("detect.no_match")))

        self.main_window.procedure_page.set_session(session)
        self.main_window.read_page.set_session(session)
        self.main_window._update_safety_banner()
        self.connect_button.setEnabled(True)

    def _build_session(self, device: DiscoveredDevice) -> PrinterSession:
        """Pick the best manifest for a device and build a session."""
        manifest = self._match_manifest(device)
        if manifest is None:
            raise ManifestError(i18n.t("detect.no_manifest"))

        driver = get_driver(manifest)
        transport = build_transport(device, manifest)
        return PrinterSession(
            device=device,
            manifest=manifest,
            driver=driver,
            transport=transport,
            policy=self.main_window.policy,
        )

    def _match_manifest(self, device: DiscoveredDevice):
        """Find the manifest that best describes a discovered device.

        Matching order:
        1. exact USB VID/PID match against a manifest,
        2. device identity string (from PJL) scored against every manifest,
        3. manufacturer + product string heuristics.
        """
        registry = self.main_window.registry

        # 1. USB identity
        if device.kind == "usb" and device.identifier:
            vid_text, _, pid_text = device.identifier.partition(":")
            for manifest in registry.all():
                if manifest.usb is None:
                    continue
                if manifest.usb.vid.lower() != vid_text.lower():
                    continue
                if manifest.usb.pids and pid_text and pid_text.lower() not in manifest.usb.pids:
                    continue
                if not manifest.usb.pids and pid_text:
                    # No PID list: accept on VID alone but prefer an exact PID match.
                    exact = any(
                        m.usb is not None
                        and m.usb.vid.lower() == vid_text.lower()
                        and pid_text.lower() in m.usb.pids
                        for m in registry.all()
                    )
                    if exact:
                        continue
                return manifest

        # 2. PJL identity
        if device.identity:
            best = None
            best_score = 0.0
            for manifest in registry.all():
                driver = get_driver(manifest)
                score = driver.match_identity(device.identity)
                if score > best_score:
                    best, best_score = manifest, score
            if best is not None and best_score >= 0.75:
                return best

        # 3. Manufacturer heuristics
        manufacturer = (device.manufacturer or "").strip().lower()
        product = (device.product or "").strip().lower()
        if manufacturer:
            candidates = [
                m
                for m in registry.all()
                if m.brand.lower() == manufacturer
                or manufacturer in m.brand.lower()
                or manufacturer in m.display_name.lower()
            ]
            if candidates:
                for manifest in candidates:
                    model = manifest.model.lower().replace(" ", "")
                    if model and model in product.replace(" ", ""):
                        return manifest
                return candidates[0]

        return None
