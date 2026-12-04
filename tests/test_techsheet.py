# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the French technical sheet."""

from __future__ import annotations

from html import escape

from prnreset.core.fleet import Fleet
from prnreset.core.manifest import build_registry
from prnreset.core.techsheet import build_techsheet_html, techsheet_filename


def test_the_sheet_describes_the_model_in_french(tmp_path) -> None:
    fleet = Fleet(tmp_path)
    printer = fleet.register(
        "Epson <bureau>",
        brand="epson",
        model="ET-2750",
        manifest_id="epson.et-2750",
        location="Accueil",
        notes="Tampon changé",
    )
    manifest = build_registry().require("epson.et-2750")
    knowledge = {
        "epson.err.0x01": {
            "title": {"fr": "Autre interface sélectionnée", "en": "Other interface"},
            "cause": {"fr": "Cause FR", "en": "Cause EN"},
            "solutions": [{"fr": "Solution FR", "en": "Solution EN"}],
        },
        "canon.err.1": {"title": {"fr": "Pas Epson"}},
    }

    html = build_techsheet_html(printer, manifest, knowledge=knowledge)

    assert "Fiche technique" in html
    assert escape("Compteur principal d'encre usagée") in html  # the French label
    assert "Main waste-ink counter" not in html
    assert "Autre interface sélectionnée" in html
    assert "Pas Epson" not in html
    assert "Epson &lt;bureau&gt;" in html  # escaped
    assert "Accueil" in html
    assert "ne remplace pas" in html
    assert "Entretien courant" in html
    assert "Nettoyer les têtes d" in html  # an inkjet guide, in French
    assert "toner" not in html.lower().split("entretien courant")[1].split("<h2>")[0]


def test_the_sheet_header_carries_the_logo(tmp_path) -> None:
    printer = Fleet(tmp_path).register("Atelier", brand="epson", model="ET-2750")
    assert "<img src='logo.png'" in build_techsheet_html(printer, None, logo_uri="logo.png")
    plain = build_techsheet_html(printer, None)
    assert "Print<span class='care'>Care</span>" in plain
    assert "logo.png" not in plain


def test_the_sheet_still_works_for_an_unknown_model(tmp_path) -> None:
    printer = Fleet(tmp_path).register("Inconnue", brand="acme", model="X1")
    html = build_techsheet_html(printer, None)
    assert "pas encore décrit" in html


def test_the_sheet_file_name_is_safe(tmp_path) -> None:
    printer = Fleet(tmp_path).register('Bureau: "2e" étage')
    name = techsheet_filename(printer)
    assert name.endswith(".pdf")
    assert not any(c in name for c in (":", '"', "/", "\\"))
