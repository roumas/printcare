# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Ricoh driver.

Ricoh devices expose their maintenance counters through the embedded web
interface (RICOH Web Image Monitor) and, on most models, through SNMP with
the Printer MIB.

The counters that matter for repair are the drum, the developer unit, the
waste toner box and the fuser. All of them are readable without any special
mode, which makes Ricoh a good first target for the read-only path.
"""

from __future__ import annotations

from prnreset.core.driver import DetectionResult, Driver, register_driver

__all__ = ["RICOH_VID", "RicohDriver"]

RICOH_VID = 0x046A


@register_driver
class RicohDriver(Driver):
    """Driver for Ricoh printers and MFPs."""

    brand = "ricoh"
    usb_vids = (RICOH_VID,)
    supports_read = True
    supports_write = False

    def detect(self, transport) -> DetectionResult:
        identity = self.probe_identity(transport)
        if not identity:
            return DetectionResult(matched=False, reason="no PJL identity available")
        confidence = self.match_identity(identity)
        description = identity.get("MDL") or identity.get("MODEL") or self.manifest.display_name
        return DetectionResult(
            matched=confidence > 0,
            manifest_id=self.manifest.id if confidence > 0 else "",
            device_key=transport.info.key(),
            description=description,
            identity=identity,
            confidence=confidence,
        )
