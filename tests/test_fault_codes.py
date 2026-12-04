# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Brand codes, technician notes, actions, and the faults kept in backups."""

from __future__ import annotations

import pytest

from prnreset.core.faults import (
    CODE_BRANDS,
    _knowledge,
    explain_pjl_text,
    find_brand_codes,
    lookup_code,
)
from prnreset.core.guides import guides


@pytest.mark.parametrize(
    ("brand", "text", "key"),
    [
        ("canon", "Support code 5B00: the ink absorber is full", "canon.code.5B00"),
        ("brother", "Machine Error 46", "brother.code.46"),
        ("hp", "50.1 Fuser error, power off then on", "hp.code.50"),
        ("kyocera", "Call service C6000", "kyocera.code.C6000"),
        ("lexmark", "900.43 System Software Error", "lexmark.code.900"),
    ],
)
def test_a_brand_code_in_the_panel_text_has_its_own_sheet(brand, text, key) -> None:
    faults = explain_pjl_text("", text, brand=brand)
    assert [fault.key for fault in faults] == [key]
    assert faults[0].technician["fr"]


def test_codes_are_only_matched_for_their_brand() -> None:
    assert find_brand_codes("canon", "Machine Error 46") == []
    assert find_brand_codes("epson", "5B00") == []
    # The words still decide when no brand code is found.
    assert explain_pjl_text("40021", "Paper jam in tray 2", brand="hp")[0].key == "generic.jam"


def test_a_pjl_hardware_code_is_explained_by_its_range() -> None:
    faults = explain_pjl_text("50003", "", brand="hp")
    assert faults[0].key == "pjl.hardware"
    assert "50003" in faults[0].technician["fr"]


@pytest.mark.parametrize(
    ("brand", "code", "key"),
    [
        ("epson", "0x10", "epson.err.0x10"),
        ("epson", "10", "epson.err.0x10"),
        ("canon", "5b01", "canon.code.5B01"),
        ("brother", "Error 46", "brother.code.46"),
        ("hp", "13.20.00", "hp.code.13"),
        ("kyocera", "c7990", "kyocera.code.C7990"),
        ("lexmark", "200.12", "lexmark.code.200"),
        ("canon", "ZZ99", "generic.unknown"),
    ],
)
def test_the_code_search(brand, code, key) -> None:
    (fault,) = lookup_code(brand, code)
    assert fault.key == key
    assert lookup_code(brand, "   ") == []


def test_every_action_leads_somewhere_real() -> None:
    from prnreset.ui.main_window import PAGE_KEYS

    guide_ids = {guide.id for guide in guides()}
    for key, entry in _knowledge().items():
        for action in entry.get("actions", []):
            if action["type"] == "guide":
                assert action["target"] in guide_ids, key
            elif action["type"] == "page":
                assert action["target"] in PAGE_KEYS, key
            else:
                assert action["type"] == "backup", key


def test_every_sheet_speaks_both_languages() -> None:
    for key, entry in _knowledge().items():
        for part in ("title", "cause", "technician"):
            if part in entry:
                assert entry[part].get("fr") and entry[part].get("en"), (key, part)
        for item in entry.get("solutions", []):
            assert item.get("fr") and item.get("en"), key


def test_every_searchable_brand_has_codes() -> None:
    for brand in CODE_BRANDS:
        prefix = "epson.err." if brand == "epson" else f"{brand}.code."
        assert any(key.startswith(prefix) for key in _knowledge()), brand
