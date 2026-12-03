# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Lexmark driver.

Lexmark laser printers keep the state of their consumables in the **Embedded
Web Server** (EWS), the web interface that every networked Lexmark has had
for twenty years. The page ``/cgi-bin/dynamic/printer/SuppliesStatus.html``
lists the toner cartridges, the maintenance kit, the imaging kit and the waste
toner bottle with the life remaining on each of them.

The driver therefore does three things:

**Identify the printer.** Lexmark answers ``@PJL INFO ID`` with the bare
model name in quotes (``"Lexmark CX510de"``), which is not the usual
``MFG:…;MDL:…`` block; the PJL helper accepts that form. The embedded web
server titles its home page with the model as well, which gives a second
way in when PJL is not available.

**Read the counters.** The supply page is parsed as a document, not scraped
with a regular expression: the labels follow the language of the printer, so
the parser recognises the French and the English ones and reports canonical
part keys.

**Refuse to write.** The CX510 generation of the EWS exposes no maintenance
page and no reset endpoint: the reset of the maintenance kit is a procedure
on the machine itself, documented in the manifest. This driver therefore
never writes a Lexmark counter.
"""

from __future__ import annotations

import re

from prnreset.core.driver import CounterReading, DetectionResult, Driver, register_driver
from prnreset.core.http import HttpSession
from prnreset.core.lexmark import LexmarkSupply, parse_supplies
from prnreset.core.models import CounterKind, CounterSpec
from prnreset.core.transport import Transport, TransportError

__all__ = ["LEXMARK_VID", "LexmarkDriver"]

#: USB vendor id of Lexmark (Lexmark International, Inc.).
LEXMARK_VID = 0x043D

#: Name of the parser that reads the supply page of the EWS.
SUPPLIES_PARSER = "lexmark-supplies"


@register_driver
class LexmarkDriver(Driver):
    """Driver for Lexmark laser printers."""

    brand = "lexmark"
    usb_vids = (LEXMARK_VID,)
    supports_read = True
    #: No Lexmark model can be written by this project: the EWS of the
    #: supported generation exposes no reset endpoint at all.
    supports_write = False

    def __init__(self, manifest) -> None:
        super().__init__(manifest)
        #: Supply pages already fetched, keyed by URL.
        self._supplies: dict[str, dict[str, LexmarkSupply]] = {}

    # ------------------------------------------------------------ detection

    def detect(self, transport: Transport) -> DetectionResult:
        identity = self._identity(transport)
        model = identity.get("MDL") or identity.get("MODEL") or ""
        confidence = self.match_identity(identity) if identity else 0.0

        if not model:
            # The printer did not identify itself: the manifest is the only
            # thing left to describe it.
            model = self.manifest.model
            confidence = 0.5

        description = model or self.manifest.display_name
        return DetectionResult(
            matched=confidence > 0,
            manifest_id=self.manifest.id if confidence > 0 else "",
            device_key=transport.info.key(),
            description=description,
            identity=identity,
            confidence=confidence,
        )

    def _identity(self, transport: Transport) -> dict[str, str]:
        """Identify the printer, over PJL or over the embedded web server."""
        identity = self.probe_identity(transport)
        if identity:
            return identity

        try:
            html = self._fetch(transport, "/")
        except TransportError:
            return {}

        match = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
        if not match:
            return {}
        model = re.sub(r"\s+", " ", match.group(1)).strip()
        if not model:
            return {}
        return {"MDL": model, "MFG": "Lexmark"}

    # ---------------------------------------------------------------- reads

    def read_counter(self, transport: Transport, counter: CounterSpec) -> CounterReading:
        if counter.kind is CounterKind.HTTP and counter.parser == SUPPLIES_PARSER:
            return self._read_supply(transport, counter)
        return super().read_counter(transport, counter)

    def _read_supply(self, transport: Transport, counter: CounterSpec) -> CounterReading:
        assert counter.url is not None
        key = counter.selector or ""
        try:
            supplies = self._supplies_of(transport, counter.url)
        except TransportError as exc:
            return CounterReading(counter_id=counter.id, value=None, error=str(exc))

        supply = supplies.get(key)
        if supply is None:
            return CounterReading(
                counter_id=counter.id,
                value=None,
                error=f"the printer does not report the part {key!r}",
            )

        value = supply.field(counter.field or "life_percent")
        return CounterReading(counter_id=counter.id, value=value)

    def _supplies_of(self, transport: Transport, url: str) -> dict[str, LexmarkSupply]:
        """Read the supply page, once per read of the counters."""
        cached = self._supplies.get(url)
        if cached is not None:
            return cached
        supplies = parse_supplies(self._fetch(transport, url))
        self._supplies[url] = supplies
        return supplies

    def _fetch(self, transport: Transport, path: str) -> str:
        """Fetch a page of the embedded web server."""
        session = getattr(transport, "session", None)
        if session is not None:
            return session.text(path)

        if not getattr(self, "base_url", ""):
            raise TransportError(
                "no web address for the printer: connect to it over the network, or pass --host"
            )
        client = HttpSession(self.base_url, verify=False)
        try:
            return client.text(path)
        finally:
            client.close()
