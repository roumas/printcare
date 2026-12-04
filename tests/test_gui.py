# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Smoke tests for the GUI.

These run offscreen and need no display. They catch the class of bugs that
only appear when the widgets are actually instantiated (wrong argument types,
missing attributes, broken layout code).
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6", reason="the GUI extra is not installed")

from PySide6.QtWidgets import QApplication

from prnreset.core import i18n
from prnreset.ui.main_window import MainWindow
from prnreset.ui.widgets.step_card import StepCard


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is not None:
        return existing
    return QApplication([])


@pytest.fixture
def window(app):
    win = MainWindow()
    yield win
    win.close()


@pytest.fixture(autouse=True)
def no_real_scan(monkeypatch):
    """The tests must not touch the network.

    The window starts a scan of the local network on its own; it is
    neutralised here, and the scan is tested apart.
    """
    from prnreset.ui.pages.detect_page import DetectPage

    monkeypatch.setattr(DetectPage, "scan_all", lambda self: None)


def test_window_builds(window) -> None:
    from prnreset.ui.main_window import PAGE_KEYS

    assert window.stack.count() == len(PAGE_KEYS) == 14


def test_the_window_opens_on_the_welcome_page(window) -> None:
    assert window.current_page_key() == "welcome"
    assert not window.home_button.isEnabled()
    window.welcome_page.start_button.click()
    assert window.current_page_key() == "detect"


def test_every_page_loads(window) -> None:
    for index in range(window.stack.count()):
        window.set_page(index)
        assert window.stack.currentIndex() == index


def test_the_warnings_page_lists_its_cards(window) -> None:
    from prnreset.ui.pages.warnings_page import WARNINGS

    for key, _tone in WARNINGS:
        assert i18n.t(f"{key}.title") != f"{key}.title"
        assert i18n.t(f"{key}.body") != f"{key}.body"
    assert len(WARNINGS) >= 6


def test_the_home_button_is_only_active_away_from_home(window) -> None:
    window.set_page_by_key("welcome")
    assert not window.home_button.isEnabled()
    window.set_page_by_key("procedure")
    assert window.home_button.isEnabled()
    window.home_button.click()
    assert window.current_page_key() == "welcome"


def test_the_read_page_explains_an_empty_session(window) -> None:
    page = window.read_page
    window.set_page_by_key("read")

    assert not page.empty_panel.isHidden()
    assert page.data_host.isHidden()

    page.empty_button.click()
    assert window.current_page_key() == "detect"


def test_the_read_page_shows_the_memory_and_the_proposed_changes(window) -> None:
    from types import SimpleNamespace

    from prnreset.core.driver import CounterReading
    from prnreset.core.plan import CellChange, CounterProposal, MaintenancePlan
    from prnreset.core.safety import SafetyPolicy

    class Session:
        def __init__(self, manifest, plan) -> None:
            self.manifest = manifest
            self.plan = plan
            self.policy = SafetyPolicy()
            self.device = SimpleNamespace(description="Imprimante de test")

        def refresh_counters(self):
            return [
                CounterReading("main_waste", 24.38),
                CounterReading("borderless_waste", 0.07),
            ]

        def maintenance_plan(self):
            return self.plan

    manifest = window.registry.require("epson.et-2750")
    plan = MaintenancePlan(
        model="Epson ET-2750",
        base=0x10,
        payload=bytes([0, 12, 8, 2]),
        changes=(CellChange(0x11, 12, 0, "reset"),),
        counters=(
            CounterProposal("main_waste", "eeprom", 24.38, 0.0, True),
            CounterProposal("borderless_waste", "eeprom", 0.07, 0.0, True),
        ),
        storage_available=True,
    )

    page = window.read_page
    page.set_session(Session(manifest, plan))

    assert page.empty_panel.isHidden()
    assert not page.data_host.isHidden()
    assert page.proposal_table.table.rowCount() == 2
    html = page.memory_view.toHtml().lower()
    assert "fde68a" in html
    assert "0c" in html
    assert page.plan_summary.text() == i18n.t(
        "read.plan.summary",
        counters=2,
        cells=1,
    )


def test_the_memory_view_says_why_a_model_has_no_dump(window) -> None:
    from prnreset.core.plan import MaintenancePlan

    page = window.read_page
    page.memory_view.set_plan(MaintenancePlan(reason="pas de mémoire"))
    assert page.memory_view.toPlainText() == ""


def test_a_model_without_raw_memory_hides_the_dump(window) -> None:
    from types import SimpleNamespace

    from prnreset.core.driver import get_driver
    from prnreset.core.plan import MaintenancePlan
    from prnreset.core.safety import SafetyPolicy

    manifest = window.registry.require("lexmark.cx510de")

    class Session:
        def __init__(self) -> None:
            self.manifest = manifest
            self.driver = get_driver(manifest)
            self.policy = SafetyPolicy()
            self.device = SimpleNamespace(description="Lexmark CX510de")

        def refresh_counters(self):
            return []

        def maintenance_plan(self):
            return MaintenancePlan(
                model="Lexmark CX510de",
                reason="driver for 'lexmark' cannot read the raw maintenance storage yet",
            )

    page = window.read_page
    page.set_session(Session())

    assert page.memory_view.isHidden()
    assert "Lexmark" in page.memory_detail.text()
    assert "cannot read" not in page.memory_detail.text()


