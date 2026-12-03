# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Generic driver.

Covers any printer whose maintenance information is reachable through a
documented, vendor-neutral channel:

* **PJL** over USB or TCP (port 9100) for identification and status,
* **SNMP** for the Printer MIB marker tables (toner, drum, waste box levels),
* **HTTP** for the embedded web interface of many models.

It is also the fallback used when a brand has no dedicated driver yet, which
keeps the project useful on day one for every model.
"""

from __future__ import annotations

from prnreset.core.driver import DetectionResult, Driver, register_driver

__all__ = ["GenericDriver"]


@register_driver
class GenericDriver(Driver):
    """Vendor-neutral driver."""

    brand = "generic"
    usb_vids: tuple[int, ...] = ()
    supports_read = True
    supports_write = False

    def detect(self, transport) -> DetectionResult:
        identity = self.probe_identity(transport)
        if not identity:
            return DetectionResult(
                matched=False,
                reason="no PJL identity available on this endpoint",
            )

        model = identity.get("MDL") or identity.get("MODEL") or ""
        confidence = self.match_identity(identity)
        description = model or identity.get("MFG", "unknown printer")

        if confidence == 0.0:
            # Identity was read but does not match this manifest: still useful
            # information for the discovery screen.
            return DetectionResult(
                matched=False,
                device_key=transport.info.key(),
                description=description,
                identity=identity,
                confidence=0.0,
                reason="device identified but does not match this manifest",
            )

        return DetectionResult(
            matched=True,
            manifest_id=self.manifest.id,
            device_key=transport.info.key(),
            description=description,
            identity=identity,
            confidence=confidence,
        )
