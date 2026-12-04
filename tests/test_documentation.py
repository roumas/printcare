# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for official and local printer documentation."""

from __future__ import annotations

import pytest

from prnreset.core.documentation import MachineDocuments, official_documents


def test_official_documents_match_a_known_model() -> None:
    documents = official_documents(
        brand="epson",
        model="XP-700 Series",
        manifest_id="epson.xp-700",
    )

    assert documents
    assert any("XP-700" in document.localized("fr") for document in documents)
    assert all(document.url.startswith("https://") for document in documents)


def test_official_documents_are_never_invented_for_an_unknown_model() -> None:
    assert official_documents(brand="epson", model="Imaginary 9000") == []
    assert official_documents(brand="unknown", model="XP-700") == []


def test_local_documents_are_copied_and_removed(tmp_path) -> None:
    library = MachineDocuments(tmp_path / "docs")
    source = tmp_path / "manual.pdf"
    source.write_bytes(b"%PDF-1.4\nmanual")

    target = library.add("XP-700-SN1", source)

    assert target.is_file()
    assert target.read_bytes() == source.read_bytes()
    assert library.list("XP-700-SN1") == [target]

    library.remove("XP-700-SN1", target)
    assert library.list("XP-700-SN1") == []


def test_a_duplicate_document_name_does_not_overwrite_the_first(tmp_path) -> None:
    library = MachineDocuments(tmp_path / "docs")
    first = tmp_path / "note.pdf"
    first.write_bytes(b"first")
    second_dir = tmp_path / "other"
    second_dir.mkdir()
    second = second_dir / "note.pdf"
    second.write_bytes(b"second")

    first_target = library.add("machine", first)
    second_target = library.add("machine", second)

    assert first_target != second_target
    assert first_target.read_bytes() == b"first"
    assert second_target.read_bytes() == b"second"


def test_a_document_outside_a_machine_folder_cannot_be_removed(tmp_path) -> None:
    library = MachineDocuments(tmp_path / "docs")
    outsider = tmp_path / "outside.pdf"
    outsider.write_bytes(b"keep me")

    with pytest.raises(ValueError, match="outside"):
        library.remove("machine", outsider)

    assert outsider.exists()


def test_a_document_rejects_an_executable(tmp_path) -> None:
    library = MachineDocuments(tmp_path / "docs")
    source = tmp_path / "setup.exe"
    source.write_bytes(b"MZ")

    with pytest.raises(ValueError, match="unsupported document format"):
        library.add("machine", source)
