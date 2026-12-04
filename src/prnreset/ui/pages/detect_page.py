# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Device detection page.

Lists printers found on the USB bus and on the local network. The local
network is searched on its own, when the page is first shown: a printer
that is plugged into the wall is reachable without the user having to
know its address. Selecting a device connects to it, identifies it and
matches it against the known manifests.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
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
from prnreset.core.discovery import (
    DiscoveredDevice,
    discover_http,
    discover_network,
    discover_snmp,
    discover_usb,
    discover_usbprint,
    local_subnets,
)
from prnreset.core.driver import get_driver
from prnreset.core.epson_db import database
from prnreset.core.epson_manifest import manifest_from_profile
from prnreset.core.manifest import ManifestError, normalize
from prnreset.core.models import PrinterManifest
from prnreset.core.session import PrinterSession, build_transport
from prnreset.ui.widgets.pulse_button import PulseButton

__all__ = ["DetectPage"]

COL_KIND = 0
COL_DESCRIPTION = 1
COL_MANUFACTURER = 2
COL_MATCH = 3
COL_KEY = 4

PROTOCOL_TCP = "tcp"
PROTOCOL_SNMP = "snmp"
PROTOCOL_HTTP = "http"
PROTOCOL_ALL = "all"

#: The network lanes, and the function that probes them.
_LANES = {
    PROTOCOL_TCP: discover_network,
    PROTOCOL_SNMP: discover_snmp,
    PROTOCOL_HTTP: discover_http,
}

#: How long a lane waits for an answer.
#:
#: A printer on the local network answers in milliseconds, so a short
#: timeout is enough — and it is multiplied by every host that does
#: not answer at all. SNMP gets the shortest one: it tries v2c and
#: then v1, so a silent host costs two timeouts.
_LANE_TIMEOUTS = {
    PROTOCOL_TCP: 1.5,
    PROTOCOL_SNMP: 1.0,
    PROTOCOL_HTTP: 2.0,
}

#: Device kinds that speak the Epson vendor protocol.
EPSON_KINDS = ("usbprint", "epson-usb", "snmp", "epson-snmp")


class _NetworkScanWorker(QThread):
    """Probes a network range without blocking the interface.

    A subnet scan takes tens of seconds — a closed port waits for the
    timeout, and there are 254 of them — so it runs here and reports
    what it finds as it goes. The lanes are probed in parallel: the
    slowest one sets the duration, not the sum of them.
    """

    #: Emitted with the devices of one lane, as soon as that lane ends.
    lane_found = Signal(list)

    #: Emitted when every lane is done, with the total count.
    scan_finished = Signal(int)

    def __init__(self, hosts: list[str], lanes: tuple[str, ...], parent=None) -> None:
        super().__init__(parent)
        self._hosts = hosts
        self._lanes = lanes
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        """Ask the scan to stop; the results found so far are kept."""
        self._cancelled.set()

    def run(self) -> None:
        total = 0
        if len(self._lanes) == 1:
            total = self._run_one(self._lanes[0])
        else:
            with ThreadPoolExecutor(max_workers=len(self._lanes)) as pool:
                futures = {pool.submit(self._run_one, lane): lane for lane in self._lanes}
                for future in as_completed(futures):
                    try:
                        total += future.result()
                    except Exception:
                        continue
        self.scan_finished.emit(total)

    def _run_one(self, lane: str) -> int:
        probe = _LANES.get(lane)
        if probe is None:
            return 0
        try:
            found = probe(
                self._hosts,
                timeout=_LANE_TIMEOUTS.get(lane, 1.5),
                cancel=self._cancelled.is_set,
            )
        except Exception:
            return 0
        if self._cancelled.is_set():
            return 0
        self.lane_found.emit(found)
        return len(found)


