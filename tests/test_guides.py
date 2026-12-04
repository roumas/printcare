# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the maintenance guides."""

from __future__ import annotations

from prnreset.core.guides import PRINTER_TYPES, guides, guides_for, printer_type


def test_every_guide_is_complete_in_both_languages() -> None:
    from prnreset.ui.widgets.guide_anim import ANIMATIONS

    all_guides = guides()
    assert len(all_guides) >= 8
    for guide in all_guides:
        assert set(guide.types) <= set(PRINTER_TYPES)
        assert guide.animation in ANIMATIONS, guide.id
        assert guide.steps, guide.id
        for lang in ("fr", "en"):
            assert guide.title.get(lang), (guide.id, lang)
            assert guide.summary.get(lang), (guide.id, lang)
            for step in guide.steps:
                assert step.title.get(lang) and step.text.get(lang), (guide.id, lang)
            for warning in guide.warnings:
                assert warning.get(lang), (guide.id, lang)
        for index in range(len(guide.steps)):
            assert guide.step_animation(index) in ANIMATIONS


def test_guides_are_filtered_by_printer_type() -> None:
    inkjet = {g.id for g in guides_for("inkjet")}
    laser = {g.id for g in guides_for("laser")}
    assert "head_cleaning" in inkjet and "head_cleaning" not in laser
    assert "toner_drum" in laser and "toner_drum" not in inkjet
    assert "paper_jam" in inkjet & laser
    assert len(guides_for(None)) == len(guides())


def test_printer_type_from_brand() -> None:
    assert printer_type("Epson") == "inkjet"
    assert printer_type("lexmark") == "laser"


def test_head_cleaning_warns_about_the_waste_pads() -> None:
    guide = next(g for g in guides() if g.id == "head_cleaning")
    assert any("tampons" in w["fr"] for w in guide.warnings)
    assert "EcoTank" in guide.brand_tip("EPSON", "fr")
    assert guide.brand_tip("acme", "fr") == ""
