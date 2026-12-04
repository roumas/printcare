# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the printable intervention report."""

from __future__ import annotations

import html

from prnreset.core import i18n
from prnreset.core.journal import JournalEntry, PrinterRecord
from prnreset.core.report import build_report_html, report_filename, summarize


def _entry(kind: str, summary: str, **details) -> JournalEntry:
    return JournalEntry(
        timestamp=1_700_000_000.0,
        iso="2026-01-02T03:04:05",
        kind=kind,
        summary=summary,
        model="ET-2750",
        serial="SN123",
        firmware=details.get("firmware", ""),
        details=details,
    )


def test_summarize_counts_the_events() -> None:
    summary = summarize(
        [
            _entry("backup", "one"),
            _entry("backup", "two"),
            _entry("restore", "three"),
            _entry("reset", "four"),
            _entry("firmware_update", "five", before="A", after="B"),
            _entry("connect", "six"),
        ]
    )

    assert summary.total == 6
    assert summary.backups == 2
    assert summary.restores == 1
    assert summary.resets == 1
    assert summary.firmware_updates == 1


def test_the_report_contains_identity_history_and_signatures() -> None:
    previous = i18n.current_language()
    i18n.set_language("fr")
    try:
        record = PrinterRecord(
            reference="ET-2750-SN123",
            manifest_id="epson.et-2750",
            model="ET-2750",
            serial="SN123",
            device_key="usb:1",
            firmware="B",
            first_seen=1_700_000_000.0,
            last_seen=1_700_000_100.0,
            event_count=3,
        )
        entries = [
            _entry("backup", "Sauvegarde du jour", firmware="A"),
            _entry("firmware_update", "Firmware A → B", before="A", after="B", sha256="abc"),
            _entry("restore", "Restauration de la sauvegarde", firmware="B"),
        ]

        document = build_report_html(record, entries, generated=1_700_000_200.0)
    finally:
        i18n.set_language(previous)

    assert "Rapport d'intervention" in html.unescape(document)
    assert "SN123" in document
    assert "Firmware A → B" in document
    assert "abc" in document
    assert "Technicien" in document
    assert "Client" in document
    assert "Sauvegarde du jour" in document


def test_the_report_says_when_there_is_no_firmware_update() -> None:
    previous = i18n.current_language()
    i18n.set_language("fr")
    try:
        record = PrinterRecord(reference="ref", model="ET-2750")
        document = build_report_html(record, [])
    finally:
        i18n.set_language(previous)

    assert "Aucune mise à jour firmware" in document
    assert "Aucun événement" in document


def test_the_report_filename_is_dated_and_safe() -> None:
    record = PrinterRecord(reference="ET-2750/SN 123")

    name = report_filename(record)

    assert name.startswith("rapport_ET-2750_SN_123_")
    assert name.endswith(".html")
