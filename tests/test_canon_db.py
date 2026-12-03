# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the Canon service-mode database.

The database is imported from the upstream catalogue and the procedures are
transcribed by hand. These tests guard both: the import must be complete,
and the transcription must stay faithful to its source.
"""

from __future__ import annotations

import pytest

from prnreset.core.canon_db import (
    CanonModelDatabase,
    database,
    load_database,
    normalize_canon_name,
)

#: The upstream specification each procedure comes from.
FAMILIES = (
    "canon-st5",
    "canon-sy5",
    "canon-se5",
    "canon-sc5",
    "canon-sh5",
    "canon-sr5",
    "canon-sr6",
)


@pytest.fixture(scope="module")
def db() -> CanonModelDatabase:
    return database()


# --------------------------------------------------------------- the import


def test_the_database_is_shipped(db: CanonModelDatabase) -> None:
    assert len(db) > 40
    assert len(db.procedures) == len(FAMILIES)


def test_every_model_has_a_known_procedure(db: CanonModelDatabase) -> None:
    for name in db.names:
        profile = db.get(name)
        assert profile is not None
        assert profile.procedure in db.procedures, name


def test_every_model_has_a_vendor_capability(db: CanonModelDatabase) -> None:
    for name in db.names:
        profile = db.get(name)
        assert profile is not None
        assert profile.method is not None, name
        assert profile.support, name


def test_every_advertised_operation_exists_in_the_function_table(
    db: CanonModelDatabase,
) -> None:
    """A ``support`` list that names an unknown operation is a bug."""
    for name in db.names:
        profile = db.get(name)
        assert profile is not None
        for operation in profile.support:
            assert operation in db.functions, f"{name}: {operation}"


def test_the_common_clear_matches_the_vendor_wire_capture(db: CanonModelDatabase) -> None:
    """The ``common`` clear was recovered twice, independently.

    The upstream catalogue lists the selector and the clear of the ``common``
    absorber row. The ``canon-megatank-reset`` project recovered the same
    pair from a wire capture on a real G6020, without ever seeing the
    catalogue: ``10 07 7c`` then ``0d 00 00``. The two routes have to agree.
    """
    common = db.functions["waste:common"]
    assert common["selector"] == "0x10 0x07 0x7C"
    assert common["clear"] == "0x0D 0x00 0x00"


def test_the_database_keeps_its_provenance() -> None:
    import json

    from prnreset.core.canon_db import DB_PATH

    document = json.loads(DB_PATH.read_text(encoding="utf-8"))
    provenance = document["_meta"]["provenance"]
    assert provenance["catalogue"]["license"] == "AGPL-3.0"
    assert provenance["catalogue"]["url"].endswith("ez-reset")


# ------------------------------------------------------------- the procedure


def test_every_procedure_is_localized(db: CanonModelDatabase) -> None:
    for slug in FAMILIES:
        procedure = db.procedure(slug)
        assert procedure is not None, slug
        assert procedure.steps, slug
        for step in procedure.steps:
            assert step.get("fr"), slug
            assert step.get("en"), slug


def test_every_procedure_states_how_many_taps(db: CanonModelDatabase) -> None:
    for slug in FAMILIES:
        procedure = db.procedure(slug)
        assert procedure is not None, slug
        assert procedure.taps >= 5, slug


def test_the_g7000_series_needs_six_taps(db: CanonModelDatabase) -> None:
    """The G7000 is the one family that counts six taps, not five."""
    procedure = db.procedure("canon-sr6")
    assert procedure is not None
    assert procedure.taps == 6

    profile = db.get("G7000 series")
    assert profile is not None
    assert profile.procedure == "canon-sr6"


def test_the_procedures_keep_the_upstream_wording(db: CanonModelDatabase) -> None:
    """The transcription is checked against the text it was made from."""
    expectations = {
        "canon-st5": 'Press and hold "resume/cancel" button',
        "canon-sy5": "wait until QR indicator is ON",
        "canon-se5": "replace eeprom chip",
        "canon-sc5": 'tap "resume/cancel" 5 times',
        "canon-sh5": 'Press and hold LCD area where "copy" button normally appears',
        "canon-sr5": "button 5 times",
        "canon-sr6": "EXACTLY 6 times",
    }
    for slug, phrase in expectations.items():
        procedure = db.procedure(slug)
        assert procedure is not None, slug
        joined = " ".join(procedure.source_text_en)
        assert phrase in joined, f"{slug}: {phrase!r} disappeared from the upstream text"


def test_the_warnings_mention_the_exact_number_of_taps(db: CanonModelDatabase) -> None:
    """A wrong number of taps starts a mode that only looks like service mode."""
    for slug in ("canon-st5", "canon-se5", "canon-sr5", "canon-sr6"):
        procedure = db.procedure(slug)
        assert procedure is not None, slug
        joined = " ".join(warning.get("en", "") for warning in procedure.warnings)
        assert "EXACTLY" in joined, slug


# -------------------------------------------------------------- the lookups


def test_a_series_is_found_by_its_name(db: CanonModelDatabase) -> None:
    profile = db.resolve("G6000 series")
    assert profile is not None
    assert profile.name == "G6000 series"


def test_a_series_is_found_without_its_suffix(db: CanonModelDatabase) -> None:
    profile = db.resolve("G6000")
    assert profile is not None
    assert profile.name == "G6000 series"


def test_a_model_is_found_through_its_documented_alias(db: CanonModelDatabase) -> None:
    """The G6020 belongs to the G6000 series: the upstream says so."""
    profile = db.resolve("G6020")
    assert profile is not None
    assert profile.name == "G6000 series"


def test_an_unknown_model_is_not_resolved(db: CanonModelDatabase) -> None:
    assert db.resolve("G9999 series") is None
    assert db.resolve("") is None


def test_the_normalisation_ignores_the_brand_and_the_series_word() -> None:
    assert normalize_canon_name("G6000 series") == "g6000"
    assert normalize_canon_name("canon.g6000-series") == "g6000"
    assert normalize_canon_name("G6000") == "g6000"


def test_the_search_finds_a_series(db: CanonModelDatabase) -> None:
    found = db.search("G6000")
    assert [profile.name for profile in found] == ["G6000 series"]


def test_a_missing_file_gives_an_empty_database(tmp_path) -> None:
    empty = load_database(tmp_path / "does-not-exist.json")
    assert len(empty) == 0
    assert empty.procedures == {}
