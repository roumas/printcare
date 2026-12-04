# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Firmware ("BIOS") information and update assistance.

A firmware update is the one operation a maintenance tool must not improvise.
The image is model-specific, signed or checksummed by the vendor, and an
interrupted flash can leave the printer unusable. This module therefore does
exactly three things, and no more:

* **read** the installed revision, over the vendor channel when the driver
  supports it, over PJL when the printer speaks it;
* **point** at the official support page of the manufacturer, so the image is
  downloaded from the only source that can be trusted;
* **verify** a downloaded file: its size, its SHA-256, and whether that hash
  matches the one the user expects.

It never sends a firmware image to a printer. The interface says so, and the
driver layer has no flashing path at all.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from prnreset.core import pjl
from prnreset.core.transport import Transport, TransportError

__all__ = [
    "OFFICIAL_SOURCES",
    "FileVerification",
    "FirmwareInfo",
    "firmware_info",
    "official_url",
    "sha256_file",
    "verify_file",
]

#: Official support page of each brand. These are entry points, not download
#: links: the model and the region are chosen on the manufacturer's site.
OFFICIAL_SOURCES: dict[str, str] = {
    "epson": "https://www.epson.fr/support",
    "canon": "https://www.canon.fr/support/",
    "hp": "https://support.hp.com/fr-fr",
    "lexmark": "https://support.lexmark.com/fr",
    "brother": "https://support.brother.fr/",
    "kyocera": "https://www.kyoceradocumentsolutions.fr/fr/support.html",
    "ricoh": "https://www.ricoh.fr/support/",
    "xerox": "https://www.support.xerox.com/fr-FR/home.html",
    "samsung": "https://www.samsung.com/fr/support/",
}

#: What the page says when the brand has no known support entry point.
FALLBACK_SOURCE = "https://www.google.com/search?q=firmware+officiel+imprimante"


@dataclass(frozen=True)
class FirmwareInfo:
    """What the tool could learn about the firmware of one printer."""

    brand: str
    model: str
    #: The revision reported by the printer, or ``None`` when it says nothing.
    current: str | None = None
    #: Which channel produced the revision (``EPSON-CTRL vi``, ``PJL``...).
    source: str = ""
    #: Official support page of the brand.
    official_url: str = ""
    #: Why the revision could not be read, when it could not.
    reason: str = ""

    #: True when the printer answered with a revision.
    @property
    def known(self) -> bool:
        return bool(self.current)


@dataclass(frozen=True)
class FileVerification:
    """The result of hashing a downloaded firmware file."""

    path: str
    size: int = 0
    sha256: str = ""
    expected: str = ""
    matches: bool = False
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error and bool(self.sha256)


def official_url(brand: str) -> str:
    """Return the official support page of a brand."""
    key = (brand or "").strip().lower()
    return OFFICIAL_SOURCES.get(key, FALLBACK_SOURCE)


def firmware_info(
    driver: object,
    transport: Transport,
    *,
    brand: str,
    model: str,
) -> FirmwareInfo:
    """Read the installed firmware revision of a printer.

    The driver is asked first: an Epson inkjet answers ``vi`` on its vendor
    channel, while a laser printer usually answers ``@PJL INFO CONFIG``.
    Never guess a version from the model name.
    """
    url = official_url(brand)
    reader = getattr(driver, "read_firmware", None)
    if callable(reader):
        try:
            version, source = reader(transport)
        except Exception as exc:
            return FirmwareInfo(
                brand=brand,
                model=model,
                official_url=url,
                reason=str(exc),
            )
        return FirmwareInfo(
            brand=brand,
            model=model,
            current=version,
            source=source,
            official_url=url,
            reason="" if version else "the printer did not report a version",
        )

    if getattr(transport, "supports_pjl", True):
        version, detail = read_pjl_firmware(transport)
        return FirmwareInfo(
            brand=brand,
            model=model,
            current=version,
            source="PJL INFO CONFIG" if version else "",
            official_url=url,
            reason=detail if not version else "",
        )

    return FirmwareInfo(
        brand=brand,
        model=model,
        official_url=url,
        reason="this channel does not expose the firmware version",
    )


def read_pjl_firmware(transport: Transport) -> tuple[str | None, str]:
    """Read ``@PJL INFO CONFIG`` and extract the revision.

    Printers format the answer differently. The parser looks for a version
    field (``VERSION``, ``FW VERSION``, ``FIRMWARE``) and for a bare date-like
    revision; when nothing matches, it returns the reason instead of a guess.
    """
    try:
        payload = transport.exchange(pjl.info_config(), timeout=3.0)
    except (TransportError, OSError) as exc:
        return None, str(exc)
    text = payload.decode("latin-1", errors="replace")
    if not text.strip():
        return None, "the printer did not answer the PJL configuration query"

    pattern = re.compile(
        r"(?:FW\s*VERSION|FIRMWARE(?:\s*VERSION)?|VERSION)\s*[:=]\s*([^\s;,\r\n]+)",
        re.IGNORECASE,
    )
    match = pattern.search(text)
    if match:
        return match.group(1).strip(), ""

    # Some printers answer a plain configuration block without labels.
    for line in text.splitlines():
        line = line.strip()
        if re.fullmatch(r"\d{4}[-/.]\d{2}[-/.]\d{2}", line):
            return line, ""
    return None, "the PJL configuration block carries no version field"


def sha256_file(path: str | Path) -> str:
    """Return the SHA-256 of a file, reading it in chunks."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_file(path: str | Path, expected_sha256: str = "") -> FileVerification:
    """Hash a firmware file and compare it with an expected digest.

    ``expected_sha256`` is optional: the user may only want the hash to
    compare by hand with the one published by the manufacturer.
    """
    file_path = Path(path)
    expected = (expected_sha256 or "").strip().lower()
    if expected.startswith("sha256:"):
        expected = expected.split(":", 1)[1].strip()
    expected = re.sub(r"\s+", "", expected)

    try:
        size = file_path.stat().st_size
        digest = sha256_file(file_path)
    except OSError as exc:
        return FileVerification(
            path=str(file_path),
            expected=expected,
            error=str(exc),
        )

    return FileVerification(
        path=str(file_path),
        size=size,
        sha256=digest,
        expected=expected,
        matches=bool(expected) and digest.lower() == expected,
    )