def test_manifests_are_registered(window) -> None:
    assert len(window.registry.manifests) >= 4
    assert not window.registry.report.errors


def test_procedure_renders_every_model(window) -> None:
    for manifest_id in window.registry.manifests:
        window.procedure_page.select_manifest(manifest_id)
        assert window.procedure_page.steps_layout.count() > 0


def test_procedure_renders_in_a_single_language(window) -> None:
    """A regression guard: the steps once mixed FR and EN in one list."""
    i18n.set_language("fr")
    try:
        window.procedure_page.select_manifest("epson.et-2750")
        for index in range(window.procedure_page.steps_layout.count()):
            widget = window.procedure_page.steps_layout.itemAt(index).widget()
            if not isinstance(widget, StepCard):
                continue
            for row in range(widget.steps.count()):
                text = widget.steps.item(row).text()
                assert "Turn the printer" not in text
                assert "Hold the" not in text
    finally:
        i18n.set_language("en")


def test_models_page_populates(window) -> None:
    window.models_page.refresh()
    assert window.models_page.table.rowCount() == len(window.registry.manifests)


def test_models_page_can_list_the_maintenance_database(window) -> None:
    page = window.models_page
    page.database_checkbox.setChecked(True)

    assert page.table.rowCount() > len(window.registry.manifests)

    ids = [page.table.item(row, 5).text() for row in range(page.table.rowCount())]
    assert len(ids) == len(set(ids)), "a model is listed twice"


def test_models_page_filters_the_database_rows(window) -> None:
    page = window.models_page
    page.database_checkbox.setChecked(True)
    page.filter_input.setText("L3151")
    page._apply_filter("L3151")

    visible = [
        page.table.item(row, 1).text()
        for row in range(page.table.rowCount())
        if not page.table.isRowHidden(row)
    ]
    assert visible
    assert all("L3151" in name for name in visible)


# --------------------------------------------------------------- detection


def test_the_local_network_is_searched_on_its_own(window, monkeypatch) -> None:
    """The network is probed without the user having to ask for it."""
    from prnreset.ui.pages import detect_page as module

    started: list[tuple[list[str], tuple[str, ...]]] = []

    monkeypatch.setattr(module, "local_subnets", lambda: ["192.168.0.0/24"])

    page = window.detect_page
    monkeypatch.setattr(
        page,
        "_start_scan",
        lambda hosts, lanes: started.append((hosts, lanes)),
    )

    page.scan_local_network()

    assert page.network_input.text() == "192.168.0.0/24"
    assert started == [(["192.168.0.0/24"], ("tcp", "snmp", "http"))]


def test_the_scan_reports_what_it_finds(window) -> None:
    from prnreset.core.discovery import DiscoveredDevice
    from prnreset.ui.pages.detect_page import COL_DESCRIPTION

    page = window.detect_page
    device = DiscoveredDevice(
        kind="snmp",
        identifier="192.168.0.40:161",
        description="XP-700 Series",
        manufacturer="EPSON",
    )

    page._on_lane_found([device])
    page._on_lane_found([device])

    assert page.table.rowCount() == 1, "the same device is listed twice"
    assert page.table.item(0, COL_DESCRIPTION).text() == "XP-700 Series"


def test_the_registry_resolves_a_generated_manifest_id(window) -> None:
    manifest = window.registry.resolve_id("epson.l3150")
    assert manifest is not None
    assert manifest.model == "L3150"
    assert manifest.counters


def test_the_registry_resolves_a_canon_series(window) -> None:
    manifest = window.registry.resolve_id("canon.g6000-series")
    assert manifest is not None
    assert manifest.model == "G6000 series"
    assert manifest.service_mode.steps


def test_the_models_page_lists_the_canon_database(window) -> None:
    page = window.models_page
    page.database_checkbox.setChecked(True)

    ids = [page.table.item(row, 5).text() for row in range(page.table.rowCount())]
    assert "canon.g6000-series" in ids
    assert "canon.g7000-series" in ids


def test_the_models_page_shows_the_canon_procedure(window) -> None:
    page = window.models_page
    page.database_checkbox.setChecked(True)
    page.filter_input.setText("G6000")
    page._apply_filter("G6000")

    rows = [row for row in range(page.table.rowCount()) if not page.table.isRowHidden(row)]
    assert rows

    page.table.setCurrentCell(rows[0], 1)
    details = page.details.toPlainText()
    assert "G6000" in details
    assert "5" in details


def test_the_registry_does_not_resolve_an_unknown_manifest_id(window) -> None:
    assert window.registry.resolve_id("epson.does-not-exist") is None


def test_detect_page_resolves_the_model_from_the_database(window) -> None:
    from prnreset.core.discovery import DiscoveredDevice

    device = DiscoveredDevice(
        kind="snmp",
        identifier="192.0.2.10:161",
        description="EPSON L3150 Series",
        manufacturer="EPSON",
        product="EPSON L3150 Series",
    )

    manifest = window.detect_page._match_manifest(device)

    assert manifest is not None
    # Not the ET-2750 manifest: the L3150 has its own read key.
    assert manifest.model == "L3150"
    assert manifest.id == "epson.l3150"


