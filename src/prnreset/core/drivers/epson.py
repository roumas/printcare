# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors
#
# The EPSON-CTRL protocol and the maintenance database used here come from
# the open-source projects listed in NOTICE.md.

"""Epson driver.

Epson inkjets keep their waste-ink counters in the printer's EEPROM (NVRAM).
The printer exposes them through a vendor command called **EPSON-CTRL**,
which travels either over USB (through the IEEE 1284.4 / D4 channel) or over
SNMP (with the command frame encoded as a dotted OID).

This driver therefore has three jobs:

**Find the model.** The read key, the write key and the addresses of the
counters differ from one model to the next. They are looked up in the
maintenance database (``resources/db/epson.json``), which covers more than
1 200 models. The model is identified from the IEEE 1284 identification
string over USB, from the model-name OID over SNMP, or from the manifest.

**Read the counters.** The cells the counters occupy are read one by one,
then assembled into a value following the upstream convention: the address
list is reversed and the cells are read as a big-endian integer. A
divider, when the database provides one, turns the raw value into a
percentage.

**Write the counters.** The protocol writes one cell at a time. The
printer answers ``:OK;`` on success, but that answer is **not** proof:
some firmwares acknowledge a write they actually refused. Every cell is
therefore read back after the write, and a write that cannot be confirmed
is reported as a failure.

A note on the scope of a reset
------------------------------
Epson does not have one counter per tank. The waste counters share their
cells with the flags that track them, so resetting "the main waste
counter" means writing the whole set of reset values of the model — the
same thing the reference implementations do. The driver is explicit about
it: the reset map of the profile is what gets written.
"""

from __future__ import annotations

from typing import Any

from prnreset.core.driver import CounterReading, DetectionResult, Driver, register_driver
from prnreset.core.epson_ctrl import (
    CMD_EEPROM,
    CMD_STATUS,
    CMD_VERSION,
    build_frame,
    parse_eeprom_answer,
    read_payload,
    write_acknowledged,
    write_payload,
)
from prnreset.core.epson_db import EpsonModelProfile, database
from prnreset.core.epson_status import EpsonStatus, InkLevel, parse_st2, parse_version
from prnreset.core.epson_usage import UsageReading
from prnreset.core.models import CounterKind, CounterSpec, PrinterManifest
from prnreset.core.plan import CellChange, MaintenancePlan
from prnreset.core.restore import RestoreResult
from prnreset.core.transport import ProtocolError, Transport, TransportError

__all__ = ["EPSON_VID", "SERVICE_MODE_PIDS", "EpsonDriver"]

EPSON_VID = 0x04B8

#: USB product IDs observed when an Epson printer is in service mode.
SERVICE_MODE_PIDS: frozenset[int] = frozenset(
    {
        0x0106,
        0x0113,
        0x0115,
        0x0116,
        0x0117,
        0x0118,
        0x0124,
    }
)

#: How long a single EEPROM cell read may take, in seconds.
CELL_TIMEOUT = 3.0


