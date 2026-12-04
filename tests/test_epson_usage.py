# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the curated Epson usage counters."""

from __future__ import annotations

from prnreset.core.epson_db import EpsonUsageProfile
from prnreset.core.epson_usage import UsageReading, usage_for


def test_usage_counters_are_big_endian_in_the_listed_order() -> None:
    profile = EpsonUsageProfile(id="print_passes", addresses=(99, 98, 97, 96))
    cells = {99: 0x00, 98: 0x00, 97: 0xDE, 96: 0xDC}
    assert profile.decode(cells) == 57_052


def test_the_xp_700_family_declares_its_verified_counters() -> None:
    ids = {spec.id for spec in usage_for("XP-700")}
    assert ids == {
        "print_passes",
        "cdr",
        "cleaning",
        "scans",
        "adf_scans",
        "power_cleaning",
    }


def test_an_unknown_model_has_no_usage_counters() -> None:
    assert usage_for("Not a printer") == ()


def test_usage_reading_keeps_its_unit() -> None:
    reading = UsageReading(counter_id="scans", value=781, unit="pages")
    assert reading.counter_id == "scans"
    assert reading.value == 781
    assert reading.unit == "pages"
