# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the Lexmark support: supply page parser and driver."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from prnreset.core.driver import get_driver
from prnreset.core.lexmark import LexmarkSupply, normalize_label, parse_supplies
from prnreset.core.manifest import build_registry
from prnreset.core.models import CounterKind, CounterSpec
from prnreset.core.transport import Transport, TransportInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


#: The real page of a Lexmark CX510de, in French, reduced to its tables.
FRENCH_PAGE = """
<HTML><HEAD><meta content="text/html; charset=UTF-8"><title>Printer Status</title></HEAD>
<body>
<h3>Etat des fournitures - <a href="/cgi-bin/dynamic/printer/SuppliesStatus.html">Actualiser</a></h3>
<table class="status_table">
<tr><th colspan="7">&nbsp;</th></tr>
<TR><TD WIDTH="30%" COLSPAN=2><B>Cartouche cyan</B></TD>
<TD width="25%">
<TABLE borderColor=#000000 cellSpacing=0 width="100%" border=1><TBODY>
<TR><TD width="10%" bgColor=#00ffff title=10%>&nbsp;</TD>
<TD width="90%" bgColor=#ffffff title=10%>&nbsp;</TD>
</TR></TBODY></TABLE></TD><TD width="5%"></TD><TD width="5%"></TD>
<TD width="10%"><IMG SRC="/cgi-bin/dynamic/printer/images/stopicon.jpg"></TD>
<TD>&nbsp;<B>Très bas, 135 pages restantes (estimation)</B></TD></TR>
<TR><TD WIDTH="30%" COLSPAN=2><B>Cartouche magenta</B></TD>
<TD width="25%">
<TABLE borderColor=#000000 cellSpacing=0 width="100%" border=1><TBODY>
<TR><TD width="30%" bgColor=#ff00ff title=30%>&nbsp;</TD>
<TD width="70%" bgColor=#ffffff title=30%>&nbsp;</TD>
</TR></TBODY></TABLE></TD><TD width="5%"></TD><TD width="5%"></TD>
<TD width="10%"></TD><TD></TD></TR>
<TR><TD WIDTH="30%" COLSPAN=2><B>Kit maintenance</B></TD>
<TD width="25%">
<TABLE borderColor=#000000 cellSpacing=0 width="100%" border=1><TBODY>
<TR><TD width="100%" bgColor=#000000 title=100%>&nbsp;</TD></TR></TBODY></TABLE></TD>
<TD width="5%"></TD><TD width="5%"></TD><TD width="10%"></TD><TD></TD></TR></table>
<table width="675" height="20" border=0>
<tr><td width=30%><B>Autre:</B></TD><td><B>Etat:</B></TD></tr></table>
<table class="status_table">
<TR><TD WIDTH="30%"><P>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Kit trait. image</P></TD>
<TD width="20%"><TABLE borderColor=#009900 cellspacing=0 border=1 width="100%"><TBODY>
<TR><TD width="25%" align="center" bgColor=#009900><B>OK</B>&nbsp;</TD></TR>
</TBODY></TABLE></TD><TD COLSPAN=3>&nbsp;</TD></TR>
<TR><TD WIDTH="30%"><P>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Bouteille récup. toner</P></TD>
<TD width="20%"><TABLE borderColor=#009900 cellspacing=0 border=1 width="100%"><TBODY>
<TR><TD width="25%" align="center" bgColor=#009900><B>OK</B>&nbsp;</TD></TR>
</TBODY></TABLE></TD><TD COLSPAN=3>&nbsp;</TD></TR></table>
<table class="status_table">
<tr><th colspan="2">&nbsp;</th></tr>
<TR><TD WIDTH="30%"><B>Cartouche cyan</B></TD></TR><TR>
<TD WIDTH="30%"><P>&nbsp;Durée vie restante</P></TD><TD>~10%</TD></TR><TR>
<TD width="30%"><P>&nbsp;Capacité cartouche</P></TD>
<TD>Jusqu'à 2000 pages à environ 5 % de couverture</TD></TR><TR>
<TD width="30%"><P>&nbsp;No de série</P></TD><TD>CAP152331EB1</TD></TR><TR>
<TD width="30%"><P>&nbsp;Type</P></TD><TD>Original</TD></TR>
</table>
</BODY></HTML>
"""

