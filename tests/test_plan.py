# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the maintenance plan: what a reset would change, without writing."""

from __future__ import annotations

import pytest

from fakes import FakeEpsonPrinter
from prnreset.core.driver import CounterReading, Driver, get_driver, register_driver
from prnreset.core.manifest import build_registry
from prnreset.core.plan import CellChange, CounterProposal, MaintenancePlan


@pytest.fixture
def et2750():
    return build_registry().require("epson.et-2750")


def test_the_epson_plan_lists_only_the_cells_that_change(et2750) -> None:
    driver = get_driver(et2750)
    printer = FakeEpsonPrinter(cells={47: 0, 48: 0xA1, 49: 0x2A})

    readings = driver.read_counters(printer)
    plan = driver.maintenance_plan(printer, readings)

    assert plan.storage_available
    assert plan.base == 28
    assert len(plan.payload) == 28
    changed = {change.address for change in plan.effective_changes}
    # 47 is already at its reset value; 48 and 49 hold the counter.
    assert 47 not in changed
    assert 48 in changed
    assert 49 in changed
    # The plan is read-only: nothing was sent to the printer.
    assert printer.writes == []


def test_the_epson_plan_proposes_the_reset_value_of_each_counter(et2750) -> None:
    driver = get_driver(et2750)
    printer = FakeEpsonPrinter(cells={47: 0, 48: 0xA1, 49: 0x2A})

    plan = driver.maintenance_plan(printer, driver.read_counters(printer))

    proposals = {proposal.counter_id: proposal for proposal in plan.counters}
    assert proposals["main_waste"].current > 0
    assert proposals["main_waste"].proposed == 0
    assert proposals["main_waste"].writable
    assert plan.proposed_counters


def test_a_printer_without_readable_memory_still_gets_proposals() -> None:
    manifest = build_registry().require("canon.pixma-g3411")
    driver = get_driver(manifest)

    plan = driver.maintenance_plan(object(), [])

    assert not plan.storage_available
    assert plan.changes == ()
    assert plan.reason
    assert plan.counters
    assert all(not proposal.writable for proposal in plan.counters)


def test_a_plan_can_be_built_from_a_manifest_write() -> None:
    class WriteDriver(Driver):
        brand = "writetest"
        supports_write = True

        def detect(self, transport):  # pragma: no cover - not used
            raise NotImplementedError

        def read_storage(self, transport):
            return bytes([10, 20, 30])

    from prnreset.core.models import CounterKind, CounterSpec, PrinterManifest, WriteStrategy

    register_driver(WriteDriver)
    manifest = PrinterManifest(
        id="test.write",
        brand="writetest",
        model="Write Test",
        display_name="Write Test",
        counters=[
            CounterSpec(
                id="waste",
                label={"en": "Waste"},
                kind=CounterKind.EEPROM,
                offset=1,
                encoding="uint8",
                write_strategy=WriteStrategy.EEPROM_PATCH,
                write_offset=1,
                write_value=0,
                writable=True,
            )
        ],
    )
    driver = get_driver(manifest)

    plan = driver.maintenance_plan(object(), [CounterReading("waste", 20)])

    assert plan.storage_available
    assert plan.changes == (CellChange(1, 20, 0, "write"),)
    assert plan.counters[0].proposed == 0
    assert plan.counters[0].writable


def test_proposed_counters_only_keeps_the_ones_that_move() -> None:
    plan = MaintenancePlan(
        counters=(
            CounterProposal("a", "eeprom", 10, 0, True),
            CounterProposal("b", "eeprom", 0, 0, True),
            CounterProposal("c", "http", "OK", None, False),
        )
    )
    assert [proposal.counter_id for proposal in plan.proposed_counters] == ["a"]
