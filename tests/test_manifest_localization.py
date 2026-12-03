# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests that catch localisation mistakes in the manifests.

These tests exist because a real bug slipped through: the service-mode steps
were written as a flat list of ``{"fr": ...}`` and ``{"en": ...}`` entries,
which made the UI render the French *and* the English instructions one after
the other.
"""

from __future__ import annotations

import pytest

from prnreset.core import i18n
from prnreset.core.manifest import build_registry


@pytest.fixture
def registry():
    return build_registry()


def test_every_localized_field_has_both_languages(registry) -> None:
    for manifest in registry.all():
        for counter in manifest.counters:
            assert "fr" in counter.label, f"{manifest.id}/{counter.id}: missing fr label"
            assert "en" in counter.label, f"{manifest.id}/{counter.id}: missing en label"


def test_service_mode_steps_are_translations_not_a_flat_list(
    registry,
) -> None:
    """Each step must carry both languages in a single mapping.

    A flat list of one-language mappings renders both languages in sequence.
    """
    for manifest in registry.all():
        for index, step in enumerate(manifest.service_mode.steps):
            assert "fr" in step, f"{manifest.id}: step {index} has no fr"
            assert "en" in step, f"{manifest.id}: step {index} has no en"
            assert step["fr"] != step["en"], f"{manifest.id}: step {index} is not translated"


def test_service_mode_steps_render_in_one_language(registry) -> None:
    i18n.set_language("fr")
    try:
        for manifest in registry.all():
            for step in manifest.service_mode.steps:
                rendered = manifest.localized(step, "fr")
                assert rendered == step["fr"]
                # The English text must not leak into the French rendering.
                assert rendered != step["en"]
    finally:
        i18n.set_language("en")


def test_notes_are_localized(registry) -> None:
    for manifest in registry.all():
        for note in manifest.notes:
            assert "fr" in note, f"{manifest.id}: note without fr"
            assert "en" in note, f"{manifest.id}: note without en"


def test_protocol_notes_are_localized(registry) -> None:
    for manifest in registry.all():
        for note in manifest.protocol.notes:
            assert "fr" in note, f"{manifest.id}: protocol note without fr"
            assert "en" in note, f"{manifest.id}: protocol note without en"
            assert note["fr"].strip(), f"{manifest.id}: empty protocol note"


def test_every_manifest_declares_a_display_name(registry) -> None:
    for manifest in registry.all():
        assert manifest.display_name.strip()
        assert manifest.brand.strip()
        assert manifest.model.strip()


def test_every_manifest_has_at_least_one_counter(registry) -> None:
    for manifest in registry.all():
        if manifest.id == "epson.generic":
            # The placeholder manifest is a deliberate exception: it stands
            # for "the model is not known yet", and the real manifest is
            # loaded when the printer identifies itself.
            assert manifest.counters == ()
            continue
        assert manifest.counters, f"{manifest.id} declares no counter"


def test_writable_counters_have_a_threshold_or_a_note(registry) -> None:
    """A writable counter without a threshold gives the user no warning."""
    for manifest in registry.all():
        for counter in manifest.writable_counters:
            assert counter.threshold is not None or counter.description, (
                f"{manifest.id}/{counter.id}: writable counter without threshold or description"
            )
