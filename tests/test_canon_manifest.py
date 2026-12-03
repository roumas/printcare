# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the manifests generated from the Canon database.

The generated manifests carry the procedure of each Canon family. They must
never claim that the counter can be read or written: the vendor protocol is
obfuscated and the counter register is not identified in a portable way.
"""

from __future__ import annotations

import pytest

from prnreset.core.canon_db import database
from prnreset.core.canon_manifest import (
    canon_manifest,
    generated_manifest,
    manifest_from_profile,
)
from prnreset.core.manifest import build_registry
from prnreset.core.models import CounterKind, ReadStrategy, WriteStrategy


@pytest.fixture(scope="module")
def registry():
    return build_registry()


# ------------------------------------------------------------------ content


def test_the_manifest_carries_the_service_mode_procedure() -> None:
    profile = database().get("G6000 series")
    assert profile is not None
    manifest = manifest_from_profile(profile)

    assert manifest.service_mode.required is True
    assert len(manifest.service_mode.steps) == 6
    for step in manifest.service_mode.steps:
        assert step.get("fr")
        assert step.get("en")
    assert manifest.service_mode.detect.get("fr")
    assert manifest.service_mode.detect.get("en")


def test_the_manifest_is_identifiable() -> None:
    manifest = canon_manifest("G6020")
    assert manifest is not None
    assert manifest.brand == "canon"
    assert manifest.id == "canon.g6000-series"
    assert manifest.usb is not None
    assert manifest.usb.vid == "0x04a9"


def test_the_manifest_names_the_manufacturer_control_mode() -> None:
    """The user has to be told how Canon expects the machine to be driven."""
    manifest = canon_manifest("G6020")
    assert manifest is not None
    assert manifest.protocol.notes
    joined = " ".join(note.get("en", "") for note in manifest.protocol.notes)
    assert "service mode" in joined
    assert "0x41" in joined
    assert "power" in joined


def test_the_manifest_declares_the_absorber_counter() -> None:
    manifest = canon_manifest("G6020")
    assert manifest is not None
    counter = manifest.counter("waste_ink_absorber")
    assert counter is not None
    assert counter.kind is CounterKind.CUSTOM
    assert counter.unit == "%"
    assert counter.threshold == 100


def test_the_manifest_never_claims_the_counter_can_be_written() -> None:
    """A Canon reset cannot be read back: this project does not perform it."""
    manifest = canon_manifest("G6020")
    assert manifest is not None
    counter = manifest.counter("waste_ink_absorber")
    assert counter is not None
    assert counter.writable is False
    assert counter.write_strategy is WriteStrategy.NONE
    assert counter.read_strategy is ReadStrategy.NONE
    assert manifest.writable_counters == ()


def test_the_manifest_is_not_marked_as_verified() -> None:
    manifest = canon_manifest("G6020")
    assert manifest is not None
    assert manifest.verified is False


def test_the_manifest_carries_the_warnings_of_the_manufacturer() -> None:
    """The "exactly N taps" warning is the one that saves a repair."""
    manifest = canon_manifest("G7000")
    assert manifest is not None
    joined = " ".join(note.get("en", "") for note in manifest.notes)
    assert "EXACTLY 6 times" in joined


# ----------------------------------------------------------------- lookups


def test_a_series_is_found_by_its_name() -> None:
    assert canon_manifest("TS9500 series") is not None
    assert canon_manifest("TS9500") is not None


def test_an_unknown_model_gives_nothing() -> None:
    assert canon_manifest("G9999 series") is None


def test_the_generated_manifest_is_found_by_its_identifier() -> None:
    manifest = generated_manifest("canon.g6000-series")
    assert manifest is not None
    assert manifest.model == "G6000 series"


def test_a_generated_manifest_of_another_brand_gives_nothing() -> None:
    assert generated_manifest("epson.l3150") is None
    assert generated_manifest("canon.does-not-exist") is None


def test_the_registry_resolves_a_canon_identifier(registry) -> None:
    manifest = registry.resolve_id("canon.g6000-series")
    assert manifest is not None
    assert manifest.model == "G6000 series"


def test_the_registry_resolves_a_canon_model(registry) -> None:
    manifest = registry.resolve("g6020")
    assert manifest is not None
    assert manifest.id == "canon.g6000-series"


def test_a_hand_written_manifest_wins_over_the_database(registry) -> None:
    """The PIXMA G3411 has a manifest of its own: it must not be shadowed."""
    manifest = registry.resolve("pixma-g3411")
    assert manifest is not None
    assert manifest.id == "canon.pixma-g3411"
