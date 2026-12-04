# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for backup create/read/diff."""

from __future__ import annotations

import pytest

from prnreset.core.backup import (
    Backup,
    BackupError,
    create_backup,
    default_backup_name,
    diff_payloads,
)


def _backup(payload: bytes = b"\x00\x01\x02\x03") -> Backup:
    return create_backup(
        payload,
        manifest_id="test.model",
        display_name="Test Model",
        device_key="usb:04b8:0106",
        device_description="Test Printer",
        tool_version="0.1.0",
    )


def test_backup_roundtrip(tmp_path) -> None:
    original = _backup()
    path = tmp_path / "test.prnbak"
    original.write(path)

    loaded = Backup.read(path)
    assert loaded.payload == original.payload
    assert loaded.header.manifest_id == "test.model"
    assert loaded.verify()


def test_backup_detects_corruption(tmp_path) -> None:
    backup = _backup()
    path = tmp_path / "test.prnbak"
    backup.write(path)

    data = bytearray(path.read_bytes())
    data[-1] ^= 0xFF
    path.write_bytes(bytes(data))

    loaded = Backup.read(path)
    assert not loaded.verify()


def test_backup_rejects_bad_magic(tmp_path) -> None:
    path = tmp_path / "bad.prnbak"
    path.write_bytes(b"NOTABACKUP" + b"\x00" * 100)
    with pytest.raises(BackupError, match="bad magic"):
        Backup.read(path)


def test_backup_rejects_short_file(tmp_path) -> None:
    path = tmp_path / "short.prnbak"
    path.write_bytes(b"PR")
    with pytest.raises(BackupError, match="too short"):
        Backup.read(path)


def test_diff_detects_change() -> None:
    report = diff_payloads(b"\x00\x01\x02", b"\x00\x09\x02")
    assert not report.identical
    assert report.changed_count == 1
    assert report.changed[0].offset == 1
    assert report.changed[0].before == 1
    assert report.changed[0].after == 9


def test_diff_identical() -> None:
    report = diff_payloads(b"abc", b"abc")
    assert report.identical
    assert report.changed_count == 0


def test_diff_handles_length_change() -> None:
    report = diff_payloads(b"abc", b"abcd")
    assert report.changed_count == 1
    assert report.changed[0].offset == 3


def test_backup_roundtrip_records_firmware_and_event(tmp_path) -> None:
    backup = create_backup(
        b"\x00\x01",
        manifest_id="test.model",
        display_name="Test Model",
        device_key="usb:04b8:0106",
        device_description="Test Printer",
        tool_version="0.1.0",
        firmware_version="1.23A",
        event="pre-firmware",
        label="Before update",
    )
    path = tmp_path / "dated.prnbak"
    backup.write(path)

    loaded = Backup.read(path)

    assert loaded.header.firmware_version == "1.23A"
    assert loaded.header.event == "pre-firmware"
    assert loaded.header.label == "Before update"


def test_default_backup_name_is_filesafe() -> None:
    name = default_backup_name("epson.et-2750", "usb:04b8:0106")
    assert "/" not in name
    assert ":" not in name
    assert name.endswith(".prnbak")


def test_default_backup_name_can_show_the_event() -> None:
    name = default_backup_name("epson.et-2750", "usb:04b8:0106", event="pre-firmware")
    assert name.startswith("pre-firmware_")