class DetectPage(QWidget):
    """Find and select a printer."""

    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        self.devices: list[DiscoveredDevice] = []
        self.sessions: dict[str, PrinterSession] = {}
        self._matches: dict[str, str] = {}
        self._worker: _NetworkScanWorker | None = None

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

        self.usbprint_button = QPushButton(i18n.t("detect.scan_usbprint"))
        self.usbprint_button.clicked.connect(self.scan_usbprint)
        toolbar.addWidget(self.usbprint_button)

        toolbar.addWidget(QLabel(i18n.t("detect.network_label")))
        self.network_input = QLineEdit()
        self.network_input.setPlaceholderText(i18n.t("detect.network_placeholder"))
        toolbar.addWidget(self.network_input, 1)

        self.protocol_combo = QComboBox()
        self.protocol_combo.addItem(i18n.t("detect.protocol_all"), PROTOCOL_ALL)
        self.protocol_combo.addItem(i18n.t("detect.protocol_tcp"), PROTOCOL_TCP)
        self.protocol_combo.addItem(i18n.t("detect.protocol_snmp"), PROTOCOL_SNMP)
        self.protocol_combo.addItem(i18n.t("detect.protocol_http"), PROTOCOL_HTTP)
        toolbar.addWidget(self.protocol_combo)

        self.network_button = QPushButton(i18n.t("detect.scan_network"))
        self.network_button.clicked.connect(self.scan_network)
        toolbar.addWidget(self.network_button)

        self.stop_button = QPushButton(i18n.t("detect.scan_stop"))
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_scan)
        toolbar.addWidget(self.stop_button)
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

        # The next thing to click once a printer is selected: it pulses.
        self.connect_button = PulseButton(i18n.t("detect.connect"))
        self.connect_button.setObjectName("primaryButton")
        self.connect_button.setEnabled(False)
        self.connect_button.clicked.connect(self.connect_selected)
        layout.addWidget(self.connect_button)

        self.table.itemSelectionChanged.connect(self._on_selection)

    # ------------------------------------------------------------- scanning

    def refresh(self) -> None:
        """Called when the page becomes visible.

        The USB bus is listed once; the network is not probed again
        every time the page is shown — that would be a subnet scan for
        nothing.
        """
        if not self.devices:
            self.scan_usb()

    def scan_all(self) -> None:
        """Everything: the USB bus and the local network."""
        self.scan_usb()
        self.scan_local_network()

    def scan_usb(self) -> None:
        self.status.setText(i18n.t("detect.scanning_usb"))
        found = discover_usb()
        # The network devices are kept: the scan of the local network
        # may still be running, or may have found something already.
        self.devices = [d for d in self.devices if d.kind != "usb"] + found
        self._populate()

    def scan_usbprint(self) -> None:
        """List the Windows USB printer interfaces.

        These carry the Epson vendor protocol and need no driver
        replacement, which is why they are worth scanning on their own.
        """
        self.status.setText(i18n.t("detect.scanning_usbprint"))
        found = discover_usbprint()
        known = {device.device_key for device in self.devices}
        self.devices.extend(d for d in found if d.device_key not in known)
        self._populate()

    def scan_local_network(self) -> None:
        """Search the networks this machine is attached to.

        This runs on its own, when the page is first shown: a printer
        that is plugged into the wall is reachable without the user
        having to know its address. The scan is bounded to the local
        networks and it is reported, never silent.
        """
        subnets = local_subnets()
        if not subnets:
            self.status.setText(i18n.t("detect.no_local_network"))
            return
        self.network_input.setText(", ".join(subnets))
        # The beginning of the address is the interesting part.
        self.network_input.setCursorPosition(0)
        self.status.setText(i18n.t("detect.auto_scanning", count=len(subnets)))
        self._start_scan(subnets, lanes=(PROTOCOL_TCP, PROTOCOL_SNMP, PROTOCOL_HTTP))

    def scan_network(self) -> None:
        """Search the range the user typed in."""
        raw = self.network_input.text().strip()
        if not raw:
            self.status.setText(i18n.t("detect.network_required"))
            return
        hosts = [part.strip() for part in raw.replace(";", ",").split(",") if part.strip()]

        lane = self.protocol_combo.currentData()
        lanes = (PROTOCOL_TCP, PROTOCOL_SNMP, PROTOCOL_HTTP) if lane == PROTOCOL_ALL else (lane,)
        self.status.setText(i18n.t("detect.scanning_network", count=len(hosts)))
        self._start_scan(hosts, lanes=lanes)

    def stop_scan(self) -> None:
        """Stop the running scan; the devices already found are kept."""
        worker = self._worker
        if worker is not None:
            worker.cancel()
        self.status.setText(i18n.t("detect.scan_stopped"))

    def _start_scan(self, hosts: list[str], lanes: tuple[str, ...]) -> None:
        """Run the scan in a worker thread and fill the table as it goes."""
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(2000)

        worker = _NetworkScanWorker(hosts, lanes, parent=self)
        worker.lane_found.connect(self._on_lane_found)
        worker.scan_finished.connect(self._on_scan_finished)
        self._worker = worker
        self.stop_button.setEnabled(True)
        self.network_button.setEnabled(False)
        worker.start()

    def _on_lane_found(self, found: list) -> None:
        """Receive the devices of one lane. Runs in the interface thread."""
        known = {device.device_key for device in self.devices}
        self.devices.extend(device for device in found if device.device_key not in known)
        self._populate()

    def _on_scan_finished(self, total: int) -> None:
        self.stop_button.setEnabled(False)
        self.network_button.setEnabled(True)
        self.status.setText(i18n.t("detect.scan_finished", found=total))

    def _populate(self) -> None:
        self.table.setRowCount(0)
        for device in self.devices:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, COL_KIND, QTableWidgetItem(device.kind.upper()))
            self.table.setItem(row, COL_DESCRIPTION, QTableWidgetItem(device.description))
            self.table.setItem(row, COL_MANUFACTURER, QTableWidgetItem(device.manufacturer))
            self.table.setItem(row, COL_MATCH, QTableWidgetItem(self._display_match(device)))
            self.table.setItem(row, COL_KEY, QTableWidgetItem(device.device_key))
        self.connect_button.setEnabled(bool(self.devices))
        if not self.devices and not self._scanning():
            self.status.setText(i18n.t("detect.no_devices"))

    def _display_match(self, device: DiscoveredDevice) -> str:
        """The model the device is recognised as, before connecting.

        The manifest is looked up without opening the channel: most
        printers say what they are on the network already. The Epson
        channels are the exception — there, the model is only known
        once the connection is open.
        """
        cached = self._matches.get(device.device_key)
        if cached is not None:
            return cached

        text = i18n.t("detect.no_match")
        manifest = self._match_manifest(device)
        if manifest is not None:
            if manifest.id == "epson.generic":
                text = device.description or text
            else:
                text = manifest.display_name
        self._matches[device.device_key] = text
        return text

    def _scanning(self) -> bool:
        worker = self._worker
        return worker is not None and worker.isRunning()

    def _on_selection(self) -> None:
        self.connect_button.setEnabled(self.table.currentRow() >= 0)

    # ------------------------------------------------------------ connecting

    def connect_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self.devices):
            return
        device = self.devices[row]

        # Arming is scoped to one printer: connecting to another one must
        # drop the live mode instead of leaving it armed for a machine that
        # is no longer selected.
        policy = self.main_window.policy
        if not policy.dry_run and not policy.is_armed_for(device.device_key):
            policy.disarm()

        self.status.setText(i18n.t("detect.connecting", device=device.description))
        self.connect_button.setEnabled(False)
        self.connect_button.busy(i18n.t("detect.connecting_short"))
        QApplication.processEvents()  # show it before the connection blocks

        try:
            session = self._build_session(device)
            session.connect()
        except ManifestError as exc:
            self.connect_button.done()
            self.status.setText(str(exc))
            self.connect_button.setEnabled(True)
            return
        except Exception as exc:
            self.connect_button.done()
            self.status.setText(i18n.t("detect.connect_failed", error=str(exc)))
            self.connect_button.setEnabled(True)
            return
        self.connect_button.done()

        # The model of an Epson printer is often only readable once the
        # channel is open (IEEE 1284 identification over USB, model-name
        # OID over SNMP). The manifest is therefore rebound now.
        rebound = self._rebind_manifest(session, device)
        if rebound:
            # The placeholder channel had no serial yet; now that the real
            # driver is in place, keep the journal identity complete.
            session.serial = session.read_serial()
        detection = session.detection

        self.sessions[device.device_key] = session

        if detection is not None and detection.matched:
            self.table.setItem(row, COL_MATCH, QTableWidgetItem(session.manifest.display_name))
            if rebound:
                self.status.setText(
                    i18n.t("detect.model_from_database", model=session.manifest.display_name)
                )
            else:
                self.status.setText(
                    i18n.t(
                        "detect.connected",
                        device=detection.describe(),
                        model=session.manifest.display_name,
                    )
                )
        else:
            self.status.setText(i18n.t("detect.connected_unmatched", device=device.description))
            self.table.setItem(row, COL_MATCH, QTableWidgetItem(i18n.t("detect.no_match")))

        # Every page now works on this printer; the others stay connected
        # and can be brought back from the fleet page.
        self.main_window.activate_session(session)
        self.connect_button.setEnabled(True)

    def _rebind_manifest(self, session: PrinterSession, device: DiscoveredDevice) -> bool:
        """Replace a placeholder manifest by the one of the detected model.

        The transport stays open: only the manifest and the driver are
        replaced, because the channel is what tells us the model.
        """
        getter = getattr(session.transport, "model_name", None)
        if not callable(getter):
            return False
        try:
            model = str(getter()).strip()
        except Exception:
            return False
        if not model:
            return False

        manifest = self._resolve_model_manifest(model)
        if manifest is None or manifest.id == session.manifest.id:
            return False

        session.manifest = manifest
        session.driver = get_driver(manifest)
        session.bind_target()
        session.detection = session.driver.detect(session.transport)
        return True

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
            journal=self.main_window.journal,
        )

    def _match_manifest(self, device: DiscoveredDevice) -> PrinterManifest | None:
        """Find the manifest that best describes a discovered device.

        Matching order:
        1. exact USB VID/PID match against a manifest,
        2. device identity string (from PJL) scored against every manifest,
        3. the model the printer reports, resolved against the hand-written
           manifests first and against the Epson maintenance database
           afterwards,
        4. manufacturer + product string heuristics,
        5. the Epson placeholder manifest, for a vendor channel whose model
           is not known until the connection is open.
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

        # 3. The model the printer reports
        model = self._reported_model(device)
        if model:
            manifest = self._resolve_model_manifest(model)
            if manifest is not None:
                return manifest

        # 4. Manufacturer heuristics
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

        # 5. Placeholder for the Epson channels
        if device.kind in EPSON_KINDS:
            return registry.get("epson.generic")

        return None

    def _reported_model(self, device: DiscoveredDevice) -> str:
        """Return the model name the printer advertises, if any."""
        for candidate in (device.identity.get("MDL"), device.identity.get("MODEL"), device.product):
            name = (candidate or "").strip()
            if name:
                return name
        return ""

    def _resolve_model_manifest(self, model_name: str) -> PrinterManifest | None:
        """Resolve a model name to the most accurate manifest available.

        The hand-written manifests win, but only when they describe the
        *same* model: a loose match on a fragment of the name would be a
        recipe for the wrong printer, and a wrong recipe writes the wrong
        bytes.

        When the model is only known by the maintenance database, a
        manifest is generated from its profile, so that the 1 200-odd
        models of the database are usable straight away.
        """
        name = model_name.strip()
        if not name:
            return None

        registry = self.main_window.registry
        profile = database().resolve(name)
        if profile is not None:
            wanted = normalize(profile.name)
            for manifest in registry.all():
                if manifest.brand.lower() != "epson":
                    continue
                if normalize(manifest.model) == wanted:
                    return manifest
            return manifest_from_profile(profile)

        return registry.resolve(name)
