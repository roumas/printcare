# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Epson driver.

Epson inkjets expose their waste-ink counter in the printer's EEPROM/NVRAM.
Accessing it requires the printer to be in **service mode**, which is entered
with a physical button combination and changes the USB product ID.

The VID/PID pairs below are the documented public values:

* ``0x04B8`` - Epson USB vendor ID.
* ``0x0106`` / ``0x0113`` / ``0x0115`` - common service-mode PIDs across the
  ET/WF/TM ranges. The exact PID depends on the model and firmware.

What this driver does today
----------------------------
* Identifies the printer over USB and over TCP using ``@PJL INFO ID``.
* Detects service mode by observing a change of USB PID.
* Reads counters declared as PJL/SNMP in the manifest.
* Reports clearly that raw EEPROM access is **not yet implemented** for a
  given model rather than writing blindly.

What a contributor can add
---------------------------
Capturing the EEPROM read/write command sequence for a model and declaring it
in the manifest as a byte counter turns this into a full read/write driver.
See ``docs/reverse-engineering.md``.
"""

from __future__ import annotations

from prnreset.core.driver import DetectionResult, Driver, register_driver
from prnreset.core.transport import TransportError

__all__ = ["EPSON_VID", "SERVICE_MODE_PIDS", "EpsonDriver"]

EPSON_VID = 0x04B8

#: USB product IDs observed when an Epson printer is in service mode.
SERVICE_MODE_PIDS: frozenset[int] = frozenset(
    {
        0x0106,
        0x0113,
        0x0115,
        0x0116,
        0x0117,
        0x0118,
        0x0124,
    }
)


@register_driver
class EpsonDriver(Driver):
    """Driver for Epson inkjet printers."""

    brand = "epson"
    usb_vids = (EPSON_VID,)
    supports_read = True
    supports_write = True

    def detect(self, transport) -> DetectionResult:
        identity = self.probe_identity(transport)
        in_service_mode = transport.info.identifier.lower().find("0106") >= 0

        if not identity:
            if in_service_mode:
                # In service mode the printer often stops answering PJL.
                return DetectionResult(
                    matched=True,
                    manifest_id=self.manifest.id,
                    device_key=transport.info.key(),
                    description=f"{self.manifest.display_name} (service mode)",
                    confidence=0.7,
                    reason="USB PID indicates service mode",
                )
            return DetectionResult(
                matched=False,
                reason="no PJL identity and no service-mode PID",
            )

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
            "raw EEPROM dump is not implemented for this Epson model yet.\n\n"
            "This is the expected state for a model that has not been captured by "
            "the community yet. See docs/reverse-engineering.md to contribute the "
            "read sequence."
        )
