# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the session layer: target binding and transport building."""

from __future__ import annotations

from prnreset.core.discovery import DiscoveredDevice
from prnreset.core.driver import get_driver
from prnreset.core.manifest import build_registry
from prnreset.core.models import CounterKind
from prnreset.core.safety import SafetyPolicy
from prnreset.core.session import PrinterSession, build_transport


def _session(device: DiscoveredDevice, manifest_id: str) -> PrinterSession:
    registry = build_registry()
    # ``resolve`` accepts a manifest id and a model name, and falls back to
    # the generated manifests of the maintenance databases.
    manifest = registry.resolve(manifest_id)
    assert manifest is not None, f"unknown manifest: {manifest_id!r}"
    transport = build_transport(device, manifest)
    return PrinterSession(
        device=device,
        manifest=manifest,
        driver=get_driver(manifest),
        transport=transport,
        policy=SafetyPolicy(),
    )


def test_session_binds_the_host_to_the_driver() -> None:
    device = DiscoveredDevice(
        kind="tcp",
        identifier="192.168.0.48:9100",
        description="Lexmark CX510de",
        extra={"host": "192.168.0.48"},
    )
    session = _session(device, "lexmark.cx510de")
    assert getattr(session.driver, "host", "") == "192.168.0.48"


def test_session_builds_the_web_address_of_the_printer() -> None:
    device = DiscoveredDevice(
        kind="tcp",
        identifier="192.168.0.48:9100",
        description="Lexmark CX510de",
        extra={"host": "192.168.0.48"},
    )
    session = _session(device, "lexmark.cx510de")
    assert getattr(session.driver, "base_url", "") == "http://192.168.0.48"


def test_session_uses_the_host_of_the_identifier() -> None:
    device = DiscoveredDevice(
        kind="tcp",
        identifier="192.168.0.48:9100",
        description="Lexmark CX510de",
    )
    session = _session(device, "lexmark.cx510de")
    assert getattr(session.driver, "host", "") == "192.168.0.48"


def test_session_leaves_a_usb_driver_alone() -> None:
    device = DiscoveredDevice(
        kind="usb",
        identifier="04b8:0106",
        description="EPSON ET-2750",
        extra={"path": "\\\\.\\USB#1"},
    )
    session = _session(device, "epson.et-2750")
    assert getattr(session.driver, "host", "") == ""
    assert getattr(session.driver, "base_url", "") == ""


def test_the_lexmark_manifest_is_read_over_http() -> None:
    registry = build_registry()
    manifest = registry.require("lexmark.cx510de")
    kinds = {counter.kind for counter in manifest.counters}
    assert kinds == {CounterKind.HTTP}


def test_binding_a_rebound_manifest_keeps_the_target() -> None:
    device = DiscoveredDevice(
        kind="tcp",
        identifier="192.168.0.48:9100",
        description="Lexmark CX510de",
        extra={"host": "192.168.0.48"},
    )
    session = _session(device, "lexmark.cx510de")
    session.driver = get_driver(session.manifest)
    session.bind_target()
    assert getattr(session.driver, "base_url", "") == "http://192.168.0.48"


def test_the_epson_snmp_lane_carries_the_vendor_protocol() -> None:
    from prnreset.core.epson_snmp import EpsonCtrlSnmpTransport

    device = DiscoveredDevice(
        kind="snmp",
        identifier="192.168.0.40:161",
        description="XP-700 Series",
        extra={"host": "192.168.0.40"},
    )
    session = _session(device, "XP-700 Series")
    assert isinstance(session.transport.inner, EpsonCtrlSnmpTransport)


def test_the_generic_snmp_lane_carries_the_mib() -> None:
    from prnreset.core.snmp import SnmpTransport

    device = DiscoveredDevice(
        kind="snmp",
        identifier="192.168.0.50:161",
        description="ECOSYS M2040dn",
        extra={"host": "192.168.0.50"},
    )
    session = _session(device, "kyocera.ecosys-m2040dn")
    assert isinstance(session.transport.inner, SnmpTransport)


def test_the_epson_never_goes_through_raw_tcp() -> None:
    # The EPSON-CTRL frame is only spoken over SNMP (encoded into an OID)
    # or over USB (IEEE 1284.4): raw TCP does not carry it.
    from prnreset.cli import _manifest_lane

    registry = build_registry()
    epson = registry.resolve("XP-700 Series")
    assert epson is not None
    assert _manifest_lane(epson) == "snmp"
    assert _manifest_lane(registry.require("lexmark.cx510de")) == "http"


def test_the_identity_falls_back_to_the_channel() -> None:
    # A channel that does not speak PJL still identifies the printer.
    from prnreset.core.transport import Transport, TransportInfo

    class NamedTransport(Transport):
        supports_pjl = False

        def __init__(self) -> None:
            self.info = TransportInfo(kind="fake", identifier="fake:0", description="Fake")

        def open(self) -> None:
            pass

        def close(self) -> None:
            pass

        def write(self, data: bytes) -> int:
            return len(data)

        def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
            return b""

        def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
            return b""

        def model_name(self) -> str:
            return "ECOSYS M2040dn"

    registry = build_registry()
    driver = get_driver(registry.require("kyocera.ecosys-m2040dn"))
    detection = driver.detect(NamedTransport())
    assert detection.matched
    assert detection.identity["MDL"] == "ECOSYS M2040dn"
