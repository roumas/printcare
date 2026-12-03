# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Device discovery.

Scans the local machine for printers reachable over USB, and probes a
network range over TCP/9100, SNMP and HTTP.

The network scan is **bounded** and clearly reported. It only ever
touches hosts the user explicitly typed in, or the local networks the
machine is attached to — never anything beyond them.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import subprocess
from collections.abc import Callable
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
    "local_subnets",
    "probe_host",
    "probe_http_host",
    "probe_snmp_host",
]

#: The IPv4 address of an adapter, in the English or the French wording.
_ADDRESS_RE = re.compile(r"(?i)\bipv4\b[^\r\n:]*:\s*(\d{1,3}(?:\.\d{1,3}){3})")

#: The subnet mask, in the English ("Subnet Mask") or the French
#: ("Masque de sous-réseau") wording.
_MASK_RE = re.compile(r"(?i)\b(?:masque|mask)\b[^\r\n:]*:\s*(\d{1,3}(?:\.\d{1,3}){3})")

#: An adapter title, at the left margin.
_ADAPTER_RE = re.compile(r"^(?P<name>[^\s].*?):\s*$")

#: The adapters that are not a real network: a printer is never behind
#: them, and probing them only wastes time.
_VIRTUAL_ADAPTERS = (
    "vethernet",
    "hyper-v",
    "wsl",
    "vmware",
    "virtualbox",
    "loopback",
    "boucle",
    "pseudo",
    "teredo",
    "isatap",
)

#: A network bigger than this is not scanned: 512 hosts is already
#: several minutes of probing.
_MAX_HOSTS = 512

#: The families whose network firmware understands PJL on port 9100.
#:
#: PJL is safe on those: the printer parses the request and answers it.
#: The list is a whitelist because the opposite case is expensive — an
#: inkjet has no PJL interpreter, so it treats whatever arrives on 9100
#: as a print job. A blind ``@PJL INFO ID`` therefore comes out of an
#: Epson as a page of text, which is exactly what this list prevents.
_PJL_FAMILIES = (
    "hp",
    "hewlett",
    "laserjet",
    "lexmark",
    "kyocera",
    "ricoh",
    "xerox",
    "brother",
    "samsung",
    "dell",
    "konica",
    "minolta",
    "sharp",
    "toshiba",
    "oki",
    "canon",
    "imagerunner",
    "imageclass",
    "workcentre",
    "workcenter",
)

#: Markers of an inkjet, or of a family known to print raw 9100 data.
#: They are checked before :data:`_PJL_FAMILIES`, so a description that
#: carries both (a Canon PIXMA, say) is still refused.
_INKJET_MARKERS = (
    "epson",
    "inkjet",
    "pixma",
    "maxify",
    "imageprograf",
    "stylus",
    "ecotank",
    "workforce",
    "expression",
    "surecolor",
    "deskjet",
    "officejet",
    "envy",
    "mfc-j",
    "dcp-j",
    "hl-j",
)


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


def local_subnets() -> list[str]:
    """The IPv4 networks this machine is attached to.

    On Windows the information comes from ``ipconfig``: every adapter
    gives an address and a subnet mask. Loopback, link-local and
    virtual adapters are left out — there is no printer behind them.

    The result is a list of CIDR strings, ready for :func:`_expand_hosts`.
    """
    networks: list[str] = []
    seen: set[str] = set()

    for address, mask in _adapter_networks(_read_ipconfig()):
        try:
            interface = ipaddress.ip_interface(f"{address}/{mask}")
        except ValueError:
            continue
        network = interface.network
        if network.is_loopback or interface.ip.is_link_local:
            continue
        if network.num_addresses - 2 > _MAX_HOSTS:
            continue
        text = str(network)
        if text not in seen:
            seen.add(text)
            networks.append(text)
    return networks