def test_detect_page_falls_back_to_the_placeholder_for_a_usbprint_device(window) -> None:
    from prnreset.core.discovery import DiscoveredDevice

    device = DiscoveredDevice(
        kind="usbprint",
        identifier=r"\\?\USB#ROOT#nonexistent",
        description=r"\\?\USB#ROOT#nonexistent",
    )

    manifest = window.detect_page._match_manifest(device)

    assert manifest is not None
    assert manifest.id == "epson.generic"


def test_detect_page_rebinds_the_manifest_once_the_model_is_known(window) -> None:
    from fakes import FakeEpsonPrinter
    from prnreset.core.discovery import DiscoveredDevice
    from prnreset.core.driver import get_driver
    from prnreset.core.session import PrinterSession

    printer = FakeEpsonPrinter(model="L3150")
    placeholder = window.registry.require("epson.generic")
    session = PrinterSession(
        device=DiscoveredDevice(kind="usbprint", identifier="fake", description="fake"),
        manifest=placeholder,
        driver=get_driver(placeholder),
        transport=printer,
        policy=window.policy,
    )

    changed = window.detect_page._rebind_manifest(session, session.device)

    assert changed is True
    assert session.manifest.id == "epson.l3150"
    assert session.detection is not None
    assert session.detection.matched


def _technician(window, enabled: bool) -> None:
    """Switch the technician mode without saving the preference."""
    window.preferences.technician_mode = enabled
    window._apply_technician_mode()


def test_safety_banner_reflects_the_policy(window) -> None:
    assert window.policy.dry_run is True
    _technician(window, False)
    window.safety_banner.refresh()
    text = window.safety_banner.state_label.text()
    # The wording depends on the active language; check the meaning, not the
    # exact string, so this test does not depend on the i18n state.
    assert text == i18n.t("banner.dry_run")
    # Outside the technician mode, live mode is not even offered.
    assert window.safety_banner.toggle_button.isHidden()


def test_the_banner_cannot_arm_without_a_printer(window) -> None:
    assert window.current_device_key is None
    _technician(window, True)
    window.safety_banner.refresh()

    assert not window.safety_banner.toggle_button.isEnabled()
    window.safety_banner._on_toggle()
    assert window.policy.dry_run is True


def test_the_banner_arms_live_mode_for_the_selected_printer(window, monkeypatch) -> None:
    key = "snmp:192.168.0.40:161"
    window.current_device_key = key
    _technician(window, True)
    assert window.safety_banner.state_label.text() == i18n.t("banner.tech_dry_run")

    # Arming asks for its own confirmation; the dialog is answered yes here.
    monkeypatch.setattr(window, "_confirm_arm", lambda: True)

    assert window.safety_banner.toggle_button.isEnabled()
    window.safety_banner.toggle_button.click()

    assert window.policy.dry_run is False
    assert window.policy.is_armed_for(key)
    assert window.safety_banner.state_label.text() == i18n.t("banner.live", device=key)
    assert window.read_page.plan_hint.text() == i18n.t("read.plan.hint_live")
    assert window.live_page.state_label.text() == i18n.t("live.state_live", device=key)

    # The same button disarms it again.
    window.safety_banner.toggle_button.click()
    assert window.policy.dry_run is True
    assert window.safety_banner.state_label.text() == i18n.t("banner.tech_dry_run")
    assert window.read_page.plan_hint.text() == i18n.t("read.plan.hint_dry")


def test_the_banner_does_not_arm_when_the_confirmation_is_declined(window, monkeypatch) -> None:
    key = "snmp:192.168.0.40:161"
    window.current_device_key = key
    window.safety_banner.refresh()
    monkeypatch.setattr(window, "_confirm_arm", lambda: False)

    window.safety_banner.toggle_button.click()

    assert window.policy.dry_run is True
    assert window.safety_banner.state_label.text() == i18n.t("banner.dry_run")


def test_backup_page_handles_an_empty_directory(window, tmp_path, monkeypatch) -> None:
    from prnreset.core import paths

    monkeypatch.setattr(paths, "backups_dir", lambda: tmp_path)
    monkeypatch.setattr("prnreset.ui.pages.backups_page.backups_dir", lambda: tmp_path)
    window.backups_page.refresh()
    assert window.backups_page.table.rowCount() == 0


# ---------------------------------------------------------- new workflow pages


def test_page_keys_match_the_stack(window) -> None:
    from prnreset.ui.main_window import PAGE_KEYS

    assert len(PAGE_KEYS) == window.stack.count()
    window.set_page_by_key("troubleshoot")
    assert window.stack.currentIndex() == PAGE_KEYS.index("troubleshoot")
    window.set_page_by_key("live")
    assert window.stack.currentIndex() == PAGE_KEYS.index("live")


