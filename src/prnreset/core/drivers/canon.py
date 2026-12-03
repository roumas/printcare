# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Canon driver.

Canon PIXMA and imageRUNNER devices expose maintenance data through the
vendor's *Service Tool* protocol, spoken over USB after the printer has been
put into **service mode** (the classic "press and hold the stop button" dance).

The protocol itself is not publicly documented. This driver therefore:

* identifies Canon printers over USB (VID ``0x04A9``) and over TCP with PJL,
* detects the service-mode USB PID shift,
* reads counters exposed through PJL, SNMP or the embedded web interface,
* refuses to write raw EEPROM blocks for models whose protocol has not been
  captured yet.

Community captures of the Service Tool exchange are what will unlock the
write path. The format for declaring them is documented in
``docs/reverse-engineering.md``.
"""

from __future__ import annotations

from prnreset.core.driver import DetectionResult, Driver, register_driver
from prnreset.core.transport import TransportError

__all__ = ["CANON_VID", "CanonDriver"]

CANON_VID = 0x04A9

#: Product IDs seen when a Canon printer is in service mode.
CANON_SERVICE_PIDS: frozenset[int] = frozenset({0x0092, 0x0093, 0x0094, 0x0095})


@register_driver
class CanonDriver(Driver):
    """Driver for Canon printers."""

    brand = "canon"
    usb_vids = (CANON_VID,)
    supports_read = True
    supports_write = True

    def detect(self, transport) -> DetectionResult:
        identity = self.probe_identity(transport)
        in_service_mode = transport.info.identifier.lower().find("009") >= 0

        if not identity:
            if in_service_mode:
                return DetectionResult(
                    matched=True,
                    manifest_id=self.manifest.id,
                    device_key=transport.info.key(),
                    description=f"{self.manifest.display_name} (service mode)",
                    confidence=0.6,
                    reason="USB PID indicates service mode",
                )
            return DetectionResult(matched=False, reason="no identity available")

        confidence = self.match_identity(identity)
        description = identity.get("MDL") or identity.get("MODEL") or self.manifest.display_name
        return DetectionResult(
            matched=confidence > 0,
            manifest_id=self.manifest.id if confidence > 0 else "",
            device_key=transport.info.key(),
            description=description,
            identity=identity,
            confidence=confidence,
            reason="service mode detected" if in_service_mode else "",
        )

    def read_storage(self, transport) -> bytes:
        raise TransportError(
            "raw EEPROM dump is not implemented for this Canon model yet.\n\n"
            "The Service Tool protocol is proprietary and must be captured from "
            "the vendor tool before it can be replayed safely."
        )