#: The same page, in English, as an English printer would show it.
ENGLISH_PAGE = """
<HTML><HEAD><title>Printer Status</title></HEAD><body>
<table class="status_table">
<TR><TD WIDTH="30%" COLSPAN=2><B>Black cartridge</B></TD>
<TD width="25%"><TABLE border=1><TBODY><TR>
<TD width="40%" bgColor=#000000 title=40%>&nbsp;</TD>
<TD width="60%" bgColor=#ffffff title=40%>&nbsp;</TD>
</TR></TBODY></TABLE></TD><TD></TD><TD></TD><TD></TD><TD></TD></TR>
<TR><TD WIDTH="30%" COLSPAN=2><B>Maintenance kit</B></TD>
<TD width="25%"><TABLE border=1><TBODY><TR>
<TD width="100%" bgColor=#000000 title=100%>&nbsp;</TD>
</TR></TBODY></TABLE></TD><TD></TD><TD></TD><TD></TD><TD></TD></TR></table>
<table class="status_table">
<TR><TD WIDTH="30%"><P>&nbsp;Waste toner bottle</P></TD>
<TD width="20%"><TABLE border=1><TBODY><TR>
<TD width="25%" align="center" bgColor=#009900><B>OK</B>&nbsp;</TD></TR>
</TBODY></TABLE></TD><TD COLSPAN=3>&nbsp;</TD></TR></table>
<table class="status_table">
<TR><TD WIDTH="30%"><B>Black cartridge</B></TD></TR><TR>
<TD WIDTH="30%"><P>&nbsp;Remaining life</P></TD><TD>~40%</TD></TR><TR>
<TD width="30%"><P>&nbsp;Cartridge capacity</P></TD>
<TD>Up to 8000 pages at approximately 5% coverage</TD></TR><TR>
<TD width="30%"><P>&nbsp;Serial number</P></TD><TD>CAH17039316C</TD></TR><TR>
<TD width="30%"><P>&nbsp;Type</P></TD><TD>Original</TD></TR>
</table>
</BODY></HTML>
"""


class FakeSession:
    """The HTTP session of a transport, serving a canned page."""

    def __init__(self, html: str) -> None:
        self.html = html
        self.calls: list[str] = []

    def text(self, path: str) -> str:
        self.calls.append(path)
        return self.html

    def close(self) -> None:
        return None


class FakeHttpTransport(Transport):
    """A transport that serves a canned page."""

    supports_pjl = False

    def __init__(self, html: str) -> None:
        self.html = html
        self.session = FakeSession(html)
        self.info = TransportInfo(kind="http", identifier="http://fake", description="fake")

    def open(self) -> None:
        return None

    def close(self) -> None:
        return None

    def write(self, data: bytes) -> int:
        return len(data)

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        return self.html.encode("utf-8")[:size]

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        return self.html.encode("utf-8")


# --------------------------------------------------------------------- parser


def test_normalize_label_drops_accents_and_separators() -> None:
    assert normalize_label("Kit trait. image") == "kittraitimage"
    assert normalize_label("Durée vie restante") == "dureevierestante"
    assert normalize_label("Bouteille récup. toner") == normalize_label("Bouteille recup. toner")


def test_parse_supplies_reads_the_levels() -> None:
    supplies = parse_supplies(FRENCH_PAGE)
    assert supplies["toner_cyan"].life_percent == 10
    assert supplies["toner_magenta"].life_percent == 30
    assert supplies["maintenance_kit"].life_percent == 100


def test_parse_supplies_reads_the_estimated_pages() -> None:
    supplies = parse_supplies(FRENCH_PAGE)
    assert supplies["toner_cyan"].pages_remaining == 135
    assert "Très bas" in (supplies["toner_cyan"].status or "")


def test_parse_supplies_reads_the_details() -> None:
    supplies = parse_supplies(FRENCH_PAGE)
    cyan = supplies["toner_cyan"]
    assert cyan.serial == "CAP152331EB1"
    assert cyan.kind == "Original"
    assert cyan.capacity is not None
    assert "2000" in cyan.capacity


def test_parse_supplies_reads_the_parts_without_a_level() -> None:
    supplies = parse_supplies(FRENCH_PAGE)
    assert supplies["imaging_kit"].status == "OK"
    assert supplies["waste_toner"].status == "OK"
    assert supplies["imaging_kit"].life_percent is None


