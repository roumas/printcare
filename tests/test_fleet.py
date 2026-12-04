# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the fleet of registered printers."""

from __future__ import annotations

import json

import pytest

from prnreset.core.fleet import Fleet, FleetError, slugify


def test_slugify_makes_a_readable_folder_name() -> None:
    assert slugify("Epson ET-2750 (atelier)") == "epson-et-2750-atelier"
    assert slugify("Imprimante été") == "imprimante-ete"
    assert slugify("   ") == "imprimante"


def test_register_creates_the_folder_and_the_record(tmp_path) -> None:
    fleet = Fleet(tmp_path)
    printer = fleet.register(
        "ET-2750 Atelier", brand="epson", model="ET-2750", device_key="usb:04b8:1234"
    )

    folder = tmp_path / printer.slug
    assert (folder / "printer.json").is_file()
    assert (folder / "backups").is_dir()
    data = json.loads((folder / "printer.json").read_text(encoding="utf-8"))
    assert data["name"] == "ET-2750 Atelier"
    assert fleet.find_by_device("usb:04b8:1234") == printer


def test_two_printers_with_the_same_name_get_two_folders(tmp_path) -> None:
    fleet = Fleet(tmp_path)
    first = fleet.register("Bureau")
    second = fleet.register("Bureau")
    assert first.slug != second.slug
    assert len(fleet.printers()) == 2


def test_a_printer_needs_a_name(tmp_path) -> None:
    with pytest.raises(FleetError):
        Fleet(tmp_path).register("  ")


def test_update_keeps_the_folder(tmp_path) -> None:
    fleet = Fleet(tmp_path)
    printer = fleet.register("Accueil")
    printer.location = "Rez-de-chaussée"
    fleet.update(printer)
    assert fleet.get(printer.slug).location == "Rez-de-chaussée"


def test_backups_are_filed_in_the_printer_folder(tmp_path) -> None:
    fleet = Fleet(tmp_path / "fleet")
    printer = fleet.register("Accueil")
    source = tmp_path / "dump.prnbak"
    source.write_bytes(b"payload")

    copy = fleet.add_backup(printer.slug, source)

    assert copy.parent == tmp_path / "fleet" / printer.slug / "backups"
    assert copy.read_bytes() == b"payload"
    assert source.exists()
    assert fleet.backups(printer.slug) == [copy]


def test_forget_archives_instead_of_deleting(tmp_path) -> None:
    fleet = Fleet(tmp_path)
    printer = fleet.register("Accueil")
    archived = fleet.forget(printer.slug)

    assert fleet.printers() == []
    assert (archived / "printer.json").is_file()
    assert archived.parent.name == "_archives"


def test_a_broken_record_is_skipped(tmp_path) -> None:
    fleet = Fleet(tmp_path)
    fleet.register("Accueil")
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "printer.json").write_text("{not json", encoding="utf-8")
    assert [p.name for p in fleet.printers()] == ["Accueil"]


def test_a_photo_is_copied_into_the_printer_folder(tmp_path) -> None:
    fleet = Fleet(tmp_path / "fleet")
    printer = fleet.register("Accueil")
    picture = tmp_path / "IMG_0042.JPG"
    picture.write_bytes(b"\xff\xd8 fake jpeg")

    target = fleet.set_photo(printer, picture)

    assert target.name == "photo.jpg"
    assert fleet.get(printer.slug).photo == "photo.jpg"
    assert fleet.photo_file(fleet.get(printer.slug)) == target

    # A new picture replaces the old one, whatever its format.
    png = tmp_path / "new.png"
    png.write_bytes(b"\x89PNG fake")
    fleet.set_photo(printer, png)
    assert sorted(p.name for p in (tmp_path / "fleet" / printer.slug).glob("photo.*")) == [
        "photo.png"
    ]


def test_a_photo_must_be_a_picture(tmp_path) -> None:
    fleet = Fleet(tmp_path / "fleet")
    printer = fleet.register("Accueil")
    other = tmp_path / "virus.exe"
    other.write_bytes(b"MZ")
    with pytest.raises(FleetError):
        fleet.set_photo(printer, other)


def test_documents_are_filed_and_listed_sheet_first(tmp_path) -> None:
    fleet = Fleet(tmp_path / "fleet")
    printer = fleet.register("Accueil")
    manual = tmp_path / "Manuel utilisateur.pdf"
    manual.write_bytes(b"%PDF-1.4")
    fleet.add_document(printer.slug, manual)
    (fleet.documentation_folder(printer.slug) / "Fiche technique.pdf").write_bytes(b"%PDF")

    names = [p.name for p in fleet.documents(printer.slug)]
    assert names == ["Fiche technique.pdf", "Manuel utilisateur.pdf"]


def test_export_zip_packs_the_whole_folder(tmp_path) -> None:
    import zipfile

    fleet = Fleet(tmp_path / "fleet")
    printer = fleet.register("Accueil")
    dump = tmp_path / "dump.prnbak"
    dump.write_bytes(b"payload")
    fleet.add_backup(printer.slug, dump)

    archive = fleet.export_zip(printer.slug, tmp_path / "exports")

    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
    assert f"{printer.slug}/printer.json" in names
    assert f"{printer.slug}/backups/dump.prnbak" in names
