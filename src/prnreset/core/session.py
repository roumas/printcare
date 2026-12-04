# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Session orchestration.

A :class:`PrinterSession` ties together: a manifest, a driver, a transport and
the safety policy. It is the object the GUI and the CLI both drive, and it is
the only place where a write can happen.
"""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from prnreset.core import i18n
from prnreset.core.backup import Backup, default_backup_name
from prnreset.core.discovery import DiscoveredDevice
from prnreset.core.driver import CounterReading, DetectionResult, Driver, WriteOutcome
from prnreset.core.epson_snmp import EpsonCtrlSnmpTransport
from prnreset.core.epson_status import InkLevel
from prnreset.core.epson_usage import UsageReading
from prnreset.core.epson_usb import EpsonCtrlUsbTransport
from prnreset.core.faults import FaultReport, read_faults
from prnreset.core.firmware import FirmwareInfo, firmware_info, verify_file
from prnreset.core.http import HttpTransport
from prnreset.core.journal import JournalEntry, PrinterJournal
from prnreset.core.models import CounterKind, CounterSpec, PrinterManifest
from prnreset.core.paths import backups_dir
from prnreset.core.plan import MaintenancePlan
from prnreset.core.restore import RestoreOutcome, RestoreResult
from prnreset.core.safety import (
    FirmwareFlashRequest,
    RestoreRequest,
    SafetyError,
    SafetyPolicy,
)
from prnreset.core.snmp import SnmpTransport
from prnreset.core.tcp import TcpTransport
from prnreset.core.transport import Transport, TransportError
from prnreset.core.usb import UsbTransport
from prnreset.version import __version__

__all__ = ["PrinterSession", "build_transport"]


def build_transport(
    device: DiscoveredDevice,
    manifest: PrinterManifest,
) -> Transport:
    """Create the transport matching a discovered device.

    Its traffic is journalled in memory for the developer console.
    """
    from prnreset.core.traffic import RecordingTransport

    label = device.description or device.device_key
    return RecordingTransport(_raw_transport(device, manifest), label)


def _raw_transport(
    device: DiscoveredDevice,
    manifest: PrinterManifest,
) -> Transport:
    if device.kind == "simulator":
        from prnreset.core.simulator import SimulatedEpsonPrinter

        return SimulatedEpsonPrinter(device.identifier)
    if device.kind == "usb":
        if manifest.brand.lower() == "epson":
            # Epson does not answer EPSON-CTRL on raw bulk endpoints: the
            # command travels on the IEEE 1284.4 channel of the Windows
            # USB printer interface, which needs no driver replacement.
            return EpsonCtrlUsbTransport(
                path=device.extra.get("path"),
                timeout=float(device.extra.get("timeout", 3.0)),
            )
        vid_text, _, pid_text = device.identifier.partition(":")
        vid = int(vid_text, 16)
        pid = int(pid_text, 16) if pid_text else None
        interface = manifest.usb.interface if manifest.usb else 0
        return UsbTransport(vid, pid, interface=interface)
    if device.kind in ("usbprint", "epson-usb"):
        return EpsonCtrlUsbTransport(
            path=device.extra.get("path"),
            timeout=float(device.extra.get("timeout", 3.0)),
        )
    if device.kind in ("snmp", "epson-snmp"):
        host, _, port_text = device.identifier.partition(":")
        port = int(port_text) if port_text else manifest.network.snmp_port
        if manifest.brand.lower() == "epson":
            # Epson does not answer EPSON-CTRL on raw bulk endpoints: the
            # command travels on the IEEE 1284.4 channel of the Windows
            # USB printer interface, or on SNMP, with the frame encoded
            # into an OID.
            return EpsonCtrlSnmpTransport(
                host,
                community=manifest.network.snmp_community,
                port=port,
            )
        return SnmpTransport(
            host,
            community=manifest.network.snmp_community,
            port=port,
        )
    if device.kind == "tcp":
        host, _, port_text = device.identifier.partition(":")
        port = int(port_text) if port_text else manifest.network.pjl_port
        return TcpTransport(host, port)
    if device.kind == "http":
        base = device.extra.get("base_url") or device.identifier
        return HttpTransport(base)
    raise TransportError(f"unsupported device kind: {device.kind!r}")


def _device_host(device: DiscoveredDevice) -> str:
    """The address of the printer, as far as the device knows it."""
    host = device.extra.get("host")
    if host:
        return str(host)
    if device.kind in ("tcp", "snmp", "http", "epson-snmp"):
        return device.identifier.partition(":")[0]
    return ""


def _device_base_url(device: DiscoveredDevice, manifest: PrinterManifest) -> str:
    """The web address of the printer, built from the manifest and the host."""
    base = device.extra.get("base_url")
    if base:
        return str(base)

    host = _device_host(device)
    if not host:
        return ""

    port = manifest.network.web_port
    scheme = "https" if port == 443 else "http"
    default_port = 443 if scheme == "https" else 80

    url = f"{scheme}://{host}"
    if port and port != default_port:
        url = f"{url}:{port}"

    path = manifest.network.web_base_path
    if path and path != "/":
        url = f"{url}{path if path.startswith('/') else '/' + path}"
    return url


@dataclass
class PrinterSession:
    """Live session with one printer."""

    device: DiscoveredDevice
    manifest: PrinterManifest
    driver: Driver
    transport: Transport
    policy: SafetyPolicy
    detection: DetectionResult | None = None
    readings: list[CounterReading] = field(default_factory=list)
    backup: Backup | None = None
    #: Serial reported by the printer, filled on connect or first journal use.
    serial: str = ""
    #: Per-machine journal. Optional so that core tests do not write files.
    journal: PrinterJournal | None = None
    #: The last diagnostic: written into every backup taken afterwards, so
    #: a backup says what state the printer was in.
    last_faults: FaultReport | None = None
    last_faults_at: float = 0.0

    def __post_init__(self) -> None:
        self.bind_target()

    # ------------------------------------------------------------ lifecycle

    def bind_target(self) -> None:
        """Tell the driver which printer on the network it is talking to.

        The manifest describes the model; the address of the machine is
        known only now, and the drivers that read over the network need it.
        """
        bind = getattr(self.driver, "bind_target", None)
        if not callable(bind):
            return
        bind(
            host=_device_host(self.device),
            base_url=_device_base_url(self.device, self.manifest),
        )

    def connect(self) -> DetectionResult:
        """Open the transport, identify the printer and journal the contact."""
        self.transport.open()
        self.detection = self.driver.detect(self.transport)
        self.serial = self.read_serial()
        self._journal(
            kind="connect",
            summary=i18n.t("journal.summary.connect", device=self.device.description),
            details={"description": self.device.description},
        )
        return self.detection

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.transport.close()

    def __enter__(self) -> PrinterSession:
        self.connect()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # --------------------------------------------------------------- reads

    def refresh_counters(self) -> list[CounterReading]:
        """Read every counter of the manifest."""
        self.readings = self.driver.read_counters(self.transport)
        return self.readings

    def reading(self, counter_id: str) -> CounterReading | None:
        for item in self.readings:
            if item.counter_id == counter_id:
                return item
        return None

    def maintenance_plan(self) -> MaintenancePlan:
        """Read the maintenance memory and describe the reset it implies.

        The plan is read-only. It uses the counters already read by
        :meth:`refresh_counters`, so the storage dump does not cost a
        second round-trip per cell.
        """
        if not self.readings:
            self.refresh_counters()
        return self.driver.maintenance_plan(self.transport, self.readings)

    # ---------------------------------------------------- status and usage

    def read_serial(self) -> str:
        """Return the serial number the printer reports, or an empty string."""
        reader = getattr(self.driver, "read_status", None)
        if not callable(reader):
            return ""
        try:
            status = reader(self.transport)
        except Exception:
            return ""
        return str(getattr(status, "serial", "") or "")

    def ink_levels(self) -> list[InkLevel]:
        """Return the ink levels reported by the printer, if it reports any."""
        reader = getattr(self.driver, "read_ink_levels", None)
        if not callable(reader):
            return []
        return list(reader(self.transport))

    def usage_readings(self) -> list[UsageReading]:
        """Return the usage counters documented for this model."""
        reader = getattr(self.driver, "read_usage", None)
        if not callable(reader):
            return []
        return list(reader(self.transport))

    # --------------------------------------------------- faults and firmware

    def fault_report(self, *, ignore_cartridges: bool = False) -> FaultReport:
        """Read the state of the printer and explain every code it reports.

        ``ignore_cartridges`` suppresses the generated ink-level faults and
        the vendor cartridge warnings. It is an interface preference, not a
        write: it changes what the tool reports, never what the printer does.
        """
        report = read_faults(
            self.driver,
            self.transport,
            brand=self.manifest.brand,
            device=self.device.description,
            model=self.manifest.model,
            ignore_cartridges=ignore_cartridges,
        )
        previous = self.last_faults
        self.last_faults = report
        self.last_faults_at = time.time()
        codes = [fault.code for fault in report.faults]
        if previous is None or codes != [fault.code for fault in previous.faults]:
            # The journal keeps each change of state, not every reading.
            self._journal(
                kind="diagnostic",
                summary=(
                    i18n.t(
                        "journal.summary.diagnostic",
                        count=len(codes),
                        codes=", ".join(codes),
                    )
                    if codes
                    else i18n.t("journal.summary.diagnostic_clean")
                ),
                details={"faults": [fault.summary() for fault in report.faults]},
            )
        return report

    def faults_snapshot(self) -> dict[str, Any]:
        """The last diagnostic, as a backup header keeps it."""
        if self.last_faults is None:
            return {}
        return {
            "faults": [fault.summary() for fault in self.last_faults.faults],
            "faults_checked": time.strftime(
                "%Y-%m-%dT%H:%M:%S", time.localtime(self.last_faults_at)
            ),
        }

    def firmware_info(self) -> FirmwareInfo:
        """Read the installed firmware revision and its official source."""
        return firmware_info(
            self.driver,
            self.transport,
            brand=self.manifest.brand,
            model=self.manifest.model,
        )

    def firmware_version(self) -> str:
        """Best-effort current firmware revision, empty when unknown."""
        try:
            return self.firmware_info().current or ""
        except Exception:
            return ""

    # -------------------------------------------------------------- backup

    def take_backup(
        self,
        tool_version: str = __version__,
        *,
        event: str = "backup",
        label: str = "",
        path: Path | None = None,
    ) -> Backup:
        """Capture the raw maintenance storage of the printer.

        The header records the firmware revision and the reason for the
        backup, so a dated file says when and why it was taken.
        """
        firmware = self.firmware_version()
        self.backup = self.driver.backup(
            self.transport,
            tool_version=tool_version,
            firmware_version=firmware,
            event=event,
            label=label,
        )
        # The printer's state at that moment travels with the memory image.
        self.backup.header.extra.update(self.faults_snapshot())
        if self.policy.audit:
            self.policy.audit.record(
                action="backup",
                outcome="ok",
                device_key=self.device.device_key,
                manifest_id=self.manifest.id,
                details={"size": len(self.backup.payload), "event": event},
            )
        self._journal(
            kind="backup",
            summary=i18n.t(
                "journal.summary.backup",
                event=event,
                size=len(self.backup.payload),
            ),
            firmware=firmware,
            details={
                "event": event,
                "size": len(self.backup.payload),
                "file": str(path) if path else "",
            },
        )
        return self.backup

    def take_backup_file(
        self,
        tool_version: str = __version__,
        *,
        event: str = "backup",
        label: str = "",
    ) -> tuple[Backup, Path]:
        """Take a backup and write it under a dated file name."""
        path = backups_dir() / default_backup_name(
            self.manifest.id,
            self.device.device_key,
            event=event,
        )
        backup = self.take_backup(
            tool_version,
            event=event,
            label=label,
            path=path,
        )
        backup.write(path)
        return backup, path

    def has_verified_backup(self) -> bool:
        return self.backup is not None and self.backup.verify()

    # -------------------------------------------------------------- restore

    @property
    def can_restore(self) -> bool:
        return bool(getattr(self.driver, "supports_restore", False))

    def restore_backup(
        self,
        backup: Backup,
        *,
        allow_foreign: bool = False,
        physical_part_replaced: bool = False,
        tool_version: str = __version__,
    ) -> RestoreOutcome:
        """Write a dated maintenance-memory image back into the printer.

        The order is deliberate: verify the file, check the policy, take a
        fresh dated backup, then write and read back. A failure at any step
        leaves the safety backup in place and is journaled.
        """
        if not backup.verify():
            raise SafetyError(
                "the backup is corrupted: its checksum does not match",
                code="backup_corrupted",
            )
        same_device = backup.header.device_key == self.device.device_key
        request = RestoreRequest(
            device_key=self.device.device_key,
            target_description=self.device.description,
            backup_date=backup.header.created_iso,
            backup_model=backup.header.display_name,
            backup_device=backup.header.device_description,
            backup_verified=backup.verify(),
            same_device=same_device,
            physical_part_replaced=physical_part_replaced,
            allow_foreign=allow_foreign,
        )
        self.policy.check_restore(request)

        if not self.can_restore:
            raise SafetyError(
                "this driver cannot restore the maintenance memory",
                code="restore_unsupported",
            )

        pre_backup, pre_path = self.take_backup_file(
            tool_version,
            event="pre-restore",
            label=i18n.t("journal.label.pre_restore"),
        )
        firmware_before = self.firmware_version()
        try:
            result = self.driver.restore(self.transport, backup)
        except Exception as exc:
            result = RestoreResult(
                failed=(str(exc),),
                message=str(exc),
            )

        outcome = RestoreOutcome(
            applied=result.ok,
            result=result,
            pre_backup_path=str(pre_path),
            backup_date=backup.header.created_iso,
            message=result.message,
        )
        if self.policy.audit:
            self.policy.audit.record(
                action="restore",
                outcome="ok" if outcome.applied else "failed",
                device_key=self.device.device_key,
                manifest_id=self.manifest.id,
                details={
                    "backup_date": backup.header.created_iso,
                    "pre_backup": str(pre_path),
                    "written": outcome.written_count,
                    "failed": list(result.failed),
                },
            )
        self._journal(
            kind="restore",
            summary=i18n.t(
                "journal.summary.restore",
                date=backup.header.created_iso,
                written=outcome.written_count,
                failed=outcome.failed_count,
            ),
            firmware=firmware_before,
            details={
                "backup_date": backup.header.created_iso,
                "backup_file": backup.header.label or backup.header.device_description,
                "pre_backup": str(pre_path),
                "backup_firmware": backup.header.firmware_version,
                "written": outcome.written_count,
                "failed": list(result.failed),
                "message": result.message,
            },
        )
        self.readings = []
        self.backup = pre_backup
        return outcome

    # -------------------------------------------------------------- firmware

    def record_firmware_update(
        self,
        new_version: str,
        *,
        file_path: str = "",
        sha256: str = "",
        notes: str = "",
    ) -> JournalEntry:
        """Journal a firmware update the operator performed with the vendor tool.

        The tool does not flash the image itself. It does record the date,
        the revision before and after, and the hash of the file that was
        verified, which is what the intervention report needs.
        """
        before = self.firmware_version()
        after = (new_version or "").strip()
        if not after:
            raise ValueError("the new firmware version is required")
        if self.policy.audit:
            self.policy.audit.record(
                action="firmware_update",
                outcome="recorded",
                device_key=self.device.device_key,
                manifest_id=self.manifest.id,
                details={
                    "before": before,
                    "after": after,
                    "file": file_path,
                    "sha256": sha256,
                },
            )
        return self._journal(
            kind="firmware_update",
            summary=i18n.t(
                "journal.summary.firmware_update",
                before=before or "?",
                after=after,
            ),
            firmware=after,
            details={
                "before": before,
                "after": after,
                "file": file_path,
                "sha256": sha256,
                "notes": notes,
            },
        )

    @property
    def can_flash_firmware(self) -> bool:
        return bool(getattr(self.driver, "supports_firmware_flash", False))

    def flash_firmware(
        self,
        image_path: str | Path,
        *,
        expected_sha256: str = "",
        tool_version: str = __version__,
    ) -> RestoreOutcome:
        """Send a verified firmware image, when the model profile supports it.

        No bundled driver implements this. The method exists so that the
        policy checks and the pre-flash backup cannot be bypassed by a future
        driver, and so the interface can say precisely why the button is
        disabled today.
        """
        verification = verify_file(image_path, expected_sha256)
        if not verification.ok:
            raise SafetyError(
                f"the firmware file cannot be read: {verification.error}",
                code="firmware_unreadable",
            )
        if not verification.matches:
            raise SafetyError(
                "the firmware hash does not match the expected one; refusing to flash",
                code="firmware_unverified",
            )
        request = FirmwareFlashRequest(
            device_key=self.device.device_key,
            target_description=self.device.description,
            image_name=Path(image_path).name,
            sha256=verification.sha256,
            verified=True,
        )
        self.policy.check_firmware_flash(request)
        if not self.can_flash_firmware:
            raise SafetyError(
                "no firmware flashing protocol is implemented for this model",
                code="flash_unsupported",
            )

        pre_backup, pre_path = self.take_backup_file(
            tool_version,
            event="pre-firmware",
            label=i18n.t("journal.label.pre_firmware"),
        )
        image = Path(image_path).read_bytes()
        result = self.driver.flash_firmware(self.transport, image)
        self._journal(
            kind="firmware_update",
            summary=i18n.t(
                "journal.summary.firmware_flash",
                name=Path(image_path).name,
            ),
            firmware=self.firmware_version(),
            details={
                "file": str(image_path),
                "sha256": verification.sha256,
                "pre_backup": str(pre_path),
                "failed": list(result.failed),
                "message": result.message,
            },
        )
        self.backup = pre_backup
        return RestoreOutcome(
            applied=result.ok,
            result=result,
            pre_backup_path=str(pre_path),
            message=result.message,
        )

    # -------------------------------------------------------------- writes

    def write_counter(
        self,
        counter_id: str,
        *,
        physical_part_replaced: bool = False,
        on_leased_or_shared_device: bool = False,
        owner_consent: bool = False,
    ) -> WriteOutcome:
        """Reset one counter, going through the safety policy."""
        counter = self.manifest.counter(counter_id)
        if counter is None:
            raise TransportError(f"unknown counter: {counter_id}")

        if counter.kind in (CounterKind.EEPROM, CounterKind.FLASH) and (
            self.backup is None or not self.backup.verify()
        ):
            # A backup is mandatory before touching raw storage.
            self.take_backup_file(event="pre-reset")

        outcome = self.driver.write_counter(
            self.transport,
            counter,
            policy=self.policy,
            device_key=self.device.device_key,
            target_description=self.device.description,
            physical_part_replaced=physical_part_replaced,
            on_leased_or_shared_device=on_leased_or_shared_device,
            backup=self.backup,
            owner_consent=owner_consent,
        )
        self._journal(
            kind="reset",
            summary=i18n.t(
                "journal.summary.reset",
                counter=counter_id,
                previous=outcome.previous_value,
                new=outcome.new_value,
            ),
            firmware=self.firmware_version(),
            details={
                "counter": counter_id,
                "previous": outcome.previous_value,
                "new": outcome.new_value,
                "dry_run": outcome.dry_run,
                "applied": outcome.applied,
                "verified": outcome.verified,
                "message": outcome.message,
            },
        )
        return outcome

    # -------------------------------------------------------------- helpers

    def counter_specs(self) -> list[CounterSpec]:
        return list(self.manifest.counters)

    def decoded_storage_values(self, payload: bytes) -> dict[str, Any]:
        """Decode every byte counter from a raw payload."""
        return self.driver.decode_storage_values(payload)

    def _journal(
        self,
        *,
        kind: str,
        summary: str,
        details: dict[str, Any] | None = None,
        firmware: str = "",
    ) -> JournalEntry:
        """Append to the per-machine journal, when one is configured."""
        if self.journal is None:
            return JournalEntry(
                timestamp=0.0,
                iso="",
                kind=kind,
                summary=summary,
                details=details or {},
            )
        if not self.serial:
            self.serial = self.read_serial()
        return self.journal.record(
            kind=kind,
            summary=summary,
            manifest_id=self.manifest.id,
            model=self.manifest.model,
            serial=self.serial,
            device_key=self.device.device_key,
            firmware=firmware,
            details=details or {},
        )
