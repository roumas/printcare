# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the per-machine maintenance journal."""

from __future__ import annotations

import json

from prnreset.core.journal import PrinterJournal, reference_slug


def test_reference_slug_is_filesystem_safe() -> None:
    assert reference_slug("Epson ET-2750 / SN:12 34") == "Epson_ET-2750_SN_12_34"
    assert reference_slug("") == "printer"


def test_a_machine_keeps_one_reference_across_addresses(tmp_path) -> None:
    journal = PrinterJournal(tmp_path)

    first = journal.record(
        kind="connect",
        summary="first",
        manifest_id="epson.et-2750",
        model="ET-2750",
        serial="SN123",
        device_key="usb:1",
    )
    second = journal.record(
        kind="connect",
        summary="second",
        manifest_id="epson.et-2750",
        model="ET-2750",
        serial="SN123",
        device_key="snmp:192.0.2.4",
    )

    assert first.iso
    machines = journal.machines()
    assert len(machines) == 1
    assert machines[0].serial == "SN123"
    assert machines[0].event_count == 2
    assert len(journal.entries(machines[0].reference)) == 2
    assert machines[0].reference == journal.reference_for(
        manifest_id="epson.et-2750",
        model="ET-2750",
        serial="SN123",
        device_key="snmp:192.0.2.4",
    )
    assert second.summary == "second"


def test_a_machine_without_a_serial_is_keyed_by_device(tmp_path) -> None:
    journal = PrinterJournal(tmp_path)
    journal.record(
        kind="backup",
        summary="image",
        manifest_id="lexmark.cx510de",
        model="CX510de",
        device_key="tcp:192.0.2.9",
    )

    reference = journal.reference_for(
        manifest_id="lexmark.cx510de",
        model="CX510de",
        device_key="tcp:192.0.2.9",
    )
    assert journal.record_for(reference) is not None
    assert journal.record_for(reference).model == "CX510de"


def test_entries_are_kept_in_chronological_order(tmp_path) -> None:
    journal = PrinterJournal(tmp_path)
    for index in range(3):
        journal.record(
            kind="backup",
            summary=f"image {index}",
            manifest_id="epson.et-2750",
            model="ET-2750",
            device_key="usb:1",
        )

    reference = journal.machines()[0].reference
    summaries = [entry.summary for entry in journal.entries(reference)]
    assert summaries == ["image 0", "image 1", "image 2"]
    assert [entry.summary for entry in journal.entries(reference, limit=2)] == [
        "image 1",
        "image 2",
    ]


def test_a_machine_photo_is_copied_replaced_and_removed(tmp_path) -> None:
    journal = PrinterJournal(tmp_path / "journal")
    journal.record(
        kind="connect",
        summary="first",
        manifest_id="epson.xp-700",
        model="XP-700",
        device_key="tcp:192.0.2.9",
    )
    reference = journal.machines()[0].reference

    first = tmp_path / "first.png"
    first.write_bytes(b"\x89PNG\r\n\x1a\nold")
    first_copy = journal.set_photo(reference, first)

    assert first_copy.is_file()
    assert journal.photo_file(reference) == first_copy
    assert journal.record_for(reference).photo == first_copy.name

    second = tmp_path / "second.jpg"
    second.write_bytes(b"\xff\xd8\xffsecond")
    second_copy = journal.set_photo(reference, second)

    assert second_copy.is_file()
    assert not first_copy.exists(), "the replaced photo was left behind"
    assert journal.photo_file(reference) == second_copy

    journal.clear_photo(reference)
    assert journal.photo_file(reference) is None
    assert not second_copy.exists()


def test_a_photo_rejects_an_unsupported_format(tmp_path) -> None:
    import pytest

    journal = PrinterJournal(tmp_path / "journal")
    journal.record(kind="connect", summary="first", model="XP-700", device_key="usb:1")
    reference = journal.machines()[0].reference
    source = tmp_path / "payload.exe"
    source.write_bytes(b"MZ")

    with pytest.raises(ValueError, match="unsupported image format"):
        journal.set_photo(reference, source)


def test_export_writes_json_and_csv(tmp_path) -> None:
    journal = PrinterJournal(tmp_path / "journal")
    journal.record(
        kind="firmware_update",
        summary="Firmware A → B",
        manifest_id="epson.et-2750",
        model="ET-2750",
        serial="SN123",
        device_key="usb:1",
        firmware="B",
        details={"before": "A", "after": "B"},
    )
    reference = journal.machines()[0].reference

    json_path = journal.export_json(reference, tmp_path / "export.json")
    document = json.loads(json_path.read_text(encoding="utf-8"))
    assert document["machine"]["serial"] == "SN123"
    assert document["events"][0]["kind"] == "firmware_update"

    csv_path = journal.export_csv(reference, tmp_path / "export.csv")
    text = csv_path.read_text(encoding="utf-8")
    assert "numero_serie" in text
    assert "SN123" in text
    assert "firmware_update" in text
