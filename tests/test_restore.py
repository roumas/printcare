# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for restoring a dated maintenance-memory backup."""

from __future__ import annotations

import pytest

from fakes import FakeEpsonPrinter
from prnreset.core.audit import AuditLog
from prnreset.core.backup import create_backup
from prnreset.core.discovery import DiscoveredDevice
from prnreset.core.driver import get_driver
from prnreset.core.journal import PrinterJournal
from prnreset.core.manifest import build_registry
from prnreset.core.safety import RestoreRequest, SafetyError, SafetyPolicy
from prnreset.core.session import PrinterSession

DEVICE = DiscoveredDevice(
    kind="usbprint",
    identifier="fake",
    description="Fake Epson ET-2750",
)
DEVICE_KEY = DEVICE.device_key


def _policy(tmp_path, *, allow: bool = True) -> SafetyPolicy:
    policy = SafetyPolicy(audit=AuditLog(tmp_path / "audit.jsonl"))
    policy.confirmation = lambda **_kwargs: allow
    return policy


def _request(**overrides) -> RestoreRequest:
    values = {
        "device_key": DEVICE_KEY,
        "target_description": DEVICE.description,
        "backup_date": "2026-01-02T03:04:05",
        "backup_model": "Epson ET-2750",
        "backup_device": DEVICE.description,
        "backup_verified": True,
        "same_device": True,
    }
    values.update(overrides)
    return RestoreRequest(**values)


def test_restore_requires_live_mode_armed_for_the_machine(tmp_path) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(SafetyError) as raised:
        policy.check_restore(_request())

    assert raised.value.code == "not_armed"


def test_restore_refuses_a_corrupted_backup(tmp_path) -> None:
    policy = _policy(tmp_path)
    policy.arm(DEVICE_KEY)

    with pytest.raises(SafetyError) as raised:
        policy.check_restore(_request(backup_verified=False))

    assert raised.value.code == "backup_corrupted"


def test_restore_refuses_a_foreign_backup_without_opt_in(tmp_path) -> None:
    policy = _policy(tmp_path)
    policy.arm(DEVICE_KEY)

    with pytest.raises(SafetyError) as raised:
        policy.check_restore(_request(same_device=False))

    assert raised.value.code == "foreign_backup"


def test_restore_accepts_a_foreign_backup_with_opt_in(tmp_path) -> None:
    policy = _policy(tmp_path)
    policy.arm(DEVICE_KEY)

    risk = policy.check_restore(_request(same_device=False, allow_foreign=True))

    assert risk.name == "CRITICAL"


def test_restore_is_refused_when_the_operator_declines(tmp_path) -> None:
    policy = _policy(tmp_path, allow=False)
    policy.arm(DEVICE_KEY)

    with pytest.raises(SafetyError) as raised:
        policy.check_restore(_request())

    assert raised.value.code == "declined"


def test_session_restore_writes_and_journals_the_operation(tmp_path, monkeypatch) -> None:
    from prnreset.core import session as session_module

    monkeypatch.setattr(session_module, "backups_dir", lambda: tmp_path / "backups")

    manifest = build_registry().require("epson.et-2750")
    driver = get_driver(manifest)
    printer = FakeEpsonPrinter(
        model="ET-2750",
        cells={address: 0x11 for address in range(28, 56)},
    )
    payload = bytearray(driver.read_storage(printer))
    base = driver.storage_base()
    payload[47 - base] = 0x22
    backup = create_backup(
        bytes(payload),
        manifest_id=manifest.id,
        display_name=manifest.display_name,
        device_key=DEVICE_KEY,
        device_description=DEVICE.description,
        tool_version="test",
        firmware_version="A",
        event="backup",
        extra={"base": base},
    )

    journal = PrinterJournal(tmp_path / "journal")
    policy = _policy(tmp_path)
    policy.arm(DEVICE_KEY)
    session = PrinterSession(
        device=DEVICE,
        manifest=manifest,
        driver=driver,
        transport=printer,
        policy=policy,
        journal=journal,
    )

    outcome = session.restore_backup(backup)

    assert outcome.applied, outcome.message
    assert printer.cells[47] == 0x22
    assert outcome.written_count >= 1
    assert outcome.failed_count == 0
    assert outcome.pre_backup_path
    assert (tmp_path / "backups").exists()

    entries = journal.entries(journal.machines()[0].reference)
    kinds = [entry.kind for entry in entries]
    assert "backup" in kinds
    assert "restore" in kinds
    restore_entry = next(entry for entry in entries if entry.kind == "restore")
    assert restore_entry.details["written"] >= 1
    assert restore_entry.details["backup_date"]