def test_the_read_page_shows_ink_levels_and_usage(window) -> None:
    from types import SimpleNamespace

    from prnreset.core.driver import get_driver
    from prnreset.core.epson_status import InkLevel
    from prnreset.core.epson_usage import UsageReading
    from prnreset.core.plan import MaintenancePlan
    from prnreset.core.safety import SafetyPolicy

    manifest = window.registry.require("epson.et-2750")

    class Session:
        def __init__(self) -> None:
            self.manifest = manifest
            self.driver = get_driver(manifest)
            self.policy = SafetyPolicy()
            self.device = SimpleNamespace(description="Epson XP-700")

        def refresh_counters(self):
            return []

        def maintenance_plan(self):
            return MaintenancePlan(model="Epson XP-700")

        def ink_levels(self):
            return [
                InkLevel(0x01, 0x00, 84, "black"),
                InkLevel(0x03, 0x00, 7, "cyan"),
            ]

        def usage_readings(self):
            return [UsageReading("print_passes", 57_052, "passes")]

    page = window.read_page
    page.set_session(Session())

    assert not page.ink_host.isHidden()
    assert page.ink_layout.count() == 2
    assert not page.usage_table.isHidden()
    assert page.usage_table.table.rowCount() == 1
    assert page.usage_table.table.item(0, 1).text() == "57\u202f052"


def test_the_troubleshoot_page_explains_a_reported_fault(window) -> None:
    from types import SimpleNamespace

    from prnreset.core.faults import Fault, FaultReport

    fault = Fault(
        key="generic.jam",
        code="40021",
        title={"fr": "Bourrage papier", "en": "Paper jam"},
        cause={"fr": "Une feuille est coincée.", "en": "A sheet is stuck."},
        solutions=({"fr": "Retirez la feuille.", "en": "Remove the sheet."},),
        severity="caution",
        source="PJL",
    )

    class Session:
        device = SimpleNamespace(description="Lexmark CX510de")

        def fault_report(self):
            return FaultReport(
                device="Lexmark CX510de",
                model="CX510de",
                brand="lexmark",
                faults=[fault],
                status_fields={"pjl.code": "40021"},
            )

    page = window.troubleshoot_page
    page.set_session(Session())

    assert page.faults_layout.count() == 1
    assert not page.status_table.isHidden()
    assert page.status_table.rowCount() == 1


def test_the_troubleshoot_page_explains_an_empty_session(window) -> None:
    page = window.troubleshoot_page
    page.set_session(None)

    assert not page.run_button.isEnabled()
    assert page.faults_layout.count() == 1
    assert page.status_table.isHidden()


def test_the_firmware_page_shows_the_installed_version(window) -> None:
    from types import SimpleNamespace

    from prnreset.core.firmware import OFFICIAL_SOURCES, FirmwareInfo

    class Session:
        device = SimpleNamespace(description="Epson XP-700")

        def firmware_info(self):
            return FirmwareInfo(
                brand="epson",
                model="XP-700",
                current="RF11I5",
                source="EPSON-CTRL vi",
                official_url=OFFICIAL_SOURCES["epson"],
            )

    page = window.firmware_page
    page.set_session(Session())

    assert page.version_label.text() == "RF11I5"
    assert "epson.fr" in page.official_link.text()


def test_the_firmware_page_verifies_a_downloaded_file(window, tmp_path) -> None:
    import hashlib

    image = tmp_path / "firmware.bin"
    image.write_bytes(b"firmware image")
    expected = hashlib.sha256(b"firmware image").hexdigest()

    page = window.firmware_page
    page._file_path = str(image)
    page.expected_input.setText(expected)
    page.verify_selected()

    assert not page.result.isHidden()
    assert expected in page.result.text()


def test_the_live_mode_page_follows_the_safety_policy(window) -> None:
    page = window.live_page
    page.refresh()
    assert page.state_label.text() == i18n.t("live.state_dry")

    key = "snmp:192.168.0.40:161"
    window.policy.arm(key)
    page.refresh()
    assert page.state_label.text() == i18n.t("live.state_live", device=key)

    window.policy.disarm()
    page.refresh()
    assert page.state_label.text() == i18n.t("live.state_dry")


# ------------------------------------------------- service-version additions


def test_the_journal_page_lists_machines_and_events(window, tmp_path) -> None:
    from prnreset.core.journal import PrinterJournal

    journal = PrinterJournal(tmp_path / "journal")
    journal.record(
        kind="connect",
        summary="Connexion",
        manifest_id="epson.et-2750",
        model="ET-2750",
        serial="SN123",
        device_key="usb:1",
    )
    journal.record(
        kind="backup",
        summary="Sauvegarde",
        manifest_id="epson.et-2750",
        model="ET-2750",
        serial="SN123",
        device_key="usb:1",
    )
    window.journal = journal

    page = window.journal_page
    page.refresh()

    assert page.machine_list.count() == 1
    assert page.table.rowCount() == 2
    assert "ET-2750" in page.details.text()
    assert page.report_button.isEnabled()


def test_the_journal_page_attaches_a_photo_and_documents(window, tmp_path, monkeypatch) -> None:
    from PySide6.QtGui import QColor, QPixmap
    from PySide6.QtWidgets import QFileDialog

    from prnreset.core.documentation import MachineDocuments
    from prnreset.core.journal import PrinterJournal

    journal = PrinterJournal(tmp_path / "journal")
    journal.record(
        kind="connect",
        summary="Connexion",
        manifest_id="epson.et-2750",
        model="ET-2750",
        serial="SN123",
        device_key="usb:1",
    )
    window.journal = journal

    page = window.journal_page
    page._documents = MachineDocuments(tmp_path / "documents")
    page.refresh()

    photo = tmp_path / "machine.png"
    pixmap = QPixmap(16, 16)
    pixmap.fill(QColor("#2563eb"))
    assert pixmap.save(str(photo), "PNG")

    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(photo), ""),
    )
    page.add_photo()

    assert page._photo_path is not None
    assert page.photo.pixmap() is not None
    assert not page.photo.pixmap().isNull()

    document = tmp_path / "manual.pdf"
    document.write_bytes(b"%PDF-1.4\nmanual")
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(document), ""),
    )
    page.add_document()

    labels = [page.docs_list.item(row).text() for row in range(page.docs_list.count())]
    assert any("manual.pdf" in label for label in labels)
    assert any("ET-2750" in label for label in labels)


