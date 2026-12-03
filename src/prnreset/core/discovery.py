# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Device discovery.

Scans the local machine for printers reachable over USB, and (when the user
asks for it) probes a network range over TCP/9100 and SNMP.

The network scan is **opt-in**, bounded, and clearly reported. It only ever
touches hosts the user explicitly typed in.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from prnreset.core import pjl
from prnreset.core.transport import TransportError

__all__ = [
    "DiscoveredDevice",
    "discover_http",
    "discover_network",
    "discover_snmp",
    "discover_usb",
    "discover_usbprint",
    "probe_host",
    "probe_http_host",
    "probe_snmp_host",
]


@dataclass
class DiscoveredDevice:
    """A printer candidate found on this machine or network."""

    kind: str  # "usb" | "tcp" | "snmp" | "http"
    identifier: str
    description: str
    manufacturer: str = ""
    product: str = ""
    serial: str = ""
    identity: dict[str, str] = field(default_factory=dict)
    manifest_id: str = ""
    confidence: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def model(self) -> str:
        return self.identity.get("MDL") or self.identity.get("MODEL") or self.product

    @property
    def device_key(self) -> str:
        return f"{self.kind}:{self.identifier}"


def discover_usb() -> list[DiscoveredDevice]:
    """List USB devices that look like printers."""
    from prnreset.core.usb import list_usb_printers

    devices: list[DiscoveredDevice] = []
    try:
        raw = list_usb_printers()
    except TransportError:
        return []

    for item in raw:
        identifier = f"{item['vid']}:{item['pid']}"
        devices.append(
            DiscoveredDevice(
                kind="usb",
                identifier=identifier,
                description=item.get("product") or f"USB device {identifier}",
                manufacturer=item.get("manufacturer", ""),
                product=item.get("product", ""),
                serial=item.get("serial", ""),
                extra={
                    "bus": item.get("bus"),
                    "address": item.get("address"),
                    "has_printer_class": item.get("has_printer_class"),
                    "has_vendor_class": item.get("has_vendor_class"),
                },
            )
        )
    return devices


def discover_usbprint() -> list[DiscoveredDevice]:
    """List the Windows USB printer interfaces.

    These are the interfaces the Epson ``EPSON-CTRL`` protocol runs on.
    Enumerating them requires no driver replacement.
    """
    from prnreset.core.usbprint import list_usbprint_devices

    try:
        raw = list_usbprint_devices()
    except TransportError:
        return []

    return [
        DiscoveredDevice(
            kind="usbprint",
            identifier=device.path,
            description=device.description or device.path,
            extra={"path": device.path},
        )
        for device in raw
    ]


def probe_snmp_host(
    host: str,
    community: str = "public",
    port: int = 161,
    timeout: float = 1.5,
) -> DiscoveredDevice | None:
    """Probe one host with the Epson model-name OID.

    A printer that answers this OID is an Epson that exposes the
    ``EPSON-CTRL`` channel over SNMP.
    """
    from prnreset.core.epson_snmp import EpsonCtrlSnmpTransport
    from prnreset.core.snmp import SnmpError

    transport = EpsonCtrlSnmpTransport(host, community=community, port=port, timeout=timeout)
    try:
        model = transport.model_name()
    except (SnmpError, TransportError):
        return None
    if not model:
        return None

    return DiscoveredDevice(
        kind="snmp",
        identifier=f"{host}:{port}",
        description=model,
        manufacturer="EPSON",
        product=model,
        extra={"host": host, "port": port, "community": community},
    )


def discover_snmp(
    hosts: list[str],
    *,
    community: str = "public",
    port: int = 161,
    timeout: float = 1.5,
    max_workers: int = 32,
) -> list[DiscoveredDevice]:
    """Probe an explicit list of hosts over SNMP.

    Only the addresses the user supplied are contacted.
    """
    targets = _expand_hosts(hosts)
    if not targets:
        return []

    found: list[DiscoveredDevice] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = pool.map(
            lambda h: probe_snmp_host(h, community=community, port=port, timeout=timeout),
            targets,
        )
        for result in results:
            if result is not None:
                found.append(result)
    return found


def probe_host(host: str, port: int = 9100, timeout: float = 1.5) -> DiscoveredDevice | None:
    """Probe one host with a PJL identity request over TCP."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(pjl.info_id())
            chunks: list[bytes] = []
            try:
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    if len(b"".join(chunks)) > 8192:
                        break
            except TimeoutError:
                pass
    except OSError:
        return None

    payload = b"".join(chunks)
    identity = pjl.parse_device_id(payload)
    if not identity:
        return None

    model = identity.get("MDL") or identity.get("MODEL") or "unknown"
    return DiscoveredDevice(
        kind="tcp",
        identifier=f"{host}:{port}",
        description=model,
        manufacturer=identity.get("MFG", ""),
        product=model,
        identity=identity,
    )


def probe_http_host(
    host: str,
    port: int = 80,
    timeout: float = 3.0,
) -> DiscoveredDevice | None:
    """Probe the embedded web server of a printer and read its model name.

    The page has to look like a printer interface: a title, and the word
    « printer » somewhere in it. That is enough to tell a printer apart
    from the router that happens to answer on the same address.
    """
    from prnreset.core.http import HttpSession

    base = f"http://{host}" if port in (80, None) else f"http://{host}:{port}"
    session = HttpSession(base, timeout=timeout, verify=False)
    try:
        html = session.text("/")
    except TransportError:
        return None
    finally:
        session.close()

    match = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    model = re.sub(r"\s+", " ", match.group(1)).strip()
    if not model:
        return None
    if "printer" not in html.lower() and "lexmark" not in model.lower():
        return None

    return DiscoveredDevice(
        kind="http",
        identifier=base,
        description=model,
        product=model,
        extra={"host": host, "base_url": base},
    )


def discover_http(
    hosts: list[str],
    *,
    port: int = 80,
    timeout: float = 3.0,
    max_workers: int = 16,
) -> list[DiscoveredDevice]:
    """Probe the embedded web servers of a list of hosts."""
    targets = _expand_hosts(hosts)
    if not targets:
        return []

    found: list[DiscoveredDevice] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = pool.map(
            lambda h: probe_http_host(h, port=port, timeout=timeout),
            targets,
        )
        for result in results:
            if result is not None:
                found.append(result)
    return found


def _expand_hosts(hosts: list[str]) -> list[str]:
    """Turn a list of hosts or CIDR ranges into a list of addresses."""
    targets: list[str] = []
    for entry in hosts:
        entry = entry.strip()
        if not entry:
            continue
        try:
            if "/" in entry:
                network = ipaddress.ip_network(entry, strict=False)
                targets.extend(str(addr) for addr in network.hosts())
            else:
                targets.append(entry)
        except ValueError:
            continue
    return targets


def discover_network(
    hosts: list[str],
    *,
    port: int = 9100,
    timeout: float = 1.5,
    max_workers: int = 32,
) -> list[DiscoveredDevice]:
    """Probe an explicit list of hosts or CIDR ranges.

    Only the addresses the user supplied are contacted.
    """
    targets = _expand_hosts(hosts)
    if not targets:
        return []

    found: list[DiscoveredDevice] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = pool.map(lambda h: probe_host(h, port=port, timeout=timeout), targets)
        for result in results:
            if result is not None:
                found.append(result)
    return found
