# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""The simulated Epson printer of the developer mode, end to end."""

from __future__ import annotations

import pytest

from prnreset.core.driver import get_driver
from prnreset.core.epson_ctrl import build_frame
from prnreset.core.manifest import build_registry
from prnreset.core.safety import SafetyPolicy
from prnreset.core.session import PrinterSession, build_transport
from prnreset.core.simulator import (
    SimulatedEpsonPrinter,
    reset_simulated_memory,
    simulated_device,
    traffic,
)


@pytest.fixture(autouse=True)
def fresh_simulator(monkeypatch, tmp_path):
    monkeypatch.setenv("PRNRESET_DATA_DIR", str(tmp_path))
    reset_simulated_memory()
    yield
    reset_simulated_memory()


def _session(policy: SafetyPolicy) -> PrinterSession:
    manifest = build_registry().require("epson.et-2750")
    device = simulated_device()
    session = PrinterSession(
        device=device,
        manifest=manifest,
        driver=get_driver(manifest),
        transport=build_transport(device, manifest),
        policy=policy,
    )
    session.connect()
    return session


def test_the_simulator_answers_like_an_epson() -> None:
    session = _session(SafetyPolicy())
    readings = {r.counter_id: round(r.value, 1) for r in session.refresh_counters()}
    assert readings == {"main_waste": 87.0, "borderless_waste": 42.0}
    inks = {ink.name: ink.percent for ink in session.ink_levels()}
    assert inks == {"black": 64, "cyan": 38, "magenta": 81, "yellow": 12}
    assert session.firmware_version().startswith("XF15")
    assert traffic(), "every exchange is journalled"


def test_a_live_reset_only_changes_the_simulated_memory() -> None:
    policy = SafetyPolicy()
    policy.confirmation = lambda *args, **kwargs: True
    policy.allow_unverified_recipes = True  # the ET-2750 recipe is not verified
    session = _session(policy)
    session.take_backup()
    policy.arm(session.device.device_key)

    outcome = session.write_counter("main_waste", physical_part_replaced=True)

    assert outcome.applied and outcome.verified, outcome
    readings = {r.counter_id: r.value for r in session.refresh_counters()}
    assert readings["main_waste"] == pytest.approx(0.0, abs=0.1)

    reset_simulated_memory()
    again = {r.counter_id: round(r.value, 1) for r in _session(SafetyPolicy()).refresh_counters()}
    assert again["main_waste"] == 87.0


def test_a_backup_keeps_the_faults_of_the_last_diagnostic() -> None:
    from prnreset.core.faults import lookup_code

    session = _session(SafetyPolicy())
    # Before any diagnostic, a backup does not pretend to know.
    assert "faults" not in session.take_backup().header.extra

    session.fault_report()
    session.last_faults.faults.append(lookup_code("epson", "0x10")[0])  # type: ignore[union-attr]
    header = session.take_backup().header
    assert [f["code"] for f in header.extra["faults"]] == ["0x10"]
    assert header.extra["faults"][0]["title"]["fr"]
    assert header.extra["faults_checked"]


def test_a_wrong_key_is_refused() -> None:
    printer = SimulatedEpsonPrinter()
    frame = build_frame(b"||", b"\x00\x00\x41\xbe\xa0\x30\x00")
    assert b":NA;" in printer.exchange(frame)