def test_the_cartridge_toggle_hides_ink_and_is_persisted(window, monkeypatch) -> None:
    from types import SimpleNamespace

    from prnreset.core.epson_status import InkLevel

    saved: list[bool] = []
    monkeypatch.setattr(
        "prnreset.ui.main_window.save_preferences",
        lambda preferences: saved.append(preferences.ignore_cartridge_detection),
    )

    class Session:
        device = SimpleNamespace(description="Epson XP-700")
        manifest = window.registry.require("epson.et-2750")

        def __init__(self) -> None:
            from prnreset.core.driver import get_driver

            self.driver = get_driver(self.manifest)

        def refresh_counters(self):
            return []

        def maintenance_plan(self):
            from prnreset.core.plan import MaintenancePlan

            return MaintenancePlan(model="Epson XP-700")

        def ink_levels(self):
            return [InkLevel(0x01, 0x00, 84, "black")]

    window.preferences.ignore_cartridge_detection = False
    page = window.read_page
    page.cartridge_check.setChecked(False)
    page.set_session(Session())
    assert not page.ink_host.isHidden()

    page.cartridge_check.setChecked(True)

    assert page.ink_host.isHidden()
    assert window.preferences.ignore_cartridge_detection is True
    assert saved == [True]


def test_the_firmware_page_keeps_direct_flashing_disabled(window) -> None:
    from types import SimpleNamespace

    class Session:
        device = SimpleNamespace(description="Epson XP-700")
        can_flash_firmware = False

        def firmware_info(self):
            from prnreset.core.firmware import FirmwareInfo

            return FirmwareInfo(brand="epson", model="XP-700", current="RF11I5")

    page = window.firmware_page
    page.set_session(Session())

    assert not page.flash_button.isEnabled()
    assert "Aucun pilote" in page.flash_note.text() or "No bundled driver" in page.flash_note.text()


def test_the_backups_page_enables_restore_only_for_a_capable_driver(
    window, tmp_path, monkeypatch
) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr("prnreset.ui.pages.backups_page.backups_dir", lambda: tmp_path)

    class Session:
        device = SimpleNamespace(description="Epson XP-700", device_key="usb:1")
        can_restore = True

    page = window.backups_page
    page.set_session(None)
    assert not page.restore_button.isEnabled()

    page.set_session(Session())
    assert page.restore_button.isEnabled()


def test_the_troubleshoot_page_passes_the_cartridge_preference(window) -> None:
    from types import SimpleNamespace

    from prnreset.core.faults import FaultReport

    seen: list[bool] = []

    class Session:
        device = SimpleNamespace(description="Epson XP-700")

        def fault_report(self, *, ignore_cartridges: bool = False):
            seen.append(ignore_cartridges)
            return FaultReport(device="XP-700", model="XP-700", brand="epson")

    window.preferences.ignore_cartridge_detection = True
    page = window.troubleshoot_page
    page.set_session(Session())

    assert seen and seen[-1] is True


# ---------------------------------------------------- technician mode, fleet


@pytest.fixture
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setenv("PRNRESET_DATA_DIR", str(tmp_path))
    return tmp_path


def test_technician_pages_are_hidden_until_technician_mode(isolated_data, app) -> None:
    from prnreset.ui.main_window import TECHNICIAN_PAGES

    window = MainWindow()
    try:
        window.set_technician_mode(False)
        for key in TECHNICIAN_PAGES:
            assert window.nav.isRowHidden(window._nav_row(key))
        window.set_page_by_key("firmware")
        window.set_technician_mode(False)
        assert window.current_page_key() == "welcome"

        window.set_technician_mode(True)
        for key in TECHNICIAN_PAGES:
            assert not window.nav.isRowHidden(window._nav_row(key))
        assert window.tech_switch.isChecked()
        assert window.tech_action.isChecked()
        assert window.welcome_page.tech_switch.isChecked()
        # Display only: it never arms anything.
        assert window.policy.dry_run
    finally:
        window.close()


def test_every_launch_starts_in_normal_mode(isolated_data, app) -> None:
    from prnreset.core.preferences import load_preferences, save_preferences

    prefs = load_preferences()
    prefs.technician_mode = True
    prefs.developer_mode = True
    save_preferences(prefs)

    window = MainWindow()
    try:
        assert not window.technician_mode
        assert not window.developer_mode
        assert not window.tech_switch.isChecked()
        assert not window.dev_badge.isVisibleTo(window)
        assert window.current_page_key() == "welcome"
    finally:
        window.close()