def test_parse_supplies_understands_the_english_labels() -> None:
    supplies = parse_supplies(ENGLISH_PAGE)
    assert supplies["toner_black"].life_percent == 40
    assert supplies["toner_black"].serial == "CAH17039316C"
    assert supplies["toner_black"].capacity is not None
    assert supplies["maintenance_kit"].life_percent == 100
    assert supplies["waste_toner"].status == "OK"


def test_parse_supplies_ignores_an_empty_page() -> None:
    assert parse_supplies("<html><body>nothing here</body></html>") == {}


def test_supply_field_accessor() -> None:
    supply = LexmarkSupply(key="toner_black", label="Cartouche noire", life_percent=40)
    assert supply.field("life_percent") == 40
    assert supply.field("serial") is None


# --------------------------------------------------------------------- driver


def _manifest():
    registry = build_registry()
    manifest = registry.get("lexmark.cx510de")
    assert manifest is not None
    return manifest


def test_manifest_declares_the_lexmark_counters() -> None:
    manifest = _manifest()
    assert manifest.brand == "lexmark"
    assert manifest.verified
    ids = {counter.id for counter in manifest.counters}
    assert {"toner_cyan", "toner_black", "maintenance_kit", "imaging_kit"} <= ids
    for counter in manifest.counters:
        assert counter.kind is CounterKind.HTTP
        assert counter.parser == "lexmark-supplies"
        assert counter.selector
        assert not counter.writable


def test_driver_is_registered() -> None:
    driver = get_driver(_manifest())
    assert driver.brand == "lexmark"
    assert driver.supports_read
    assert not driver.supports_write


def test_driver_reads_the_counters() -> None:
    driver = get_driver(_manifest())
    transport = FakeHttpTransport(FRENCH_PAGE)
    readings = {reading.counter_id: reading for reading in driver.read_counters(transport)}
    assert readings["toner_cyan"].value == 10
    assert readings["toner_magenta"].value == 30
    assert readings["maintenance_kit"].value == 100
    assert readings["imaging_kit"].value == "OK"
    assert readings["waste_toner"].value == "OK"


def test_driver_fetches_the_page_only_once() -> None:
    driver = get_driver(_manifest())
    transport = FakeHttpTransport(FRENCH_PAGE)
    driver.read_counters(transport)
    assert transport.session.calls == ["/cgi-bin/dynamic/printer/SuppliesStatus.html"]


def test_driver_reports_a_part_the_printer_does_not_have() -> None:
    driver = get_driver(_manifest())
    counter = CounterSpec(
        id="missing",
        label={"en": "Missing"},
        kind=CounterKind.HTTP,
        url="/cgi-bin/dynamic/printer/SuppliesStatus.html",
        parser="lexmark-supplies",
        selector="toner_brown",
        field="life_percent",
    )
    reading = driver.read_counter(FakeHttpTransport(FRENCH_PAGE), counter)
    assert reading.value is None
    assert reading.error is not None


def test_driver_reports_a_transport_error() -> None:
    driver = get_driver(_manifest())
    counter = CounterSpec(
        id="toner_cyan",
        label={"en": "Cyan"},
        kind=CounterKind.HTTP,
        url="/cgi-bin/dynamic/printer/SuppliesStatus.html",
        parser="lexmark-supplies",
        selector="toner_cyan",
        field="life_percent",
    )

    class BrokenSession:
        def text(self, path: str) -> str:
            from prnreset.core.transport import ProtocolError

            raise ProtocolError("the printer stopped answering")

    transport = FakeHttpTransport(FRENCH_PAGE)
    transport.session = BrokenSession()  # type: ignore[assignment]
    reading = driver.read_counter(transport, counter)
    assert reading.value is None
    assert "stopped answering" in (reading.error or "")


@pytest.mark.parametrize(
    "selector,field,expected",
    [
        ("toner_cyan", "life_percent", 10),
        ("toner_cyan", "pages_remaining", 135),
        ("toner_cyan", "serial", "CAP152331EB1"),
        ("toner_cyan", "kind", "Original"),
        ("imaging_kit", "status", "OK"),
    ],
)
def test_driver_reads_every_field(selector: str, field: str, expected) -> None:
    counter = CounterSpec(
        id="probe",
        label={"en": "Probe"},
        kind=CounterKind.HTTP,
        url="/cgi-bin/dynamic/printer/SuppliesStatus.html",
        parser="lexmark-supplies",
        selector=selector,
        field=field,
    )
    driver = get_driver(_manifest())
    reading = driver.read_counter(FakeHttpTransport(FRENCH_PAGE), counter)
    assert reading.value == expected
