# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Safety policy.

This module is the reason the project can be shipped to end users. Every
mutating operation goes through :class:`SafetyPolicy`, which enforces:

* dry-run by default (writes are simulated unless explicitly armed),
* a verified backup must exist for the *same device* before any write,
* unverified community recipes require an extra explicit acknowledgement,
* an audit trail is recorded for every decision.

The policy object is intentionally boring and synchronous: it must be trivially
auditable by a reviewer.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Protocol

from prnreset.core.audit import AuditLog
from prnreset.core.models import PrinterManifest


class RiskLevel(enum.IntEnum):
    """Ordered severity. Higher means more dangerous."""

    NONE = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


class SafetyError(RuntimeError):
    """Raised when an operation is refused by the policy."""

    def __init__(self, message: str, *, code: str = "refused") -> None:
        super().__init__(message)
        self.code = code


class Confirmation(Protocol):
    """UI callback used to ask the operator to approve a risky step."""

    def __call__(self, *, title: str, body: str, risk: RiskLevel) -> bool: ...


@dataclass(frozen=True)
class WriteRequest:
    """Describes one pending mutation."""

    manifest: PrinterManifest
    counter_ids: tuple[str, ...]
    device_key: str
    target_description: str
    has_backup: bool
    recipe_verified: bool
    physical_part_replaced: bool = False
    on_leased_or_shared_device: bool = False
    #: ``False`` when the backup was taken from another printer than the
    #: one being written. Such a backup cannot restore this machine, so it
    #: does not count as the mandatory backup.
    backup_matches_device: bool = True
    #: The operator confirmed that they own the leased or shared printer,
    #: or that its owner agreed to the reset.
    owner_consent: bool = False


@dataclass(frozen=True)
class RestoreRequest:
    """Describes a restore of a dated maintenance-memory backup."""

    device_key: str
    target_description: str
    backup_date: str
    backup_model: str
    backup_device: str
    backup_verified: bool
    same_device: bool
    physical_part_replaced: bool = False
    allow_foreign: bool = False


@dataclass(frozen=True)
class FirmwareFlashRequest:
    """Describes a firmware image the operator wants to send."""

    device_key: str
    target_description: str
    image_name: str
    sha256: str
    verified: bool