def test_the_developer_switches_stay_in_step(isolated_data, app) -> None:
    window = MainWindow()
    try:
        window.dev_switch.setChecked(True)
        assert window.developer_mode
        assert window.dev_action.isChecked()
        assert window.welcome_page.dev_switch.isChecked()
        assert window.dev_badge.isVisibleTo(window)

        window.welcome_page.dev_switch.setChecked(False)
        assert not window.developer_mode
        assert not window.dev_switch.isChecked()
        assert not window.dev_action.isChecked()
    finally:
        window.close()


def test_each_mode_has_its_own_colour(window) -> None:
    def state() -> tuple[str, object, object, str]:
        central = window.centralWidget()
        return (
            window.color_mode,
            central.property("technician"),
            central.property("developer"),
            window.safety_banner.state_label.text(),
        )

    assert state() == ("normal", False, False, i18n.t("banner.dry_run"))
    _developer(window, True)
    assert state() == ("developer", False, True, i18n.t("banner.dev_dry_run"))
    assert window.sidebar.property("developer") is True
    # Both on: amber wins, it is the one that warns of risky changes.
    _technician(window, True)
    assert state() == ("technician", True, False, i18n.t("banner.tech_dry_run"))
    _technician(window, False)
    _developer(window, False)
    assert state()[0] == "normal"


def test_the_navigation_headers_cannot_be_selected(window) -> None:
    from PySide6.QtCore import Qt

    headers = [
        window.nav.item(row)
        for row in range(window.nav.count())
        if window.nav.item(row).data(Qt.ItemDataRole.UserRole) is None
    ]
    assert len(headers) == 5
    assert all(not (item.flags() & Qt.ItemFlag.ItemIsSelectable) for item in headers)


def test_every_menu_entry_has_a_translation(window) -> None:
    def walk(menu):
        for action in menu.actions():
            if action.menu() is not None:
                yield action
                yield from walk(action.menu())
            elif not action.isSeparator():
                yield action

    for top in window.menuBar().actions():
        assert "." not in top.text() or " " in top.text()
        for action in walk(top.menu()):
            text = action.text()
            assert text and not text.startswith(("menu.", "nav.", "tech.")), text


def test_the_fleet_page_registers_the_connected_printer(isolated_data, app, monkeypatch) -> None:
    from types import SimpleNamespace

    from prnreset.ui import dialogs

    window = MainWindow()
    try:
        page = window.fleet_page
        assert not page.register_button.isEnabled()

        session = SimpleNamespace(
            device=SimpleNamespace(
                device_key="usb:04b8:1234", description="EPSON ET-2750", serial=""
            ),
            manifest=SimpleNamespace(
                display_name="Epson ET-2750", brand="epson", model="ET-2750", id="epson.et-2750"
            ),
            driver=None,
            serial="X1Y2",
        )
        page.set_session(session)
        assert page.register_button.isEnabled()

        def fake_exec(self):
            self.name_edit.setText("Epson du bureau")
            self.location_edit.setText("Accueil")
            self._accept()
            return True

        monkeypatch.setattr(dialogs.PrinterRecordDialog, "exec", fake_exec)
        page.register_connected()

        printers = window.fleet.printers()
        assert [p.name for p in printers] == ["Epson du bureau"]
        assert printers[0].serial == "X1Y2"
        assert printers[0].device_key == "usb:04b8:1234"
        assert not page.register_button.isEnabled()
        assert page.active_badge.isVisibleTo(page)
        assert window.welcome_figures()["fleet"] == 1
    finally:
        window.close()


def test_the_window_stays_on_the_welcome_page_once_shown(window, app) -> None:
    window.show()
    for _ in range(10):
        app.processEvents()
    assert window.current_page_key() == "welcome"


# --------------------------------------------- history, sessions, documents


def test_back_and_forward_follow_the_pages_visited(window) -> None:
    assert not window.back_button.isEnabled()
    window.set_page_by_key("detect")
    window.set_page_by_key("read")
    window.set_page_by_key("fleet")
    window.go_back()
    assert window.current_page_key() == "read"
    window.go_back()
    assert window.current_page_key() == "detect"
    assert window.forward_button.isEnabled()
    window.go_forward()
    assert window.current_page_key() == "read"
    # A new page clears the forward history, as in a browser.
    window.set_page_by_key("models")
    assert not window.forward_button.isEnabled()
    window.back_button.click()
    assert window.current_page_key() == "read"


def _fake_session(key: str, name: str):
    from types import SimpleNamespace

    from prnreset.core.safety import SafetyPolicy

    return SimpleNamespace(
        device=SimpleNamespace(device_key=key, description=name, serial=""),
        manifest=SimpleNamespace(display_name=name, brand="epson", model=name, id="epson.generic"),
        driver=None,
        serial="",
        policy=SafetyPolicy(),
    )


def test_several_connected_printers_are_listed_and_can_be_activated(
    isolated_data, app, monkeypatch
) -> None:
    window = MainWindow()
    try:
        first = _fake_session("usb:04b8:0001", "Epson A")
        second = _fake_session("tcp:192.168.0.9:9100", "Epson B")
        window.detect_page.sessions.update(
            {first.device.device_key: first, second.device.device_key: second}
        )
        window.fleet.register("Epson A atelier", device_key=first.device.device_key, brand="epson")

        activated = []
        monkeypatch.setattr(window, "activate_session", lambda s: activated.append(s))
        page = window.fleet_page
        page.refresh()

        entries = [page.list.item(row).data(0x0100) for row in range(page.list.count())]
        assert any(e.startswith("fleet\t") for e in entries)
        assert "device\ttcp:192.168.0.9:9100" in entries

        page._select(("device", "tcp:192.168.0.9:9100"))
        assert page.register_button.isEnabled()
        assert page.activate_button.isEnabled()
        page.activate_selected()
        assert activated == [second]
    finally:
        window.close()


