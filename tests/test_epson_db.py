# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the Epson maintenance parameter database.

The database is generated from an upstream merged dataset, so these tests
guard the *runtime* side: the loader, the model resolution and the counter
decoding convention.
"""

from __future__ import annotations

import pytest

from prnreset.core.epson_db import (
    EpsonModelDatabase,
    database,
    normalize_model_name,
)


@pytest.fixture(scope="module")
def db() -> EpsonModelDatabase:
    return database()


def test_database_is_not_empty(db: EpsonModelDatabase) -> None:
    assert len(db) > 1000


def test_database_covers_common_models(db: EpsonModelDatabase) -> None:
    for name in ("L3150", "L3151", "ET-2750", "ET-3750"):
        assert name in db, f"{name} missing from the database"


def test_resolve_strips_the_printer_prefix(db: EpsonModelDatabase) -> None:
    profile = db.resolve("EPSON L3150 Series")
    assert profile is not None
    assert profile.name == "L3150"


def test_resolve_accepts_a_bare_model_number(db: EpsonModelDatabase) -> None:
    profile = db.resolve("l3151")
    assert profile is not None
    assert profile.name == "L3151"


def test_resolve_returns_none_for_an_unknown_model(db: EpsonModelDatabase) -> None:
    assert db.resolve("Definitely Not A Printer 9000") is None


def test_l3151_reset_map(db: EpsonModelDatabase) -> None:
    profile = db.resolve("L3151")
    assert profile is not None
    assert profile.reset == {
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


def test_et2750_keys(db: EpsonModelDatabase) -> None:
    profile = db.resolve("ET-2750")
    assert profile is not None
    assert profile.read_key == bytes([0x49, 0x08])
    assert profile.write_key == b"Arantifo"


def test_l3151_keys(db: EpsonModelDatabase) -> None:
    profile = db.resolve("L3151")
    assert profile is not None
    assert profile.read_key == bytes([151, 7])
    assert profile.write_key == b"Maribaya"


def test_tracked_addresses_cover_counters_and_reset(db: EpsonModelDatabase) -> None:
    profile = db.resolve("ET-2750")
    assert profile is not None
    tracked = set(profile.tracked_addresses)
    for counter in profile.counters:
        assert tracked.issuperset(counter.addresses)
    assert tracked.issuperset(profile.reset)


def test_window_spans_the_tracked_addresses(db: EpsonModelDatabase) -> None:
    profile = db.resolve("ET-2750")
    assert profile is not None
    low, high = profile.window
    assert low <= min(profile.tracked_addresses)
    assert high >= max(profile.tracked_addresses)


def test_counter_decodes_big_endian_in_reverse_address_order(
    db: EpsonModelDatabase,
) -> None:
    profile = db.resolve("ET-2750")
    assert profile is not None
    counter = profile.counter("main_waste")
    assert counter is not None
    assert counter.addresses == (48, 49, 47)
    # The upstream convention: the address list is reversed and the cells are
    # read as a big-endian integer. Cells 47, 49 and 48 therefore contribute
    # the most significant byte first.
    cells = {47: 0x01, 48: 0x02, 49: 0x03}
    raw = int.from_bytes(bytes(cells[a] for a in reversed(counter.addresses)), "big")
    assert raw == 0x010302
    assert counter.divider is not None
    assert counter.decode(cells) == pytest.approx(raw / counter.divider, abs=1e-2)


def test_counter_divider_is_applied(db: EpsonModelDatabase) -> None:
    profile = db.resolve("ET-2750")
    assert profile is not None
    counter = profile.counter("main_waste")
    assert counter is not None
    assert counter.divider == pytest.approx(109.13)
    # Cell 48 is the least significant byte of the three, so 109 raw units
    # are 109 / 109.13 -> 1 %.
    cells = {47: 0, 48: 109, 49: 0}
    assert counter.decode(cells) == pytest.approx(1.0)


def test_counter_without_divider_returns_an_integer(db: EpsonModelDatabase) -> None:
    profile = db.resolve("Artisan 50")
    assert profile is not None
    counter = profile.counter("waste0")
    assert counter is not None
    assert counter.divider is None
    value = counter.decode({28: 1, 29: 2})
    assert isinstance(value, int)
    # addresses (28, 29) are reversed to (29, 28), so cell 29 is the most
    # significant byte.
    assert value == 0x0201


def test_search_finds_models_by_fragment(db: EpsonModelDatabase) -> None:
    results = db.search("L315")
    names = {profile.name for profile in results}
    assert "L3150" in names
    assert "L3151" in names


def test_the_index_does_not_lose_the_models_that_share_a_normalised_name(
    db: EpsonModelDatabase,
) -> None:
    """``BX305FW`` and ``BX305FW+`` are two different printers."""
    assert db.get("BX305FW") is not None
    assert db.get("BX305FW+") is not None

    results = {profile.name for profile in db.search("BX305")}
    assert "BX305FW" in results
    assert "BX305FW+" in results


def test_resolve_prefers_the_model_whose_spelling_matches(db: EpsonModelDatabase) -> None:
    profile = db.resolve("BX305FW+")
    assert profile is not None
    assert profile.name == "BX305FW+"


def test_every_model_of_the_database_is_reachable(db: EpsonModelDatabase) -> None:
    """No model may be shadowed by another one in the index."""
    for name in db.names:
        profile = db.resolve(name)
        assert profile is not None, name
        assert profile.name == name, name


def test_normalize_model_name_strips_noise_words() -> None:
    assert normalize_model_name("EPSON L3150 Series") == "l3150"
    assert normalize_model_name("ET-2750") == "et2750"
    assert normalize_model_name("  L 3150  ") == "l3150"


def test_every_profile_has_a_read_key_of_two_bytes(db: EpsonModelDatabase) -> None:
    for name in db.names:
        profile = db.get(name)
        assert profile is not None
        assert len(profile.read_key) == 2, name
        assert profile.write_key, name
