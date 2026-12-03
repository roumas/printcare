# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the parameters imported from the ``ez-reset`` catalogue.

Two independent catalogues describe the same Epson printers. These tests
guard the two things that matter:

* the two catalogues must not contradict each other on the parameters that
  decide what gets written to the printer — the read key, the write key and
  the reset map;
* the import must not *lose* information, and must not hide a model that
  only one of the two knows about.
"""

from __future__ import annotations

import pytest

from prnreset.core.epson_db import (
    DB_PATH,
    EZRESET_DB_PATH,
    EpsonModelDatabase,
    database,
    load_database,
)


@pytest.fixture(scope="module")
def primary() -> EpsonModelDatabase:
    return load_database(DB_PATH)


@pytest.fixture(scope="module")
def secondary() -> EpsonModelDatabase:
    return load_database(EZRESET_DB_PATH)


@pytest.fixture(scope="module")
def report(primary: EpsonModelDatabase, secondary: EpsonModelDatabase):
    return primary.compare(secondary)


# --------------------------------------------------------------- the import


def test_the_imported_database_is_shipped() -> None:
    assert EZRESET_DB_PATH.exists(), "the imported catalogue is missing"
    assert len(load_database(EZRESET_DB_PATH)) > 500


def test_the_import_adds_models_the_primary_database_does_not_know(
    primary: EpsonModelDatabase,
    secondary: EpsonModelDatabase,
) -> None:
    new = set(secondary.names) - set(primary.names)
    assert len(new) > 50
    # A few of them, taken from the catalogue.
    assert "C58" in new
    assert "CX2800" in new


def test_the_merged_database_holds_both_sources() -> None:
    merged = database()
    assert len(merged) > len(load_database(DB_PATH))
    assert len(merged) > len(load_database(EZRESET_DB_PATH))


def test_the_imported_models_keep_their_provenance(secondary: EpsonModelDatabase) -> None:
    for name in secondary.names[:50]:
        profile = secondary.get(name)
        assert profile is not None
        assert profile.source == "ez-reset", name


def test_every_imported_model_declares_a_read_key_and_a_write_key(
    secondary: EpsonModelDatabase,
) -> None:
    for name in secondary.names:
        profile = secondary.get(name)
        assert profile is not None
        assert len(profile.read_key) == 2, name
        assert profile.write_key, name


def test_the_imported_models_describe_a_counter_or_a_reset(
    secondary: EpsonModelDatabase,
) -> None:
    """A model with neither is of no use to this tool."""
    for name in secondary.names:
        profile = secondary.get(name)
        assert profile is not None
        assert profile.counters or profile.reset, name


# ------------------------------------------------------ cross-validation


def test_the_two_catalogues_agree_on_the_read_key(report) -> None:
    """A different read key would read the wrong cells."""
    assert report.compared > 500
    assert report.read_key_match == report.compared


def test_the_two_catalogues_agree_on_the_write_key(report) -> None:
    """A different write key would write the wrong bytes."""
    assert report.write_key_match == report.compared


def test_the_reset_map_of_the_primary_is_never_smaller(report) -> None:
    """The primary database resets a superset of the cells, never fewer."""
    assert report.reset_match + report.reset_subset == report.compared


def test_the_counter_cells_are_the_same_for_most_models(report) -> None:
    """The catalogues do not always cut the counters the same way."""
    assert report.cells_match / report.compared > 0.70


# --------------------------------------------------------- the merge rules


def test_the_merge_keeps_the_primary_keys_and_reset_map(
    primary: EpsonModelDatabase,
    secondary: EpsonModelDatabase,
) -> None:
    merged = primary.merged_with(secondary)
    for name in set(primary.names) & set(secondary.names):
        mine = primary.get(name)
        theirs = secondary.get(name)
        combined = merged.get(name)
        assert mine is not None and theirs is not None and combined is not None
        assert combined.read_key == mine.read_key, name
        assert combined.write_key == mine.write_key, name
        assert combined.reset == mine.reset, name


def test_the_merge_keeps_the_description_that_covers_more_cells(
    primary: EpsonModelDatabase,
    secondary: EpsonModelDatabase,
) -> None:
    merged = primary.merged_with(secondary)
    for name in set(primary.names) & set(secondary.names):
        mine = primary.get(name)
        theirs = secondary.get(name)
        combined = merged.get(name)
        assert mine is not None and theirs is not None and combined is not None
        mine_cells = {address for counter in mine.counters for address in counter.addresses}
        theirs_cells = {address for counter in theirs.counters for address in counter.addresses}
        combined_cells = {address for counter in combined.counters for address in counter.addresses}
        assert len(combined_cells) == max(len(mine_cells), len(theirs_cells)), name


def test_the_merge_does_not_mix_two_descriptions_of_the_same_counter(
    primary: EpsonModelDatabase,
    secondary: EpsonModelDatabase,
) -> None:
    """The counters of a model come from one database, never from both."""
    merged = primary.merged_with(secondary)
    for name in set(primary.names) & set(secondary.names):
        mine = primary.get(name)
        theirs = secondary.get(name)
        combined = merged.get(name)
        assert mine is not None and theirs is not None and combined is not None
        if not mine.counters:
            continue
        same_as_primary = combined.counter_ids == mine.counter_ids
        same_as_secondary = combined.counter_ids == theirs.counter_ids
        assert same_as_primary or same_as_secondary, name


def test_a_counter_without_a_full_scale_borrows_it(
    primary: EpsonModelDatabase,
    secondary: EpsonModelDatabase,
) -> None:
    """The imported catalogue knows the full scale of some counters."""
    merged = primary.merged_with(secondary)
    borrowed = 0
    for name in set(primary.names) & set(secondary.names):
        mine = primary.get(name)
        theirs = secondary.get(name)
        combined = merged.get(name)
        assert mine is not None and theirs is not None and combined is not None
        if combined.counter_ids != mine.counter_ids:
            # The description of the second database won: nothing to
            # complete.
            continue
        for counter in mine.counters:
            if counter.divider is not None:
                continue
            other = next(
                (c for c in theirs.counters if c.addresses == counter.addresses),
                None,
            )
            if other is None or other.divider is None:
                continue
            result = combined.counter(counter.id)
            assert result is not None
            assert result.divider == other.divider
            borrowed += 1
    assert borrowed > 0, "no counter borrowed its full scale"


# ------------------------------------------------------- the commit step


def test_the_commit_step_is_imported() -> None:
    """Some models need an overflow flag to be cleared after the reset."""
    merged = database()
    profile = merged.get("L3250")
    assert profile is not None
    assert profile.commit == {0x100: 0xFE}


def test_the_commit_cell_is_part_of_the_backup() -> None:
    merged = database()
    profile = merged.get("L3250")
    assert profile is not None
    assert 0x100 in profile.tracked_addresses


def test_the_models_without_a_commit_step_are_left_alone() -> None:
    merged = database()
    profile = merged.get("L3150")
    assert profile is not None
    assert profile.commit == {}