def test_switching_printer_disarms_live_mode(isolated_data, app) -> None:
    window = MainWindow()
    try:
        first = _fake_session("usb:04b8:0001", "Epson A")
        window.policy.arm("usb:04b8:0001")
        other = _fake_session("usb:04b8:0002", "Epson B")
        for page in (
            "procedure_page",
            "read_page",
            "troubleshoot_page",
            "firmware_page",
            "backups_page",
        ):
            getattr(window, page).set_session = lambda _s: None
        window.activate_session(other)
        assert window.policy.dry_run
        assert window.current_device_key == "usb:04b8:0002"
        del first
    finally:
        window.close()


def test_the_technical_sheet_is_written_as_a_pdf(isolated_data, app) -> None:
    window = MainWindow()
    try:
        printer = window.fleet.register(
            "Epson du bureau", brand="epson", model="ET-2750", manifest_id="epson.et-2750"
        )
        page = window.fleet_page
        page.refresh()
        page._select(("fleet", printer.slug))
        target = page.generate_sheet(open_after=False)
        assert target is not None and target.is_file()
        assert target.read_bytes()[:5] == b"%PDF-"
        assert target.stat().st_size > 2000
        assert target in window.fleet.documents(printer.slug)
    finally:
        window.close()


def test_the_photo_search_window_offers_commons_photos(app) -> None:
    import json

    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage

    from prnreset.ui.dialogs import PhotoSearchDialog

    image = QImage(64, 48, QImage.Format.Format_RGB32)
    image.fill(QColor("#336699"))
    raw = QByteArray()
    buffer = QBuffer(raw)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    png = bytes(raw.data())
    answer = {
        "query": {
            "pages": {
                "1": {
                    "index": 1,
                    "title": "File:Epson ET-2550 printer.jpg",
                    "imageinfo": [
                        {
                            "mime": "image/png",
                            "thumburl": "https://upload.example/1.png",
                            "descriptionurl": "https://commons.wikimedia.org/wiki/File:1",
                            "extmetadata": {
                                "Artist": {"value": "Jane"},
                                "LicenseShortName": {"value": "CC0"},
                            },
                        }
                    ],
                }
            }
        }
    }

    def fetch(url: str) -> bytes:
        return png if url.startswith("https://upload.example/") else json.dumps(answer).encode()

    dialog = PhotoSearchDialog(None, "epson", "ET-2750", fetch=fetch, threaded=False)
    dialog.search()

    assert dialog.results.count() == 1
    assert dialog.use_button.isEnabled()
    assert "CC0" in dialog.credit.text()
    dialog._accept()
    assert dialog.chosen is not None
    assert dialog.image_data == png
    assert dialog.chosen.suffix == ".png"


def test_the_maintenance_page_walks_through_a_guide(window) -> None:
    window.set_page_by_key("maintenance")
    page = window.maintenance_page
    assert window.current_page_key() == "maintenance"
    assert page.list.count() >= 8

    assert page.show_guide("head_cleaning")
    assert page.animation.kind == "nozzle_check"  # step 1: check first
    assert not page.prev_button.isEnabled()
    page.next_step()
    assert page.animation.kind == "head_cleaning"
    assert "2" in page.step_counter.text()
    while page.next_button.isEnabled():
        page.next_step()
    page.next_step()  # past the end: stays on the last step
    assert page.prev_button.isEnabled()
    assert not page.warnings.isHidden()

    page.filter.setCurrentIndex(page.filter.findData("laser"))
    from prnreset.ui.pages.maintenance_page import ROLE_GUIDE

    ids = [page.list.item(i).data(ROLE_GUIDE).id for i in range(page.list.count())]
    assert "toner_drum" in ids and "head_cleaning" not in ids
    assert page.show_guide("head_cleaning")  # switches back to all printers
    assert page.filter.currentData() is None


def test_every_guide_animation_paints(app) -> None:
    from PySide6.QtGui import QImage

    from prnreset.ui.widgets.guide_anim import ANIMATIONS, GuideAnimation

    widget = GuideAnimation()
    widget.resize(400, 220)
    for kind in ANIMATIONS:
        widget.set_kind(kind)
        for moment in (0.3, 1.7, 3.1, 4.6, 6.4, 7.9):
            widget.frozen_time = moment
            image = QImage(400, 220, QImage.Format.Format_ARGB32)
            widget.render(image)


def test_the_printcare_logo_is_drawn_everywhere(window, app, tmp_path) -> None:
    from prnreset.ui.logo import logo_image, save_logo

    image = logo_image(64)
    assert image.pixelColor(32, 32).alpha() == 255  # the tile is opaque
    assert image.pixelColor(0, 0).alpha() < 255  # with rounded corners
    assert not window.brand_logo.pixmap().isNull()
    assert window.windowTitle().startswith("PrintCare")
    assert save_logo(tmp_path / "logo.png", 128).stat().st_size > 0


