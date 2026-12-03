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
    manifest = registry.require(manifest_id)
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
