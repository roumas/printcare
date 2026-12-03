# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Canon driver.

Canon PIXMA and imageRUNNER devices expose maintenance data through the
vendor's *Service Tool* protocol, spoken over USB after the printer has been
put into **service mode** (the classic "press and hold the stop button" dance).

The protocol itself is not publicly documented, and what is documented about
it is not reassuring: the maintenance frames are obfuscated with a cipher
bound to a keyword the printer hands out at every session, and the register
that holds the absorber counter has not been identified in a portable way.
This driver therefore:

* identifies Canon printers over USB (VID ``0x04A9``) and over TCP with PJL,
* detects the service-mode USB PID shift, the one signal that tells a
  sequence of button presses was registered,
* reads counters exposed through PJL, SNMP or the embedded web interface,
* refuses to write raw EEPROM blocks for models whose protocol has not been
  captured yet.

What the driver deliberately does **not** do is write a counter it cannot
read back. Canon's 5B00 reset is only committed by a clean power-button
shutdown, and there is no documented way to confirm the new value from the
host; a reset this project cannot verify is a reset this project does not
perform.

The service-mode procedure of every Canon family is documented in
``resources/db/canon.json`` and shown in the procedure page. The reverse
engineering of the vendor protocol is written down in
``docs/research/canon-service-mode.md``.
"""

from __future__ import annotations

from prnreset.core.driver import DetectionResult, Driver, register_driver
from prnreset.core.transport import TransportError

__all__ = ["CANON_SERVICE_PIDS", "CANON_VID", "CanonDriver"]

CANON_VID = 0x04A9

#: Product IDs seen when a Canon printer is in service mode.
#:
#: The service-mode product id is **model-specific**: a Canon printer that
#: has entered service mode re-enumerates with a different product id. The
#: values below come from the upstream projects:
#:
#: * ``0x0092``..``0x0095`` — the PIXMA G3411, see the hand-written manifest
#:   ``resources/manifests/canon/pixma-g3411.yaml``;
#: * ``0x12FE`` — the PIXMA G6020, measured by the ``canon-megatank-reset``
#:   project, whose normal product id is ``0x1865``.
#:
#: A model that is not listed here is still identified through the IEEE
#: 1284 identification string, but the service-mode signal is then only the
#: one the operator sees on the printer itself.
CANON_SERVICE_PIDS: frozenset[int] = frozenset({0x0092, 0x0093, 0x0094, 0x0095, 0x12FE})


def _usb_pid(identifier: str) -> int | None:
    """Read the product id out of a transport identifier.

    The USB transport names the device ``VID:PID:ifN``, in hexadecimal.
    """
    parts = identifier.split(":")
    if len(parts) < 2:
        return None
    try:
        return int(parts[1], 16)
    except ValueError:
        return None


@register_driver
class CanonDriver(Driver):
    """Driver for Canon printers."""

    brand = "canon"
    usb_vids = (CANON_VID,)
    supports_read = True
    #: No Canon model can be written by this project yet: the vendor
    #: protocol is obfuscated and the counter cannot be read back.
    supports_write = False

    def detect(self, transport) -> DetectionResult:
        identity = self.probe_identity(transport)
        pid = _usb_pid(transport.info.identifier)
        in_service_mode = pid in CANON_SERVICE_PIDS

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
            "The Service Tool protocol is proprietary and obfuscated: the "
            "maintenance frames are ciphered with a keyword the printer hands "
            "out at every session, and the register that holds the absorber "
            "counter has not been identified in a portable way. The service "
            "mode procedure itself is documented and shown in the procedure "
            "page."
        )
