# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the driver layer."""

from __future__ import annotations

import pytest

from prnreset.core.driver import get_driver
from prnreset.core.manifest import build_registry
from prnreset.core.transport import Transport, TransportInfo


class FakeTransport(Transport):
    """Transport returning a canned answer."""

    def __init__(self, answer: bytes = b"") -> None:
        self.answer = answer
        self.written: list[bytes] = []
        self.info = TransportInfo(kind="fake", identifier="fake:0", description="Fake")

    def open(self) -> None:
        pass

    def close(self) -> None:
        pass

    def write(self, data: bytes) -> int:
        self.written.append(data)
        return len(data)

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        return b""

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        if data:
            self.written.append(data)
        return self.answer


@pytest.fixture
def registry():
    return build_registry()


def test_every_brand_has_a_driver(registry) -> None:
    for manifest in registry.all():
        driver = get_driver(manifest)
        assert driver.brand == manifest.brand


def test_generic_driver_detects_via_pjl(registry) -> None:
    manifest = registry.require("epson.et-2750")
    driver = get_driver(manifest)
    transport = FakeTransport(
        b"@PJL INFO ID\r\nMFG:EPSON;MDL:EPSON ET-2750;CMD:ESCPL2;CLS:PRINTER\r\n"
    )
    detection = driver.detect(transport)
    assert detection.matched
    assert detection.identity["MFG"] == "EPSON"


def test_match_identity_scores() -> None:
    registry = build_registry()
    driver = get_driver(registry.require("epson.et-2750"))
    assert driver.match_identity({"MDL": "EPSON ET-2750"}) > 0.8
    assert driver.match_identity({"MDL": "ET-2750"}) > 0.8
    assert driver.match_identity({"MDL": "Brother HL-L2350DW"}) == 0.0
    assert driver.match_identity({}) == 0.0


def test_driver_probes_identity(registry) -> None:
    manifest = registry.require("kyocera.ecosys-m2040dn")
    driver = get_driver(manifest)
    transport = FakeTransport(b"@PJL INFO ID\r\nMFG:KYOCERA;MDL:ECOSYS M2040dn;CLS:PRINTER\r\n")
    identity = driver.probe_identity(transport)
    assert identity["MDL"] == "ECOSYS M2040dn"
    assert transport.written, "the driver must send a PJL query"
