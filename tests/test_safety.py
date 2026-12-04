# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the safety policy.

These tests encode the guarantees the project makes to its users. If one of
them fails, the project is unsafe to ship.
"""

from __future__ import annotations

import pytest

from prnreset.core.models import (
    CounterKind,
    CounterSpec,
    PrinterManifest,
    WriteStrategy,
)
from prnreset.core.safety import RiskLevel, SafetyError, SafetyPolicy, WriteRequest


def _manifest(*, writable: bool = True, verified: bool = True) -> PrinterManifest:
    return PrinterManifest(
        id="test.model",
        brand="test",
        model="M",
        display_name="Test Model",
        verified=verified,
        counters=(
            CounterSpec(
                id="pad",
                label={"en": "Pad", "fr": "Tampon"},
                kind=CounterKind.EEPROM,
                offset=0,
                writable=writable,
                write_strategy=WriteStrategy.EEPROM_PATCH if writable else WriteStrategy.NONE,
                write_offset=0 if writable else None,
            ),
        ),
    )


def _request(**overrides) -> WriteRequest:
    defaults = {
        "manifest": _manifest(),
        "counter_ids": ("pad",),
        "device_key": "usb:04b8:0106",
        "target_description": "Test Printer",
        "has_backup": True,
        "recipe_verified": True,
        "physical_part_replaced": True,
        "on_leased_or_shared_device": False,
    }
    defaults.update(overrides)
    return WriteRequest(**defaults)


def test_dry_run_is_the_default() -> None:
    policy = SafetyPolicy()
    assert policy.dry_run is True


def test_write_refused_without_backup() -> None:
    policy = SafetyPolicy(confirmation=lambda **_: True)
    with pytest.raises(SafetyError, match="backup"):
        policy.check_write(_request(has_backup=False))


def test_write_refused_for_unverified_recipe() -> None:
    policy = SafetyPolicy(confirmation=lambda **_: True)
    with pytest.raises(SafetyError, match="not verified"):
        policy.check_write(_request(recipe_verified=False))


def test_unverified_recipe_allowed_when_explicitly_enabled() -> None:
    policy = SafetyPolicy(
        confirmation=lambda **_: True,
        allow_unverified_recipes=True,
    )
    risk = policy.check_write(_request(recipe_verified=False))
    assert risk >= RiskLevel.MEDIUM


def test_high_risk_refused_without_physical_replacement() -> None:
    policy = SafetyPolicy(confirmation=lambda **_: True)
    with pytest.raises(SafetyError, match="physical consumable"):
        policy.check_write(_request(physical_part_replaced=False))


def test_leased_device_is_high_risk() -> None:
    policy = SafetyPolicy(confirmation=lambda **_: True)
    risk = policy.check_write(_request(on_leased_or_shared_device=True, owner_consent=True))
    assert risk >= RiskLevel.HIGH


def test_unknown_counter_refused() -> None:
    policy = SafetyPolicy(confirmation=lambda **_: True)
    with pytest.raises(SafetyError, match="unknown counter"):
        policy.check_write(_request(counter_ids=("nope",)))


def test_non_writable_counter_refused() -> None:
    manifest = _manifest(writable=False)
    policy = SafetyPolicy(confirmation=lambda **_: True)
    with pytest.raises(SafetyError, match="not writable"):
        policy.check_write(_request(manifest=manifest))


def test_declined_confirmation_refuses() -> None:
    policy = SafetyPolicy(confirmation=lambda **_: False)
    with pytest.raises(SafetyError, match="declined"):
        policy.check_write(_request())


def test_arming_is_scoped_to_a_device() -> None:
    policy = SafetyPolicy()
    policy.arm("usb:04b8:0106")
    assert policy.is_armed_for("usb:04b8:0106")
    assert not policy.is_armed_for("usb:04b8:0107")
    policy.disarm()
    assert policy.dry_run is True


def test_require_armed_raises_when_not_armed() -> None:
    policy = SafetyPolicy()
    with pytest.raises(SafetyError, match="not armed"):
        policy.require_armed("usb:04b8:0106")


def test_audit_log_records_decisions(tmp_path) -> None:
    from prnreset.core.audit import AuditLog

    log = AuditLog(tmp_path / "audit.jsonl")
    policy = SafetyPolicy(audit=log, confirmation=lambda **_: True)
    policy.check_write(_request())

    entries = log.read()
    assert entries
    assert entries[-1].action == "write_check"
    assert entries[-1].outcome == "approved"


def test_live_write_refused_when_armed_for_another_device() -> None:
    policy = SafetyPolicy(confirmation=lambda **_: True)
    policy.arm("usb:04b8:9999")
    with pytest.raises(SafetyError, match="not armed") as info:
        policy.check_write(_request())
    assert info.value.code == "not_armed"


def test_live_write_allowed_when_armed_for_this_device() -> None:
    policy = SafetyPolicy(confirmation=lambda **_: True)
    policy.arm("usb:04b8:0106")
    assert policy.check_write(_request()) >= RiskLevel.LOW


def test_dry_run_needs_no_arming() -> None:
    policy = SafetyPolicy(confirmation=lambda **_: True)
    assert policy.dry_run
    policy.check_write(_request())


def test_backup_from_another_device_is_refused() -> None:
    policy = SafetyPolicy(confirmation=lambda **_: True)
    with pytest.raises(SafetyError, match="another printer") as info:
        policy.check_write(_request(backup_matches_device=False))
    assert info.value.code == "backup_foreign"


def test_leased_device_needs_owner_consent() -> None:
    policy = SafetyPolicy(confirmation=lambda **_: True)
    with pytest.raises(SafetyError) as info:
        policy.check_write(_request(on_leased_or_shared_device=True))
    assert info.value.code == "owner_consent_required"
