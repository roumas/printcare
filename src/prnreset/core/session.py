# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Session orchestration.

A :class:`PrinterSession` ties together: a manifest, a driver, a transport and
the safety policy. It is the object the GUI and the CLI both drive, and it is
the only place where a write can happen.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from typing import Any

from prnreset.core.backup import Backup
from prnreset.core.discovery import DiscoveredDevice
from prnreset.core.driver import CounterReading, DetectionResult, Driver, WriteOutcome
from prnreset.core.epson_snmp import EpsonCtrlSnmpTransport
from prnreset.core.epson_status import InkLevel
from prnreset.core.epson_usage import UsageReading
from prnreset.core.epson_usb import EpsonCtrlUsbTransport
from prnreset.core.faults import FaultReport, read_faults
from prnreset.core.firmware import FirmwareInfo, firmware_info
from prnreset.core.http import HttpTransport
from prnreset.core.models import CounterKind, CounterSpec, PrinterManifest
from prnreset.core.plan import MaintenancePlan
from prnreset.core.safety import SafetyPolicy
from prnreset.core.snmp import SnmpTransport
from prnreset.core.tcp import TcpTransport
from prnreset.core.transport import Transport, TransportError
from prnreset.core.usb import UsbTransport

__all__ = ["PrinterSession", "build_transport"]


def build_transport(
    device: DiscoveredDevice,
    manifest: PrinterManifest,
) -> Transport:
    """Create the transport matching a discovered device."""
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
        """Open the transport and identify the printer."""
        self.transport.open()
        self.detection = self.driver.detect(self.transport)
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

    def fault_report(self) -> FaultReport:
        """Read the state of the printer and explain every code it reports."""
        return read_faults(
            self.driver,
            self.transport,
            brand=self.manifest.brand,
            device=self.device.description,
            model=self.manifest.model,
        )

    def firmware_info(self) -> FirmwareInfo:
        """Read the installed firmware revision and its official source."""
        return firmware_info(
            self.driver,
            self.transport,
            brand=self.manifest.brand,
            model=self.manifest.model,
        )

    # -------------------------------------------------------------- backup

    def take_backup(self, tool_version: str = "0.1.0") -> Backup:
        """Capture the raw maintenance storage of the printer."""
        self.backup = self.driver.backup(self.transport, tool_version=tool_version)
        if self.policy.audit:
            self.policy.audit.record(
                action="backup",
                outcome="ok",
                device_key=self.device.device_key,
                manifest_id=self.manifest.id,
                details={"size": len(self.backup.payload)},
            )
        return self.backup

    def has_verified_backup(self) -> bool:
        return self.backup is not None and self.backup.verify()

    # -------------------------------------------------------------- writes

    def write_counter(
        self,
        counter_id: str,
        *,
        physical_part_replaced: bool = False,
        on_leased_or_shared_device: bool = False,
    ) -> WriteOutcome:
        """Reset one counter, going through the safety policy."""
        counter = self.manifest.counter(counter_id)
        if counter is None:
            raise TransportError(f"unknown counter: {counter_id}")

        if counter.kind in (CounterKind.EEPROM, CounterKind.FLASH) and (
            self.backup is None or not self.backup.verify()
        ):
            # A backup is mandatory before touching raw storage.
            self.take_backup()

        return self.driver.write_counter(
            self.transport,
            counter,
            policy=self.policy,
            device_key=self.device.device_key,
            target_description=self.device.description,
            physical_part_replaced=physical_part_replaced,
            on_leased_or_shared_device=on_leased_or_shared_device,
            backup=self.backup,
        )

    # -------------------------------------------------------------- helpers

    def counter_specs(self) -> list[CounterSpec]:
        return list(self.manifest.counters)

    def decoded_storage_values(self, payload: bytes) -> dict[str, Any]:
        """Decode every byte counter from a raw payload."""
        return self.driver.decode_storage_values(payload)