@dataclass
class SafetyPolicy:
    """Mutable arming state of the application."""

    dry_run: bool = True
    require_backup: bool = True
    require_confirmation: bool = True
    allow_unverified_recipes: bool = False
    confirmation: Confirmation | None = None
    audit: AuditLog | None = None
    _armed_for: str | None = field(default=None, init=False, repr=False)

    # ------------------------------------------------------------------ risk

    def assess(self, request: WriteRequest) -> RiskLevel:
        """Compute the risk of a write request."""
        if not request.manifest.counters:
            return RiskLevel.NONE

        risk = RiskLevel.LOW

        # Writing a counter without having replaced the physical part is the
        # classic way to destroy an inkjet: the printer keeps printing until
        # the ink overflows the absorber.
        if not request.physical_part_replaced and any(
            c.kind.value in ("eeprom", "flash") for c in request.manifest.counters
        ):
            risk = max(risk, RiskLevel.HIGH)

        if not request.recipe_verified:
            risk = max(risk, RiskLevel.MEDIUM)

        if request.on_leased_or_shared_device:
            risk = max(risk, RiskLevel.HIGH)

        if not request.has_backup:
            risk = max(risk, RiskLevel.CRITICAL)

        return risk

    # --------------------------------------------------------------- guards

    def check_write(self, request: WriteRequest) -> RiskLevel:
        """Validate a write request or raise :class:`SafetyError`."""
        if not request.counter_ids:
            raise SafetyError("no counter selected", code="empty_selection")

        unknown = [cid for cid in request.counter_ids if request.manifest.counter(cid) is None]
        if unknown:
            raise SafetyError(f"unknown counter(s): {', '.join(unknown)}", code="unknown_counter")

        not_writable = [
            cid
            for cid in request.counter_ids
            if not ((counter := request.manifest.counter(cid)) is not None and counter.writable)
        ]
        if not_writable:
            raise SafetyError(
                f"counter(s) not writable: {', '.join(not_writable)}", code="not_writable"
            )

        if self.require_backup and not request.has_backup:
            raise SafetyError(
                "a verified backup of this device is required before writing",
                code="backup_required",
            )

        if self.require_backup and not request.backup_matches_device:
            raise SafetyError(
                "the backup was taken from another printer; take a backup of "
                "this device before writing",
                code="backup_foreign",
            )

        # A live write is only allowed on the device live mode was armed
        # for. A dry run writes nothing and needs no arming.
        if not self.dry_run:
            self.require_armed(request.device_key)

        if not request.recipe_verified and not self.allow_unverified_recipes:
            raise SafetyError(
                "this recipe is not verified by the community; enable "
                "'allow unverified recipes' to proceed at your own risk",
                code="unverified_recipe",
            )

        risk = self.assess(request)
        if risk >= RiskLevel.HIGH and not request.physical_part_replaced:
            raise SafetyError(
                "high-risk operation refused: the physical consumable (pad/tank/kit) "
                "must be replaced first",
                code="physical_part_required",
            )

        if request.on_leased_or_shared_device and not request.owner_consent:
            raise SafetyError(
                "this printer is leased or shared: its counters may be a billing "
                "instrument; confirm that you own it or that its owner agreed",
                code="owner_consent_required",
            )

        if self.require_confirmation:
            if self.confirmation is None:
                raise SafetyError("no confirmation handler configured", code="no_confirmation")
            body = self._render_body(request, risk)
            approved = self.confirmation(title="Confirm maintenance write", body=body, risk=risk)
            if not approved:
                raise SafetyError("operation declined by the operator", code="declined")

        self._audit(request, risk, "approved")
        return risk

    def check_restore(self, request: RestoreRequest) -> RiskLevel:
        """Validate a maintenance-memory restore, or raise.

        A restore is a write of a whole dated image, so it is stricter than a
        single counter: live mode must be armed for *this* machine, the file
        must verify, and a backup taken from another machine needs an
        explicit opt-in. The confirmation is never skipped.
        """
        self.require_armed(request.device_key)
        if not request.backup_verified:
            raise SafetyError(
                "the backup is corrupted: its checksum does not match",
                code="backup_corrupted",
            )
        if not request.same_device and not request.allow_foreign:
            raise SafetyError(
                "this backup was taken from another printer; enable "
                "'restore on another machine' only when you mean it",
                code="foreign_backup",
            )

        risk = RiskLevel.HIGH if request.same_device else RiskLevel.CRITICAL
        if self.require_confirmation:
            if self.confirmation is None:
                raise SafetyError("no confirmation handler configured", code="no_confirmation")
            body = self._render_restore_body(request, risk)
            if not self.confirmation(
                title="Confirm maintenance-memory restore",
                body=body,
                risk=risk,
            ):
                raise SafetyError("operation declined by the operator", code="declined")
        if self.audit is not None:
            self.audit.record(
                action="restore_check",
                outcome="approved",
                device_key=request.device_key,
                details={
                    "backup_date": request.backup_date,
                    "backup_model": request.backup_model,
                    "backup_device": request.backup_device,
                    "same_device": request.same_device,
                    "risk": risk.name,
                },
            )
        return risk

    def check_firmware_flash(self, request: FirmwareFlashRequest) -> RiskLevel:
        """Validate a firmware image before it is sent, or raise.

        No bundled driver implements flashing, so this is only used by a
        future model profile that declares a real protocol. The checks are
        still here so that such a profile cannot bypass them.
        """
        self.require_armed(request.device_key)
        if not request.verified:
            raise SafetyError(
                "the firmware hash has not been verified; refusing to flash",
                code="firmware_unverified",
            )
        if self.require_confirmation:
            if self.confirmation is None:
                raise SafetyError("no confirmation handler configured", code="no_confirmation")
            body = "\n".join(
                [
                    f"Target: {request.target_description}",
                    f"Image: {request.image_name}",
                    f"SHA-256: {request.sha256}",
                    "Risk: CRITICAL",
                    "",
                    "A firmware write is irreversible if power is lost.",
                    "The printer must be on mains power and must not be interrupted.",
                ]
            )
            if not self.confirmation(
                title="Confirm firmware flash",
                body=body,
                risk=RiskLevel.CRITICAL,
            ):
                raise SafetyError("operation declined by the operator", code="declined")
        if self.audit is not None:
            self.audit.record(
                action="firmware_flash_check",
                outcome="approved",
                device_key=request.device_key,
                details={
                    "image": request.image_name,
                    "sha256": request.sha256,
                    "risk": RiskLevel.CRITICAL.name,
                },
            )
        return RiskLevel.CRITICAL

    def _render_restore_body(self, request: RestoreRequest, risk: RiskLevel) -> str:
        lines = [
            f"Target: {request.target_description}",
            f"Backup: {request.backup_date}",
            f"Backup model: {request.backup_model}",
            f"Backup taken from: {request.backup_device}",
            f"Same device: {'yes' if request.same_device else 'NO'}",
            f"Risk: {risk.name}",
            "",
            "This writes the tracked maintenance memory of the printer.",
            "A dated safety backup is taken automatically before the write.",
            "If the backup comes from another machine, the counters and the",
            "serial-linked state may not describe this printer.",
        ]
        return "\n".join(lines)

    def _render_body(self, request: WriteRequest, risk: RiskLevel) -> str:
        lines = [
            f"Model: {request.manifest.display_name}",
            f"Target: {request.target_description}",
            f"Counters: {', '.join(request.counter_ids)}",
            f"Risk: {risk.name}",
            "",
            "The printer will be reset to its factory counter values.",
            "This does NOT replace the physical pad, tank or maintenance kit.",
            "Continuing without replacing the part can permanently damage the printer.",
        ]
        return "\n".join(lines)

    def _audit(self, request: WriteRequest, risk: RiskLevel, outcome: str) -> None:
        if self.audit is None:
            return
        self.audit.record(
            action="write_check",
            outcome=outcome,
            device_key=request.device_key,
            manifest_id=request.manifest.id,
            details={
                "counters": list(request.counter_ids),
                "risk": risk.name,
                "dry_run": self.dry_run,
                "verified_recipe": request.recipe_verified,
                "physical_part_replaced": request.physical_part_replaced,
                "leased_or_shared": request.on_leased_or_shared_device,
                "owner_consent": request.owner_consent,
            },
        )

    # -------------------------------------------------------------- arming

    def arm(self, device_key: str) -> None:
        """Arm live-write mode for one specific device.

        Arming is scoped: connecting to another printer disarms it. This avoids
        the "I forgot dry-run was on" and "I armed it for a different machine"
        classes of accidents.
        """
        self._armed_for = device_key
        self.dry_run = False

    def disarm(self) -> None:
        self._armed_for = None
        self.dry_run = True

    def is_armed_for(self, device_key: str) -> bool:
        return self._armed_for == device_key and not self.dry_run

    def require_armed(self, device_key: str) -> None:
        if not self.is_armed_for(device_key):
            raise SafetyError("live write mode is not armed for this device", code="not_armed")
