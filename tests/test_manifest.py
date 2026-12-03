# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the manifest schema and loader."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from prnreset.core.manifest import build_registry, load_manifest_file
from prnreset.core.models import (
    CounterKind,
    CounterSpec,
    PrinterManifest,
    ReadStrategy,
    ValueEncoding,
)


def test_bundled_manifests_load() -> None:
    registry = build_registry()
    assert not registry.report.errors, registry.report.errors
    assert registry.manifests, "no bundled manifest was loaded"
    assert "epson.et-2750" in registry.manifests
    assert "canon.pixma-g3411" in registry.manifests


def test_registry_match_is_fuzzy() -> None:
    registry = build_registry()
    assert registry.match("et-2750")
    assert registry.match("ET 2750")
    assert registry.match("et2750")
    assert not registry.match("totally-unknown-model")


def test_registry_brands() -> None:
    registry = build_registry()
    assert "epson" in registry.brands()
    assert "canon" in registry.brands()


def test_localized_falls_back_to_english() -> None:
    registry = build_registry()
    manifest = registry.require("epson.et-2750")
    counter = manifest.counter("main_waste")
    assert counter is not None
    assert manifest.localized(counter.label, "de") == manifest.localized(counter.label, "en")


def test_counter_requires_offset_or_cells_for_byte_counters() -> None:
    with pytest.raises(ValidationError, match="offset"):
        CounterSpec(
            id="x",
            label={"en": "X"},
            kind=CounterKind.EEPROM,
            read_strategy=ReadStrategy.EEPROM_DUMP,
        )


def test_writable_counter_requires_write_strategy() -> None:
    with pytest.raises(ValidationError, match="write_strategy"):
        CounterSpec(
            id="x",
            label={"en": "X"},
            kind=CounterKind.EEPROM,
            offset=0,
            writable=True,
        )


def test_duplicate_counter_ids_rejected() -> None:
    counter = CounterSpec(
        id="dup",
        label={"en": "Dup"},
        kind=CounterKind.EEPROM,
        offset=0,
    )
    with pytest.raises(ValidationError, match="duplicate"):
        PrinterManifest(
            id="test.model",
            brand="test",
            model="M",
            display_name="M",
            counters=(counter, counter),
        )


def test_byte_width() -> None:
    counter = CounterSpec(
        id="c",
        label={"en": "C"},
        kind=CounterKind.EEPROM,
        offset=0,
        encoding=ValueEncoding.UINT16_BE,
    )
    assert counter.byte_width == 2


def test_missing_file_reports_error(tmp_path) -> None:
    from prnreset.core.manifest import ManifestError

    path = tmp_path / "broken.yaml"
    path.write_text("id: [unclosed\n", encoding="utf-8")
    with pytest.raises(ManifestError):
        load_manifest_file(path)