@register_driver
class EpsonDriver(Driver):
    """Driver for Epson inkjet printers."""

    brand = "epson"
    usb_vids = (EPSON_VID,)
    supports_read = True
    supports_write = True
    supports_restore = True

    def __init__(self, manifest: PrinterManifest) -> None:
        super().__init__(manifest)
        self.profile: EpsonModelProfile | None = None
        self._cells: dict[int, int] | None = None
        self._window: tuple[int, int] = (0, 0)

    # ------------------------------------------------------------ detection

    def detect(self, transport: Transport) -> DetectionResult:
        identity = self.probe_identity(transport)
        model = identity.get("MDL") or identity.get("MODEL") or ""

        reported = self._model_from_transport(transport)
        if reported:
            model = reported

        profile = self.resolve_profile(model) if model else None
        if profile is None and model:
            profile = self.resolve_profile(self.manifest.model)

        in_service_mode = transport.info.identifier.lower().find("0106") >= 0

        if not identity and not profile:
            if in_service_mode:
                # In service mode the printer often stops answering PJL.
                return DetectionResult(
                    matched=True,
                    manifest_id=self.manifest.id,
                    device_key=transport.info.key(),
                    description=f"{self.manifest.display_name} (service mode)",
                    confidence=0.7,
                    reason="USB PID indicates service mode",
                )
            return DetectionResult(
                matched=False,
                reason="no PJL identity and no model in the maintenance database",
            )

        description = (
            model or identity.get("MDL") or identity.get("MODEL") or self.manifest.display_name
        )
        confidence = self.match_identity(identity) if identity else 0.0
        if profile is not None and profile.name.lower() == model.lower():
            confidence = max(confidence, 1.0)

        return DetectionResult(
            matched=confidence > 0 or profile is not None,
            manifest_id=self.manifest.id if (confidence > 0 or profile) else "",
            device_key=transport.info.key(),
            description=description,
            identity=identity,
            confidence=confidence,
            reason="service mode detected" if in_service_mode else "",
        )

    def resolve_profile(self, model_name: str) -> EpsonModelProfile | None:
        """Look a model up in the maintenance database and remember it."""
        if not model_name:
            return None
        profile = database().resolve(model_name)
        if profile is not None:
            self.profile = profile
            self._cells = None
        return profile

    def _model_from_transport(self, transport: Transport) -> str:
        """Ask the transport which model it is talking to."""
        getter = getattr(transport, "model_name", None)
        if callable(getter):
            try:
                return str(getter()).strip()
            except TransportError:
                return ""
        return ""

    def _require_profile(self, transport: Transport) -> EpsonModelProfile:
        """Return the maintenance profile of the printer, or explain why not."""
        if self.profile is not None:
            return self.profile

        reported = self._model_from_transport(transport)
        profile = self.resolve_profile(reported) if reported else None
        if profile is None:
            profile = self.resolve_profile(self.manifest.model)
        if profile is None:
            raise ProtocolError(
                "this model is not in the Epson maintenance database, so its "
                "EEPROM keys are unknown. Check the model name reported by the "
                "printer, or contribute the profile to the database."
            )
        self._check_manifest_consistency(profile)
        return profile

    def _check_manifest_consistency(self, profile: EpsonModelProfile) -> None:
        """Make sure the manifest and the database agree on the counters.

        The manifest describes the counters for the humans; the database
        carries the machine parameters. When both describe the same
        counter, they must agree on its cells: a disagreement means the
        manifest is about another model, and writing on the strength of the
        manifest alone would touch the wrong bytes.
        """
        for counter in self.manifest.counters:
            known = profile.counter(counter.id)
            if known is None:
                continue
            declared = counter.cell_addresses
            if declared and tuple(declared) != known.addresses:
                raise ProtocolError(
                    f"the manifest and the maintenance database disagree on the "
                    f"cells of the counter {counter.id!r}: the manifest says "
                    f"{list(declared)}, the database says {list(known.addresses)}. "
                    "Refusing to touch the printer until they match."
                )

    # ---------------------------------------------------------------- reads

    def read_cells(self, transport: Transport, profile: EpsonModelProfile) -> dict[int, int]:
        """Read every cell the model cares about, and cache the result."""
        if self._cells is not None:
            return self._cells

        cells: dict[int, int] = {}
        for address in profile.tracked_addresses:
            cells[address] = self.read_cell(transport, profile, address)
        self._cells = cells
        return cells

    def read_cell(self, transport: Transport, profile: EpsonModelProfile, address: int) -> int:
        """Read one EEPROM cell."""
        frame = build_frame(CMD_EEPROM, read_payload(profile.read_key, address))
        answer = transport.exchange(frame, timeout=CELL_TIMEOUT)
        answered, value = parse_eeprom_answer(answer)
        if answered != address:
            raise ProtocolError(
                f"the printer answered for the address {answered} instead of {address}"
            )
        return value

    def read_counter(self, transport: Transport, counter: CounterSpec) -> CounterReading:
        if counter.kind not in (CounterKind.EEPROM, CounterKind.FLASH):
            return super().read_counter(transport, counter)

        try:
            profile = self._require_profile(transport)
            cells = self.read_cells(transport, profile)
        except TransportError as exc:
            return CounterReading(counter_id=counter.id, value=None, error=str(exc))

        known = profile.counter(counter.id)
        if known is not None:
            return CounterReading(counter_id=counter.id, value=known.decode(cells))

        # The model is known but the database has no counter with this id:
        # fall back to the cells declared in the manifest.
        addresses = counter.cell_addresses
        if not addresses:
            return CounterReading(
                counter_id=counter.id,
                value=None,
                error="the counter declares no storage cell",
            )
        raw = bytes((cells.get(address, 0) & 0xFF) for address in reversed(addresses))
        value = int.from_bytes(raw, "big")
        return CounterReading(counter_id=counter.id, value=value)

    # ------------------------------------------------------------ status/ink

    def read_status(self, transport: Transport) -> EpsonStatus:
        """Read and decode the ``@BDC ST2`` status block.

        The status query travels on the same EPSON-CTRL channel as the
        EEPROM reads. It is a single round-trip and is the only source of
        ink levels and error codes on an Epson inkjet.
        """
        frame = build_frame(CMD_STATUS, b"\x01")
        answer = transport.exchange(frame, timeout=CELL_TIMEOUT + 2.0)
        return parse_st2(answer)

    def read_ink_levels(self, transport: Transport) -> list[InkLevel]:
        """Return the ink levels reported by the printer."""
        return list(self.read_status(transport).inks)

    def read_usage(self, transport: Transport) -> list[UsageReading]:
        """Return the curated usage counters of the model.

        The addresses are part of :attr:`EpsonModelProfile.tracked_addresses`,
        so the cells are already in the cache when the counters were read.
        """
        profile = self._require_profile(transport)
        if not profile.usage:
            return []
        cells = self.read_cells(transport, profile)
        return [
            UsageReading(counter_id=spec.id, value=spec.decode(cells), unit=spec.unit)
            for spec in profile.usage
        ]

    # -------------------------------------------------------------- firmware

    def read_firmware(self, transport: Transport) -> tuple[str | None, str]:
        """Read the firmware revision over the EPSON-CTRL ``vi`` command."""
        answer = transport.exchange(build_frame(CMD_VERSION, b"\x00"), timeout=CELL_TIMEOUT + 2.0)
        return parse_version(answer), "EPSON-CTRL vi"

    def read_storage(self, transport: Transport) -> bytes:
        """Return the maintenance storage of the printer as a byte blob.

        The blob covers the address window the model uses, starting at the
        lowest tracked address: byte *i* of the blob is the cell at
        address ``window_start + i``.
        """
        profile = self._require_profile(transport)
        cells = self.read_cells(transport, profile)
        low, high = profile.window
        self._window = (low, high)
        blob = bytearray(high - low + 1)
        for address, value in cells.items():
            blob[address - low] = value & 0xFF
        return bytes(blob)

    def storage_base(self) -> int:
        """The address of the first byte of the last storage dump."""
        return self._window[0] if self._window[0] else 0

    def maintenance_plan(
        self, transport: Transport, readings: list[CounterReading]
    ) -> MaintenancePlan:
        """The reset map of the model, applied to a read-only dump.

        Epson resets a *set* of cells, not one counter: the map is shown in
        full so the user sees every byte the write would touch, and the
        interface can tell which cells are already at their target.
        """
        plan = MaintenancePlan(model=self.manifest.display_name)

        try:
            profile = self._require_profile(transport)
            payload = self.read_storage(transport)
        except TransportError as exc:
            plan.reason = str(exc)
            plan.counters = self.counter_proposals(readings, {}, False)
            return plan

        plan.storage_available = True
        plan.payload = payload
        plan.base = self.storage_base()
        base = plan.base
        planned = bytearray(payload)
        changes: list[CellChange] = []

        for address, value in sorted(profile.reset.items()):
            index = address - base
            if not 0 <= index < len(planned):
                continue
            before = planned[index]
            after = value & 0xFF
            if before == after:
                continue
            changes.append(CellChange(address, before, after, "reset"))
            planned[index] = after

        for address, mask in sorted(profile.commit.items()):
            index = address - base
            if not 0 <= index < len(planned):
                continue
            before = planned[index]
            after = before & mask
            if before == after:
                continue
            changes.append(CellChange(address, before, after, "flag"))
            planned[index] = after

        plan.changes = tuple(changes)

        cells = {base + index: planned[index] for index in range(len(planned))}
        proposed: dict[str, Any] = {}
        for counter in self.manifest.counters:
            known = profile.counter(counter.id)
            if known is not None:
                proposed[counter.id] = known.decode(cells)
            elif counter.cell_addresses:
                raw = bytes(
                    (cells.get(address, 0) & 0xFF) for address in reversed(counter.cell_addresses)
                )
                proposed[counter.id] = int.from_bytes(raw, "big")

        plan.counters = self.counter_proposals(readings, proposed, True)
        return plan

    def decode_storage_values(self, payload: bytes) -> dict[str, Any]:
        """Decode the manifest counters out of a storage blob."""
        values: dict[str, Any] = {}
        low = self._window[0] if self._window[0] else 0
        for counter in self.manifest.counters:
            if counter.kind not in (CounterKind.EEPROM, CounterKind.FLASH):
                continue
            addresses = counter.cell_addresses
            if not addresses:
                continue
            cells = {
                address: payload[address - low]
                for address in addresses
                if 0 <= address - low < len(payload)
            }
            if len(cells) != len(addresses):
                values[counter.id] = "<unreadable: the backup does not cover this counter>"
                continue
            raw = bytes(cells[address] for address in reversed(addresses))
            values[counter.id] = int.from_bytes(raw, "big")
        return values

    # --------------------------------------------------------------- writes

    def _apply_write(self, transport: Transport, counter: CounterSpec) -> tuple[bool, str]:
        """Write the reset values of the model, one cell at a time."""
        profile = self._require_profile(transport)
        if not profile.reset:
            return False, (
                "the maintenance database has no reset map for this model, so "
                "there is nothing to write"
            )

        written: list[int] = []
        for address in sorted(profile.reset):
            value = profile.reset[address]
            frame = build_frame(
                CMD_EEPROM,
                write_payload(profile.read_key, profile.write_key, address, value),
            )
            answer = transport.exchange(frame, timeout=CELL_TIMEOUT)
            if not write_acknowledged(answer):
                return False, f"the printer refused the write at address {address}"
            written.append(address)

        # The cache is stale now: the read-back must hit the printer again.
        self._cells = None

        # ":OK;" is not proof. Every cell is read back before claiming
        # success.
        failures: list[str] = []
        for address in written:
            actual = self.read_cell(transport, profile, address)
            expected = profile.reset[address]
            if actual != expected:
                failures.append(f"{address}: expected {expected}, read {actual}")

        if failures:
            return False, "the write could not be confirmed: " + ", ".join(failures)

        # Some models keep an overflow flag next to the counters. Zeroing
        # the counters is not enough: the flag has to be cleared as well,
        # or the printer keeps reporting the pad as full.
        committed, message = self._apply_commit(transport, profile)
        if not committed:
            return False, message

        return True, f"{len(written)} cell(s) written and confirmed"

    def _apply_commit(self, transport: Transport, profile: EpsonModelProfile) -> tuple[bool, str]:
        """Clear the overflow flags that the reset leaves behind.

        The cell is read again after the counters have been written, so
        that the bits that belong to another state are preserved: only
        the bits of the mask are cleared. The write is confirmed by
        reading the cell back, because an acknowledgement is not proof.
        """
        for address, mask in sorted(profile.commit.items()):
            current = self.read_cell(transport, profile, address)
            value = current & mask
            if value == current:
                continue
            frame = build_frame(
                CMD_EEPROM,
                write_payload(profile.read_key, profile.write_key, address, value),
            )
            answer = transport.exchange(frame, timeout=CELL_TIMEOUT)
            if not write_acknowledged(answer):
                return False, f"the printer refused the completion write at address {address}"
            actual = self.read_cell(transport, profile, address)
            if actual != value:
                return False, (
                    f"the completion write at address {address} could not be confirmed: "
                    f"expected {value}, read {actual}"
                )
        self._cells = None
        return True, ""

    def restore(self, transport: Transport, backup) -> RestoreResult:
        """Write a dated maintenance-memory image back into the tracked cells.

        Only the cells the model profile tracks are written: reset map,
        completion flags, counters and usage counters. The rest of the
        window is left alone, because writing a cell nobody documented is
        how a printer becomes a brick.

        Every write is acknowledged and then read back. A cell the printer
        refuses, or a value that does not stick, is reported; the function
        never claims success from ``:OK;`` alone.
        """
        profile = self._require_profile(transport)
        payload = backup.payload
        if not payload:
            return RestoreResult(failed=("the backup is empty",))

        if self._window == (0, 0):
            self.read_storage(transport)
        base = int(backup.header.extra.get("base", self._window[0]) or self._window[0])

        # Read the current state once, so an already-matching cell is not
        # rewritten. A restore is not a reset: the goal is to make the
        # printer match the backup, not to touch every byte.
        self._cells = None
        current = self.read_cells(transport, profile)

        targets: list[tuple[int, int, int]] = []
        failed: list[str] = []
        for address in sorted(profile.tracked_addresses):
            index = address - base
            if not 0 <= index < len(payload):
                failed.append(f"{address}: not covered by the backup")
                continue
            expected = payload[index] & 0xFF
            before = current.get(address)
            if before == expected:
                continue
            targets.append((address, before if before is not None else -1, expected))

        written: list[int] = []
        for address, _before, expected in targets:
            frame = build_frame(
                CMD_EEPROM,
                write_payload(profile.read_key, profile.write_key, address, expected),
            )
            answer = transport.exchange(frame, timeout=CELL_TIMEOUT)
            if not write_acknowledged(answer):
                failed.append(f"{address}: the printer refused the write")
                continue
            written.append(address)

        # ":OK;" is not proof: read every written cell back.
        self._cells = None
        for address in written:
            expected = payload[address - base] & 0xFF
            try:
                actual = self.read_cell(transport, profile, address)
            except TransportError as exc:
                failed.append(f"{address}: read-back failed ({exc})")
                continue
            if actual != expected:
                failed.append(f"{address}: expected {expected}, read {actual}")

        if failed:
            return RestoreResult(
                written=tuple(written),
                failed=tuple(failed),
                message="restore could not be confirmed: " + "; ".join(failed),
            )
        if not written:
            return RestoreResult(
                message="the maintenance memory already matches the backup",
            )
        return RestoreResult(
            written=tuple(written),
            message=f"{len(written)} cell(s) restored and confirmed",
        )
