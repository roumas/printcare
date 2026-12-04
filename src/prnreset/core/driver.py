# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Driver layer.

A driver knows how to talk to one brand. It is responsible for:

* **detecting** a printer and identifying its model,
* **reading** the counters declared in the manifest,
* **writing** a counter back, always through the safety policy,
* **backing up** the raw storage before any mutation.

Drivers are registered by brand. A manifest declares its brand, and the
registry picks the matching driver. Adding a brand means adding one module and
one line in ``DRIVER_REGISTRY``.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any

from prnreset.core import pjl
from prnreset.core.backup import Backup
from prnreset.core.codec import decode_value
from prnreset.core.models import (
    CounterKind,
    CounterSpec,
    PrinterManifest,
    WriteStrategy,
)
from prnreset.core.plan import CellChange, CounterProposal, MaintenancePlan
from prnreset.core.restore import RestoreResult
from prnreset.core.safety import SafetyPolicy, WriteRequest
from prnreset.core.transport import Transport, TransportError

__all__ = [
    "DRIVER_REGISTRY",
    "CounterReading",
    "DetectionResult",
    "Driver",
    "WriteOutcome",
    "available_brands",
    "get_driver",
]


@dataclass
class DetectionResult:
    """Outcome of a detection attempt."""

    matched: bool = False
    manifest_id: str = ""
    device_key: str = ""
    description: str = ""
    identity: dict[str, str] = field(default_factory=dict)
    firmware: str | None = None
    confidence: float = 0.0
    reason: str = ""

    def describe(self) -> str:
        if self.description:
            return self.description
        if self.identity.get("MDL"):
            return self.identity["MDL"]
        return self.device_key


@dataclass
class CounterReading:
    """A decoded counter value.

    ``value`` is an integer for raw counters, a float for scaled ones (an
    Epson waste counter expressed as a percentage, for instance) and a string
    when the counter has no numeric representation.
    """

    counter_id: str
    value: int | float | str | None
    raw: bytes | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.value is not None


@dataclass
class WriteOutcome:
    """Outcome of a write attempt."""

    counter_id: str
    applied: bool
    dry_run: bool = False
    previous_value: int | float | str | None = None
    new_value: int | float | str | None = None
    verified: bool = False
    message: str = ""
    backup: Backup | None = None


