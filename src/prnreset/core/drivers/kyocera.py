# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Kyocera driver.

Kyocera laser printers are the best case for SNMP: the **Printer MIB**
(RFC 3805) exposes the marker supplies table, which contains the toner level
and the remaining life of the drum, the developer unit and the waste toner
box. That data is read-only in practice, and it is exactly the information a
repairer needs.

Counter writing for Kyocera is done through the vendor maintenance web pages;
this driver exposes them as a read path and leaves the mutation to the
browser when the vendor does not offer a documented command.
"""

from __future__ import annotations

from prnreset.core.driver import DetectionResult, Driver, register_driver

__all__ = ["KYOCERA_VID", "KyoceraDriver"]

KYOCERA_VID = 0x04C4


@register_driver
class KyoceraDriver(Driver):
    """Driver for Kyocera laser printers."""

    brand = "kyocera"
    usb_vids = (KYOCERA_VID,)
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
