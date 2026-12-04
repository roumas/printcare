# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the error-code knowledge base."""

from __future__ import annotations

from prnreset.core.epson_status import EpsonStatus, InkLevel
from prnreset.core.faults import FaultReport, explain_epson, explain_pjl_text, read_faults


def test_an_epson_error_code_gets_a_cause_and_solutions() -> None:
    status = EpsonStatus(status_code=0x00, error_code=0x10)
    faults = explain_epson(status)

    assert faults
    fault = faults[0]
    assert fault.key == "epson.err.0x10"
    assert fault.code == "0x10"
    assert "tampon" in fault.cause["fr"].lower()
    assert fault.solutions
    assert fault.severity == "danger"


def test_an_unknown_epson_code_is_reported_not_hidden() -> None:
    status = EpsonStatus(status_code=0x00, error_code=0xAB)
    faults = explain_epson(status)

    assert len(faults) == 1
    fault = faults[0]
    assert fault.key == "epson.err.unknown"
    assert "0xAB" in fault.title["en"]
    assert "0xAB" in fault.cause["en"]


def test_a_low_ink_cartridge_becomes_a_fault() -> None:
    status = EpsonStatus(
        status_code=0x04,
        inks=(InkLevel(colour=0x03, ink_color=0x01, percent=5, name="cyan"),),
    )
    faults = explain_epson(status)
    assert any(fault.key == "epson.ink.low" for fault in faults)


def test_a_pjl_message_is_classified_by_its_text() -> None:
    faults = explain_pjl_text("40021", "Paper jam in tray 2")
    assert len(faults) == 1
    assert faults[0].key == "generic.jam"
    assert "Paper jam in tray 2" in faults[0].cause["en"]


def test_read_faults_uses_the_driver_status_reader() -> None:
    status = EpsonStatus(status_code=0x04, error_code=0x02)

    class Driver:
        def read_status(self, transport):
            return status

    class Transport:
        supports_pjl = False

    report = read_faults(
        Driver(),
        Transport(),
        brand="epson",
        device="XP-700",
        model="XP-700",
    )

    assert isinstance(report, FaultReport)
    assert report.has_faults
    assert report.status_fields["status"] == "idle"
    assert report.status_fields["error"] == "0x02"


def test_ignore_cartridges_hides_only_supply_faults() -> None:
    status = EpsonStatus(
        status_code=0x04,
        inks=(InkLevel(colour=0x03, ink_color=0x01, percent=2, name="cyan"),),
        warning_codes=(0x10,),
    )

    class Driver:
        def read_status(self, transport):
            return status

    class Transport:
        supports_pjl = False

    report = read_faults(
        Driver(),
        Transport(),
        brand="epson",
        device="XP-700",
        model="XP-700",
        ignore_cartridges=True,
    )

    assert not any(fault.key in {"epson.ink.low", "epson.warn.ink_low"} for fault in report.faults)
    # The status itself is still reported, so the machine is not silent.
    assert report.status_fields["status"] == "idle"


def test_ignore_cartridges_drops_a_generic_consumable_message() -> None:
    faults = explain_pjl_text(
        "40022",
        "Replace toner cartridge",
        ignore_cartridges=True,
    )
    assert faults == []
