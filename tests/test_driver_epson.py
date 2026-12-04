# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the Epson driver.

A simulated printer answers the EPSON-CTRL EEPROM service, which lets the
whole read/reset path be exercised without hardware.
"""

from __future__ import annotations

import pytest

from fakes import FakeEpsonPrinter
from prnreset.core.driver import get_driver
from prnreset.core.epson_db import database
from prnreset.core.manifest import build_registry
from prnreset.core.models import CounterKind, CounterSpec
from prnreset.core.transport import ProtocolError

ET2750_RESET = {
    28: 0,
    47: 0,
    48: 0,
    49: 0,
    50: 0,
    51: 0,
    52: 0,
    53: 0,
    54: 94,
    55: 94,
}


@pytest.fixture
def manifest():
    registry = build_registry()
    return registry.require("epson.et-2750")


@pytest.fixture
def driver(manifest):
    return get_driver(manifest)


def test_the_manifest_points_at_the_database_counters(manifest) -> None:
    counter = manifest.counter("main_waste")
    assert counter is not None
    assert counter.cells == (48, 49, 47)
    assert counter.writable


def test_the_driver_finds_the_profile_of_the_model(driver, manifest) -> None:
    profile = driver.resolve_profile("ET-2750")
    assert profile is not None
    assert profile.read_key == bytes([0x49, 0x08])
    assert profile.write_key == b"Arantifo"


def test_the_driver_resolves_the_model_reported_by_the_printer(driver) -> None:
    printer = FakeEpsonPrinter(model="EPSON L3150 Series")
    profile = driver.resolve_profile(printer.model_name())
    assert profile is not None
    assert profile.name == "L3150"


def test_read_counter_decodes_the_main_waste_counter(driver, manifest) -> None:
    # The cells 47, 49 and 48 hold the counter, cell 47 being the most
    # significant byte.
    printer = FakeEpsonPrinter(cells={47: 0x00, 48: 0xA1, 49: 0x2A})
    counter = manifest.counter("main_waste")
    assert counter is not None

    reading = driver.read_counter(printer, counter)

    assert reading.error is None
    profile = database().resolve("ET-2750")
    assert profile is not None
    raw = 0x00 * 65536 + 0x2A * 256 + 0xA1
    assert reading.value == pytest.approx(raw / 109.13, abs=1e-2)


def test_read_counter_reads_only_the_cells_it_needs(driver, manifest) -> None:
    printer = FakeEpsonPrinter(cells={47: 0, 48: 0, 49: 0})
    counter = manifest.counter("main_waste")
    assert counter is not None

    driver.read_counter(printer, counter)

    assert set(printer.reads) == {47, 48, 49, 50, 51, 28, 52, 53, 54, 55}


def test_read_counter_reports_an_unknown_model() -> None:
    from prnreset.core.models import PrinterManifest

    manifest = PrinterManifest(
        id="epson.unknown",
        brand="epson",
        model="Definitely Not A Printer 9000",
        display_name="Epson Definitely Not A Printer 9000",
    )
    driver = get_driver(manifest)
    printer = FakeEpsonPrinter(model="Definitely Not A Printer 9000")

    reading = driver.read_counter(
        printer,
        CounterSpec(
            id="main_waste",
            label={"en": "Main"},
            kind=CounterKind.EEPROM,
            cells=(47,),
            encoding="uint8",
        ),
    )

    assert reading.value is None
    assert reading.error is not None
    assert "database" in reading.error


def test_read_storage_covers_the_address_window(driver) -> None:
    printer = FakeEpsonPrinter(cells={47: 0x11, 55: 0x5E})
    payload = driver.read_storage(printer)
    # The window goes from the lowest tracked address (28) to the highest
    # (55).
    assert len(payload) == 28
    assert payload[47 - 28] == 0x11
    assert payload[55 - 28] == 0x5E


def test_decode_storage_values_uses_the_window(driver, manifest) -> None:
    printer = FakeEpsonPrinter(cells={47: 0x00, 48: 0xA1, 49: 0x2A})
    payload = driver.read_storage(printer)

    values = driver.decode_storage_values(payload)

    assert "main_waste" in values
    assert values["main_waste"] == 0x00 * 65536 + 0x2A * 256 + 0xA1


def test_apply_write_writes_every_reset_cell(driver, manifest) -> None:
    printer = FakeEpsonPrinter(cells={address: 0xFF for address in ET2750_RESET})
    counter = manifest.counter("main_waste")
    assert counter is not None

    applied, message = driver._apply_write(printer, counter)

    assert applied, message
    assert dict(printer.writes) == ET2750_RESET
    assert printer.cells[54] == 94
    assert printer.cells[55] == 94


def test_apply_write_detects_a_printer_that_lies(driver, manifest) -> None:
    """:OK; is not proof: the cell must be read back."""
    printer = FakeEpsonPrinter(
        cells={address: 0xFF for address in ET2750_RESET},
        refuse_writes=True,
        lie_on_write=True,
    )
    counter = manifest.counter("main_waste")
    assert counter is not None

    applied, message = driver._apply_write(printer, counter)

    assert applied is False
    assert "could not be confirmed" in message


def test_apply_write_reports_a_refused_command(driver, manifest) -> None:
    printer = FakeEpsonPrinter(read_key=b"\x00\x00")
    counter = manifest.counter("main_waste")
    assert counter is not None

    applied, message = driver._apply_write(printer, counter)

    assert applied is False
    assert "refused" in message


def test_a_write_invalidates_the_cached_cells(driver, manifest) -> None:
    printer = FakeEpsonPrinter(cells={address: 0xFF for address in ET2750_RESET})
    counter = manifest.counter("main_waste")
    assert counter is not None

    driver.read_counter(printer, counter)
    reads_before = len(printer.reads)
    driver._apply_write(printer, counter)
    # The read-back after the write must hit the printer again.
    assert len(printer.reads) > reads_before


def test_restore_writes_the_backup_back(driver, manifest) -> None:
    from prnreset.core.backup import create_backup

    printer = FakeEpsonPrinter(cells={address: 0xFF for address in ET2750_RESET})
    payload = bytearray(driver.read_storage(printer))
    base = driver.storage_base()
    payload[47 - base] = 0x12
    backup = create_backup(
        bytes(payload),
        manifest_id=manifest.id,
        display_name=manifest.display_name,
        device_key="fake",
        device_description="Fake Epson",
        tool_version="test",
        extra={"base": base},
    )

    result = driver.restore(printer, backup)

    assert result.ok, result.message
    assert 47 in result.written
    assert printer.cells[47] == 0x12


def test_restore_skips_cells_that_already_match(driver, manifest) -> None:
    from prnreset.core.backup import create_backup

    printer = FakeEpsonPrinter(cells={address: 0xFF for address in ET2750_RESET})
    payload = driver.read_storage(printer)
    backup = create_backup(
        payload,
        manifest_id=manifest.id,
        display_name=manifest.display_name,
        device_key="fake",
        device_description="Fake Epson",
        tool_version="test",
        extra={"base": driver.storage_base()},
    )

    result = driver.restore(printer, backup)

    assert result.ok
    assert result.written == ()
    assert "already matches" in result.message


def test_a_counter_without_a_database_entry_uses_the_manifest_cells(driver) -> None:
    counter = CounterSpec(
        id="custom",
        label={"en": "Custom"},
        kind=CounterKind.EEPROM,
        cells=(47, 48),
        encoding="uint8",
    )
    printer = FakeEpsonPrinter(cells={47: 0x01, 48: 0x02, 49: 0x00})
    reading = driver.read_counter(printer, counter)
    assert reading.error is None
    # The cells are read in reverse order, as a big-endian integer.
    assert reading.value == 0x0201


def test_detect_reports_the_model_of_the_printer(driver, manifest) -> None:
    printer = FakeEpsonPrinter(model="ET-2750")
    result = driver.detect(printer)
    assert result.matched
    assert "ET-2750" in result.description


def test_a_profile_is_required_to_read() -> None:
    from prnreset.core.models import PrinterManifest

    manifest = PrinterManifest(
        id="epson.unknown",
        brand="epson",
        model="Definitely Not A Printer 9000",
        display_name="Epson Definitely Not A Printer 9000",
    )
    driver = get_driver(manifest)
    printer = FakeEpsonPrinter(model="Definitely Not A Printer 9000")
    with pytest.raises(ProtocolError, match="database"):
        driver._require_profile(printer)


def test_a_manifest_that_disagrees_with_the_database_is_refused() -> None:
    """A manifest about another model must not be used to write."""
    from prnreset.core.models import PrinterManifest

    manifest = PrinterManifest(
        id="epson.et-2750-wrong",
        brand="epson",
        model="ET-2750",
        display_name="Epson ET-2750 (wrong cells)",
        counters=(
            CounterSpec(
                id="main_waste",
                label={"en": "Main"},
                kind=CounterKind.EEPROM,
                cells=(10, 11, 12),
                encoding="uint8",
            ),
        ),
    )
    driver = get_driver(manifest)
    printer = FakeEpsonPrinter()

    with pytest.raises(ProtocolError, match="disagree"):
        driver._require_profile(printer)


# ------------------------------------------------------------ the commit step


@pytest.fixture
def l3250():
    """The L3250 keeps an overflow flag next to its counters."""
    from prnreset.core.epson_manifest import manifest_from_profile

    profile = database().resolve("L3250")
    assert profile is not None
    assert profile.commit == {0x100: 0xFE}
    return profile, manifest_from_profile(profile)


def test_the_commit_step_clears_the_overflow_flag(l3250) -> None:
    """Zeroing the counters is not enough: the flag has to be cleared."""
    profile, manifest = l3250
    driver = get_driver(manifest)
    printer = FakeEpsonPrinter(
        cells={address: 0xFF for address in profile.reset} | {0x100: 0x11},
        read_key=profile.read_key,
        write_key=profile.write_key,
        model="L3250",
    )
    counter = manifest.counter("main_waste")
    assert counter is not None

    applied, message = driver._apply_write(printer, counter)

    assert applied, message
    # Only bit 0 is cleared: the other bits belong to another state.
    assert printer.cells[0x100] == 0x10


def test_the_commit_step_is_skipped_when_the_flag_is_already_clear(l3250) -> None:
    profile, manifest = l3250
    driver = get_driver(manifest)
    printer = FakeEpsonPrinter(
        cells={address: 0xFF for address in profile.reset} | {0x100: 0x10},
        read_key=profile.read_key,
        write_key=profile.write_key,
        model="L3250",
    )
    counter = manifest.counter("main_waste")
    assert counter is not None

    applied, message = driver._apply_write(printer, counter)

    assert applied, message
    assert (0x100, 0x10) not in printer.writes


def test_the_commit_step_is_verified(l3250) -> None:
    """:OK; is not proof for the completion write either."""
    profile, manifest = l3250
    driver = get_driver(manifest)
    printer = FakeEpsonPrinter(
        cells={address: 0xFF for address in profile.reset} | {0x100: 0x11},
        read_key=profile.read_key,
        write_key=profile.write_key,
        model="L3250",
        refuse_addresses={0x100},
    )
    counter = manifest.counter("main_waste")
    assert counter is not None

    applied, message = driver._apply_write(printer, counter)

    assert applied is False
    assert "completion write" in message


def test_a_model_without_a_commit_step_does_not_touch_the_flag(driver, manifest) -> None:
    """The ET-2750 needs no completion step."""
    profile = database().resolve("ET-2750")
    assert profile is not None
    assert profile.commit == {}
    printer = FakeEpsonPrinter(cells={address: 0xFF for address in ET2750_RESET})
    counter = manifest.counter("main_waste")
    assert counter is not None

    applied, message = driver._apply_write(printer, counter)

    assert applied, message
    assert 0x100 not in dict(printer.writes)


# ------------------------------------------------------------ safety gates


def _write(driver, manifest, printer, *, policy, device_key, backup):
    counter = manifest.counter("main_waste")
    assert counter is not None
    return driver.write_counter(
        printer,
        counter,
        policy=policy,
        device_key=device_key,
        target_description="Fake ET-2750",
        physical_part_replaced=True,
        on_leased_or_shared_device=False,
        backup=backup,
    )


def _backup_of(driver, printer, *, device_key: str | None = None):
    from prnreset.core.backup import create_backup

    backup = driver.backup(printer, tool_version="test")
    if device_key is None:
        return backup
    return create_backup(
        backup.payload,
        manifest_id=backup.header.manifest_id,
        display_name=backup.header.display_name,
        device_key=device_key,
        device_description="another printer",
        tool_version="test",
    )


def test_a_live_write_needs_live_mode_armed_for_this_printer(driver, manifest) -> None:
    from prnreset.core.safety import SafetyError, SafetyPolicy

    printer = FakeEpsonPrinter(cells={47: 0, 48: 0xA1, 49: 0x2A})
    policy = SafetyPolicy(confirmation=lambda **_: True)
    policy.arm("usb:another-printer")

    with pytest.raises(SafetyError) as info:
        _write(
            driver,
            manifest,
            printer,
            policy=policy,
            device_key="usb:this-printer",
            backup=_backup_of(driver, printer),
        )
    assert info.value.code == "not_armed"
    assert printer.writes == []


def test_a_backup_of_another_printer_does_not_allow_a_write(driver, manifest) -> None:
    from prnreset.core.safety import SafetyError, SafetyPolicy

    printer = FakeEpsonPrinter(cells={47: 0, 48: 0xA1, 49: 0x2A})
    policy = SafetyPolicy(confirmation=lambda **_: True)
    policy.arm("usb:this-printer")

    with pytest.raises(SafetyError) as info:
        _write(
            driver,
            manifest,
            printer,
            policy=policy,
            device_key="usb:this-printer",
            backup=_backup_of(driver, printer, device_key="usb:elsewhere"),
        )
    assert info.value.code == "backup_foreign"
    assert printer.writes == []


def test_an_armed_write_with_a_backup_of_this_printer_is_applied(driver, manifest) -> None:
    from prnreset.core.safety import SafetyPolicy

    printer = FakeEpsonPrinter(cells={47: 0, 48: 0xA1, 49: 0x2A})
    policy = SafetyPolicy(confirmation=lambda **_: True, allow_unverified_recipes=True)
    policy.arm("usb:this-printer")

    outcome = _write(
        driver,
        manifest,
        printer,
        policy=policy,
        device_key="usb:this-printer",
        backup=_backup_of(driver, printer),
    )
    assert outcome.applied
    assert printer.writes