def _read_ipconfig() -> str:
    """The output of ``ipconfig``, whatever the language of Windows."""
    try:
        result = subprocess.run(
            ["ipconfig"],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    # The console code page is not UTF-8 on a French Windows: the
    # labels are decoded leniently, and the ones this parser looks for
    # are plain ASCII anyway.
    return result.stdout.decode("latin-1", errors="replace")


def _adapter_networks(output: str) -> list[tuple[str, str]]:
    """Pair the IPv4 addresses of ``ipconfig`` with their subnet mask.

    An address is only kept when the adapter it belongs to is a real
    network, and when a mask follows it.
    """
    pairs: list[tuple[str, str]] = []
    current_name = ""
    pending_address: str | None = None

    for line in output.splitlines():
        title = _ADAPTER_RE.match(line)
        if title:
            current_name = title.group("name").lower()
            pending_address = None
            continue

        address = _ADDRESS_RE.search(line)
        if address:
            pending_address = address.group(1)
            continue

        mask = _MASK_RE.search(line)
        if mask and pending_address:
            if not any(marker in current_name for marker in _VIRTUAL_ADAPTERS):
                pairs.append((pending_address, mask.group(1)))
            pending_address = None

    return pairs


def discover_snmp(
    hosts: list[str],
    *,
    community: str = "public",
    port: int = 161,
    timeout: float = 1.5,
    max_workers: int = 32,
    cancel: Callable[[], bool] | None = None,
) -> list[DiscoveredDevice]:
    """Probe an explicit list of hosts over SNMP.

    Only the addresses the user supplied are contacted.
    """
    targets = _expand_hosts(hosts)
    if not targets:
        return []

    def probe(host: str) -> DiscoveredDevice | None:
        if cancel is not None and cancel():
            return None
        return probe_snmp_host(host, community=community, port=port, timeout=timeout)

    found: list[DiscoveredDevice] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = pool.map(probe, targets)
        for result in results:
            if result is not None:
                found.append(result)
    return found


def probe_host(
    host: str,
    port: int = 9100,
    timeout: float = 1.5,
    *,
    description: str | None = None,
    allow_unknown: bool = False,
) -> DiscoveredDevice | None:
    """Probe one host with a PJL identity request over TCP.

    PJL is only sent to a host that has already identified itself as a
    PJL printer. The request is plain text on port 9100, and a printer
    without a PJL interpreter prints it instead of answering: this is how
    a scan used to leave a page of ``@PJL INFO ID`` in an Epson.

    The host is identified through SNMP ``sysDescr`` first. When it does
    not answer — or answers with an inkjet family — the port is never
    opened. ``description`` lets a caller that already knows the
    ``sysDescr`` skip the extra round-trip. ``allow_unknown`` is reserved
    for an explicit, user-requested probe; the automatic scan never sets
    it.
    """
    if description is None:
        description = _snmp_description(host, timeout=timeout)
    if description:
        if not _speaks_pjl(description):
            return None
    elif not allow_unknown:
        return None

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


def _snmp_description(
    host: str,
    *,
    community: str = "public",
    snmp_port: int = 161,
    timeout: float = 1.5,
) -> str:
    """The ``sysDescr`` of a host, or an empty string when it does not answer."""
    from prnreset.core.snmp import SnmpError, SnmpTransport

    transport = SnmpTransport(
        host,
        community=community,
        port=snmp_port,
        timeout=timeout,
    )
    try:
        return transport.model_name()
    except (SnmpError, TransportError, OSError):
        return ""


def _speaks_pjl(description: str) -> bool:
    """Whether the description names a family whose 9100 port parses PJL."""
    text = description.lower()
    if any(marker in text for marker in _INKJET_MARKERS):
        return False
    return any(marker in text for marker in _PJL_FAMILIES)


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
    max_workers: int = 32,
    cancel: Callable[[], bool] | None = None,
) -> list[DiscoveredDevice]:
    """Probe the embedded web servers of a list of hosts."""
    targets = _expand_hosts(hosts)
    if not targets:
        return []

    def probe(host: str) -> DiscoveredDevice | None:
        if cancel is not None and cancel():
            return None
        return probe_http_host(host, port=port, timeout=timeout)

    found: list[DiscoveredDevice] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = pool.map(probe, targets)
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
    cancel: Callable[[], bool] | None = None,
) -> list[DiscoveredDevice]:
    """Probe an explicit list of hosts or CIDR ranges.

    Only the addresses the user supplied are contacted.
    """
    targets = _expand_hosts(hosts)
    if not targets:
        return []

    def probe(host: str) -> DiscoveredDevice | None:
        if cancel is not None and cancel():
            return None
        return probe_host(host, port=port, timeout=timeout)

    found: list[DiscoveredDevice] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = pool.map(probe, targets)
        for result in results:
            if result is not None:
                found.append(result)
    return found