def test_leaving_the_technician_mode_disarms_and_untints(window, monkeypatch) -> None:
    key = "snmp:192.168.0.40:161"
    window.current_device_key = key
    _technician(window, True)
    assert window.sidebar.property("technician") is True
    assert not window.tech_badge.isHidden()
    monkeypatch.setattr(window, "_confirm_arm", lambda: True)
    window.safety_banner.toggle_button.click()
    assert window.policy.is_armed_for(key)

    _technician(window, False)

    assert window.policy.dry_run is True
    assert window.sidebar.property("technician") is False
    assert window.tech_badge.isHidden()
    assert window.safety_banner.state_label.text() == i18n.t("banner.dry_run")


def test_the_connect_button_pulses_when_a_printer_can_be_connected(window) -> None:
    window.set_page_by_key("detect")
    window.show()
    button = window.detect_page.connect_button
    button.setEnabled(False)
    assert not button.pulsing
    button.setEnabled(True)
    assert button.pulsing
    button.busy("Connexion")
    assert button.text().startswith("Connexion")
    button.done()
    assert button.text() == i18n.t("detect.connect")


def test_the_model_figure_is_explained(window) -> None:
    figures = window.welcome_figures()
    assert figures["models"] == figures["epson"] + figures["others"]
    window.welcome_page.refresh()
    assert str(figures["others"]) in window.welcome_page.stats_host.toolTip()


def _developer(window, enabled: bool) -> None:
    """Switch the developer mode without saving the preference."""
    window.preferences.developer_mode = enabled
    window._apply_developer_mode()


def _nav_row_hidden(window, key: str) -> bool:
    from prnreset.ui.main_window import ROLE_KEY

    for row in range(window.nav.count()):
        if window.nav.item(row).data(ROLE_KEY) == key:
            return window.nav.isRowHidden(row)
    raise AssertionError(key)


def test_the_developer_page_is_shown_only_in_developer_mode(window) -> None:
    _developer(window, False)
    assert _nav_row_hidden(window, "developer")
    assert window.dev_badge.isHidden()
    _technician(window, True)  # the technician mode does not reveal it
    assert _nav_row_hidden(window, "developer")

    _developer(window, True)
    assert not _nav_row_hidden(window, "developer")
    assert not window.dev_badge.isHidden()
    assert window.policy.dry_run is True  # no right to write comes with it

    window.set_page_by_key("developer")
    _developer(window, False)
    assert window.current_page_key() == "welcome"
    _technician(window, False)


def test_the_simulated_printer_connects_from_the_developer_page(
    window, tmp_path, monkeypatch
) -> None:
    from prnreset.core.simulator import reset_simulated_memory

    monkeypatch.setenv("PRNRESET_DATA_DIR", str(tmp_path))
    reset_simulated_memory()
    _developer(window, True)
    window.developer_page.add_simulated_printer()
    assert window.current_page_key() == "detect"
    detect = window.detect_page
    assert detect.devices[0].kind == "simulator"

    detect.table.selectRow(0)
    detect.connect_selected()

    assert window.current_device_key == "simulator:ET-2750"
    window.developer_page.refresh_traffic()
    assert "« || »" in window.developer_page.traffic_view.toPlainText()
    assert "simulator:ET-2750" in window.developer_page.active_label.text()
    _developer(window, False)
    reset_simulated_memory()


def test_a_fault_leads_to_its_fix_and_its_backup(window, tmp_path, monkeypatch) -> None:
    from prnreset.core.backup import Backup
    from prnreset.core.paths import backups_dir
    from prnreset.core.simulator import reset_simulated_memory, simulated_device
    from prnreset.ui.pages.backups_page import COL_FAULTS

    monkeypatch.setenv("PRNRESET_DATA_DIR", str(tmp_path))
    reset_simulated_memory()
    detect = window.detect_page
    detect.devices = [simulated_device()]
    detect._populate()
    detect.table.selectRow(0)
    detect.connect_selected()
    page = window.troubleshoot_page
    assert page.backup_button.isEnabled()
    assert page.lookup_brand.currentData() == "epson"

    # The code search, with its actions; the technician note only in that mode.
    page.lookup_brand.setCurrentIndex(page.lookup_brand.findData("canon"))
    page.lookup_input.setText("5B00")
    page.lookup()
    card = page.lookup_layout.itemAt(0).widget()
    assert len(card.action_buttons) == 3
    assert card.technician_label is None
    _technician(window, True)
    page.redraw()
    card = page.lookup_layout.itemAt(0).widget()
    assert card.technician_label is not None
    _technician(window, False)

    # The guide button opens the guide.
    card.action_buttons[1].click()
    assert window.current_page_key() == "maintenance"
    assert window.maintenance_page._guide.id == "waste_pads"

    # A backup from the diagnostic keeps the state of the printer.
    page.save_backup()
    (path,) = backups_dir().glob("*.prnbak")
    backup = Backup.read(path)
    assert backup.header.event == "diagnostic"
    assert backup.header.extra["faults"] == []
    assert i18n.t("troubleshoot.backup_faults_none") in page.backup_info.text()
    window.backups_page.refresh()
    assert window.backups_page.table.item(0, COL_FAULTS).text()
    reset_simulated_memory()