class Driver(abc.ABC):
    """Base class for brand drivers."""

    brand: str = ""
    #: Brands whose printers this driver can identify by USB VID.
    usb_vids: tuple[int, ...] = ()
    #: Whether this driver is able to read counters at all.
    supports_read: bool = True
    supports_write: bool = False
    #: Whether the driver can write a saved maintenance-memory image back.
    supports_restore: bool = False
    #: Whether the driver implements a firmware flashing protocol at all.
    #: No current model does: a vendor image is flashed with the vendor tool.
    supports_firmware_flash: bool = False

    def __init__(self, manifest: PrinterManifest) -> None:
        self.manifest = manifest

    def bind_target(self, host: str = "", base_url: str = "") -> None:
        """Tell the driver which printer on the network it is talking to.

        The manifest describes the *model*; the address of the machine is
        known only at run time. Network-aware drivers read it from here:
        ``_snmp_host`` returns the host, ``_read_http`` builds its requests
        on ``base_url``.
        """
        if host:
            self.host = host
        if base_url:
            self.base_url = base_url

    # ------------------------------------------------------------ detection

    @abc.abstractmethod
    def detect(self, transport: Transport) -> DetectionResult:
        """Identify the printer behind ``transport``."""

    def match_identity(self, identity: dict[str, str]) -> float:
        """Score how well a device identity matches this manifest (0..1).

        The default implementation compares the model string loosely: it
        normalises separators and looks for the manifest model as a substring.
        """
        model = (identity.get("MDL") or identity.get("MODEL") or "").strip()
        if not model:
            return 0.0
        target = self.manifest.model.lower()
        candidate = model.lower()
        if candidate == target:
            return 1.0
        if target in candidate:
            return 0.9
        compact_target = target.replace("-", "").replace(" ", "")
        compact_candidate = candidate.replace("-", "").replace(" ", "")
        if compact_target and compact_target in compact_candidate:
            return 0.75
        return 0.0

    # ---------------------------------------------------------------- reads

    def read_counters(self, transport: Transport) -> list[CounterReading]:
        """Read every counter declared by the manifest."""
        readings: list[CounterReading] = []
        for counter in self.manifest.counters:
            readings.append(self.read_counter(transport, counter))
        return readings

    def read_counter(self, transport: Transport, counter: CounterSpec) -> CounterReading:
        """Read one counter, dispatching on its kind."""
        try:
            if counter.kind is CounterKind.SNMP:
                return self._read_snmp(counter)
            if counter.kind is CounterKind.PJL:
                return self._read_pjl(transport, counter)
            if counter.kind is CounterKind.HTTP:
                return self._read_http(counter)
            if counter.kind is CounterKind.CUSTOM:
                return CounterReading(
                    counter_id=counter.id,
                    value=None,
                    error="no read path for this counter yet",
                )
            if counter.kind in (CounterKind.EEPROM, CounterKind.FLASH):
                return CounterReading(
                    counter_id=counter.id,
                    value=None,
                    error="byte counters require a storage dump (use 'backup' first)",
                )
        except TransportError as exc:
            return CounterReading(counter_id=counter.id, value=None, error=str(exc))
        except Exception as exc:  # pragma: no cover - defensive
            return CounterReading(counter_id=counter.id, value=None, error=f"unexpected: {exc}")
        return CounterReading(
            counter_id=counter.id, value=None, error=f"unsupported counter kind {counter.kind}"
        )

    def _read_pjl(self, transport: Transport, counter: CounterSpec) -> CounterReading:
        from prnreset.core.escp import parse_command

        assert counter.pjl_command is not None
        payload = transport.exchange(parse_command(counter.pjl_command), timeout=3.0)
        text = payload.decode("latin-1", errors="replace")
        if counter.pjl_extract:
            import re

            match = re.search(counter.pjl_extract, text, re.IGNORECASE | re.MULTILINE)
            if not match:
                return CounterReading(
                    counter_id=counter.id, value=None, error="pattern not found in PJL response"
                )
            raw = match.group(1) if match.groups() else match.group(0)
        else:
            raw = text.strip()
        try:
            value = int(re.sub(r"[^0-9-]", "", raw))
        except ValueError:
            return CounterReading(counter_id=counter.id, value=raw.strip(), raw=payload)
        return CounterReading(counter_id=counter.id, value=value, raw=payload)

    def _read_snmp(self, counter: CounterSpec) -> CounterReading:
        from prnreset.core.snmp import SnmpClient, SnmpError

        assert counter.oid is not None
        client = SnmpClient(
            host=(self.manifest.network.snmp_community and self._snmp_host()) or "",
            community=self.manifest.network.snmp_community,
            port=self.manifest.network.snmp_port,
        )
        try:
            binding = client.get(counter.oid)
        except SnmpError as exc:
            return CounterReading(counter_id=counter.id, value=None, error=str(exc))
        if binding is None or binding.is_none:
            return CounterReading(counter_id=counter.id, value=None, error="OID not present")
        value = binding.value
        if counter.scale and isinstance(value, (int, float)):
            value = value * counter.scale
        if isinstance(value, (int, float)):
            value = int(value)
        if not isinstance(value, (int, str)):
            return CounterReading(
                counter_id=counter.id,
                value=None,
                error=f"unexpected value type for {counter.oid}: {type(value).__name__}",
            )
        return CounterReading(counter_id=counter.id, value=value)

    def _snmp_host(self) -> str:
        """Target host for SNMP. Overridden by network-aware drivers."""
        return getattr(self, "host", "") or ""

    def _read_http(self, counter: CounterSpec) -> CounterReading:
        from prnreset.core.http import HttpSession

        assert counter.url is not None
        base = getattr(self, "base_url", "")
        if not base:
            return CounterReading(counter_id=counter.id, value=None, error="no HTTP base URL")
        session = HttpSession(base, verify=False)
        try:
            text = session.text(counter.url)
        except TransportError as exc:
            return CounterReading(counter_id=counter.id, value=None, error=str(exc))
        finally:
            session.close()

        if counter.json_path:
            import json

            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                return CounterReading(
                    counter_id=counter.id, value=None, error=f"invalid JSON: {exc}"
                )
            current: Any = data
            for part in counter.json_path.split("."):
                if isinstance(current, dict) and part in current:
                    current = current[part]
                else:
                    return CounterReading(
                        counter_id=counter.id,
                        value=None,
                        error=f"path not found: {counter.json_path}",
                    )
            return CounterReading(counter_id=counter.id, value=current)

        if counter.regex:
            import re

            match = re.search(counter.regex, text, re.IGNORECASE | re.MULTILINE)
            if not match:
                return CounterReading(
                    counter_id=counter.id, value=None, error="regex did not match"
                )
            raw = match.group(1) if match.groups() else match.group(0)
            try:
                return CounterReading(counter_id=counter.id, value=int(re.sub(r"[^0-9-]", "", raw)))
            except ValueError:
                return CounterReading(counter_id=counter.id, value=raw.strip())

        return CounterReading(counter_id=counter.id, value=None, error="no extraction rule")

    # --------------------------------------------------------------- writes

    def write_counter(
        self,
        transport: Transport,
        counter: CounterSpec,
        *,
        policy: SafetyPolicy,
        device_key: str,
        target_description: str,
        physical_part_replaced: bool,
        on_leased_or_shared_device: bool,
        backup: Backup | None,
        owner_consent: bool = False,
    ) -> WriteOutcome:
        """Write a counter value, honouring the safety policy.

        The default implementation refuses to write; concrete drivers override
        it. The flow is always the same: check the policy, take a backup,
        write, read back, verify.
        """
        request = WriteRequest(
            manifest=self.manifest,
            counter_ids=(counter.id,),
            device_key=device_key,
            target_description=target_description,
            has_backup=backup is not None and backup.verify(),
            recipe_verified=self.manifest.verified,
            physical_part_replaced=physical_part_replaced,
            on_leased_or_shared_device=on_leased_or_shared_device,
            # The backup header records the transport key it was read
            # through: compare it with the same key, not the session's.
            backup_matches_device=(
                backup is None or backup.header.device_key == self.transport_key(transport)
            ),
            owner_consent=owner_consent,
        )
        policy.check_write(request)

        previous = self.read_counter(transport, counter).value
        if policy.dry_run:
            policy.audit and policy.audit.record(
                action="write_dry_run",
                outcome="skipped",
                device_key=device_key,
                manifest_id=self.manifest.id,
                details={"counter": counter.id, "previous": previous},
            )
            return WriteOutcome(
                counter_id=counter.id,
                applied=False,
                dry_run=True,
                previous_value=previous,
                new_value=counter.write_value,
                message="dry run: nothing was written",
            )

        applied, message = self._apply_write(transport, counter)
        verified = False
        new_value = previous
        if applied:
            readback = self.read_counter(transport, counter)
            new_value = readback.value
            verified = readback.value == counter.write_value

        if policy.audit:
            policy.audit.record(
                action="write",
                outcome="applied" if applied else "failed",
                device_key=device_key,
                manifest_id=self.manifest.id,
                details={
                    "counter": counter.id,
                    "previous": previous,
                    "new": new_value,
                    "verified": verified,
                    "message": message,
                },
            )

        return WriteOutcome(
            counter_id=counter.id,
            applied=applied,
            previous_value=previous,
            new_value=new_value,
            verified=verified,
            message=message,
            backup=backup,
        )

    def _apply_write(self, transport: Transport, counter: CounterSpec) -> tuple[bool, str]:
        """Perform the actual write. Overridden by concrete drivers."""
        if counter.write_strategy is WriteStrategy.RAW_COMMAND and counter.write_command:
            from prnreset.core.escp import parse_command

            transport.write(parse_command(counter.write_command))
            return True, "raw command sent"
        return False, "this driver cannot write this counter"

    # --------------------------------------------------------------- backup

    def backup(
        self,
        transport: Transport,
        *,
        tool_version: str,
        firmware_version: str = "",
        event: str = "backup",
        label: str = "",
    ) -> Backup:
        """Take a backup of the printer's maintenance storage.

        The header records the firmware revision and the reason for the
        backup, so a dated file says *when* and *why* it was taken.
        """
        from prnreset.core.backup import create_backup

        payload = self.read_storage(transport)
        return create_backup(
            payload,
            manifest_id=self.manifest.id,
            display_name=self.manifest.display_name,
            device_key=self.transport_key(transport),
            device_description=transport.info.description,
            tool_version=tool_version,
            kind=self.manifest.protocol.read_strategy.value,
            firmware_version=firmware_version,
            event=event,
            label=label,
            extra={"base": self.storage_base(), "driver": self.brand},
        )

    def read_storage(self, transport: Transport) -> bytes:
        """Return the raw maintenance storage. Overridden by concrete drivers."""
        raise TransportError(
            f"driver for {self.brand!r} cannot read the raw maintenance storage yet"
        )

    def storage_base(self) -> int:
        """The memory address of the first byte of :meth:`read_storage`."""
        return 0

    def restore(self, transport: Transport, backup: Backup) -> RestoreResult:
        """Write a saved maintenance-memory image back into the printer.

        The default refuses: only a driver that knows which cells are safe to
        write may implement this. The session adds the safety checks and the
        mandatory pre-restore backup.
        """
        return RestoreResult(
            failed=("this driver cannot restore the maintenance memory",),
            message="restore is not implemented for this driver",
        )

    def flash_firmware(self, transport: Transport, image: bytes) -> RestoreResult:
        """Send a firmware image to the printer.

        No driver implements this today. A firmware image is model-specific
        and signed by the vendor; sending it over an undocumented channel can
        brick the machine. The tool guides the operator to the official
        utility instead of pretending to flash.
        """
        return RestoreResult(
            failed=("no firmware flashing protocol is implemented for this model",),
            message="firmware flashing is not supported by this driver",
        )

    # ---------------------------------------------------------------- plan

    def maintenance_plan(
        self,
        transport: Transport,
        readings: list[CounterReading],
    ) -> MaintenancePlan:
        """Describe what a reset would change, without writing anything.

        The generic implementation reads the raw storage when the driver
        can, then derives the changes from the manifest's explicit write
        offsets. Drivers that know the model's reset map override it.
        """
        plan = MaintenancePlan(model=self.manifest.display_name)
        payload: bytes | None = None
        try:
            payload = self.read_storage(transport)
        except TransportError as exc:
            plan.reason = str(exc)

        proposed: dict[str, Any] = {}
        if payload is not None:
            plan.storage_available = True
            plan.base = self.storage_base()
            plan.payload = payload
            planned = bytearray(payload)
            changes: list[CellChange] = []
            for counter in self.manifest.counters:
                if counter.kind not in (CounterKind.EEPROM, CounterKind.FLASH):
                    continue
                offset = counter.write_offset
                value = counter.write_value
                if offset is None or value is None:
                    continue
                index = offset - plan.base
                if not 0 <= index < len(planned):
                    continue
                before = planned[index]
                after = value & 0xFF
                if before == after:
                    continue
                changes.append(CellChange(offset, before, after, "write"))
                planned[index] = after
            plan.changes = tuple(changes)
            if changes:
                proposed = self.decode_storage_values(bytes(planned))

        plan.counters = self.counter_proposals(readings, proposed, plan.storage_available)
        return plan

    def counter_proposals(
        self,
        readings: list[CounterReading],
        proposed: dict[str, Any],
        storage_available: bool,
    ) -> tuple[CounterProposal, ...]:
        """One proposal per manifest counter.

        A counter with no planned change keeps its current value: the
        interface then says it is unchanged instead of inventing a reset.
        Counters that are not byte-addressed have no proposal at all.
        """
        reading_map = {reading.counter_id: reading for reading in readings}
        proposals: list[CounterProposal] = []
        for counter in self.manifest.counters:
            reading = reading_map.get(counter.id)
            current = None if reading is None else reading.value
            value: Any = None
            if storage_available and counter.kind in (CounterKind.EEPROM, CounterKind.FLASH):
                value = proposed.get(counter.id, current)
            proposals.append(
                CounterProposal(
                    counter_id=counter.id,
                    kind=counter.kind.value,
                    current=current,
                    proposed=value,
                    writable=counter.writable and self.supports_write,
                )
            )
        return tuple(proposals)

    # -------------------------------------------------------------- helpers

    def transport_key(self, transport: Transport) -> str:
        return transport.info.key()

    def probe_identity(self, transport: Transport) -> dict[str, str]:
        """Identify the printer.

        The usual way is ``@PJL INFO ID``; the channels that do not speak
        PJL (SNMP, the embedded web server) identify the machine in their
        own way, and the transport is asked for it.
        """
        if getattr(transport, "supports_pjl", True):
            try:
                payload = transport.exchange(pjl.info_id(), timeout=3.0)
            except TransportError:
                payload = b""
            identity = pjl.parse_device_id(payload)
            if identity:
                return identity

        getter = getattr(transport, "model_name", None)
        if callable(getter):
            try:
                model = str(getter()).strip()
            except TransportError:
                model = ""
            if model:
                return {"MDL": model}
        return {}

    def decode_storage_values(self, payload: bytes) -> dict[str, Any]:
        """Decode every byte counter of the manifest out of a raw payload.

        The generic implementation decodes at the counter's own offset.
        Drivers whose storage blob does not start at address zero override
        this method.
        """
        values: dict[str, Any] = {}
        for counter in self.manifest.counters:
            if counter.kind not in (CounterKind.EEPROM, CounterKind.FLASH):
                continue
            if counter.offset is None:
                continue
            try:
                values[counter.id] = decode_value(payload, counter.offset, counter.encoding)
            except ValueError as exc:
                values[counter.id] = f"<unreadable: {exc}>"
        return values

    @staticmethod
    def decode_counter_value(payload: bytes, counter: CounterSpec) -> int | str:
        """Decode a counter from a raw storage payload."""
        assert counter.offset is not None
        return decode_value(payload, counter.offset, counter.encoding)


DRIVER_REGISTRY: dict[str, type[Driver]] = {}


def register_driver(driver_class: type[Driver]) -> type[Driver]:
    """Class decorator registering a driver by brand."""
    DRIVER_REGISTRY[driver_class.brand.lower()] = driver_class
    return driver_class


def available_brands() -> list[str]:
    _load_builtin_drivers()
    return sorted(DRIVER_REGISTRY)


def get_driver(manifest: PrinterManifest) -> Driver:
    """Instantiate the driver matching the manifest's brand."""
    _load_builtin_drivers()
    driver_class = DRIVER_REGISTRY.get(manifest.brand.lower())
    if driver_class is None:
        raise TransportError(f"no driver registered for brand {manifest.brand!r}")
    return driver_class(manifest)


_builtin_loaded = False


def _load_builtin_drivers() -> None:
    global _builtin_loaded
    if _builtin_loaded:
        return
    _builtin_loaded = True
    from prnreset.core.drivers import canon, epson, generic, kyocera, lexmark, ricoh  # noqa: F401
