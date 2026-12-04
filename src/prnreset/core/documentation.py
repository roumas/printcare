# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Documentation attached to a printer.

Two kinds are shown side by side:

* **official links**, checked against the manufacturer's support site and
  shipped with the application. They are never guessed: a model without a
  verified page simply has no link.
* **local documents**, copied into the journal when the operator attaches a
  manual, a service note or a customer file to one machine.

Local files are copied rather than referenced, so the journal remains readable
after the original file is moved.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from prnreset.core.journal import reference_slug
from prnreset.core.paths import journal_documents_dir

__all__ = [
    "DOCUMENT_SUFFIXES",
    "MachineDocuments",
    "OfficialDocument",
    "official_documents",
]

#: Formats a technician is likely to attach. Executables are deliberately out.
DOCUMENT_SUFFIXES = frozenset(
    {".pdf", ".txt", ".md", ".html", ".htm", ".doc", ".docx", ".odt", ".rtf"}
)

MAX_DOCUMENT_BYTES = 200 * 1024 * 1024

_UNSAFE_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass(frozen=True)
class OfficialDocument:
    """A manufacturer page, verified once and shipped with the application."""

    key: str
    title: dict[str, str]
    url: str
    brands: tuple[str, ...]
    models: tuple[str, ...]

    def localized(self, language: str) -> str:
        return self.title.get(language) or self.title.get("en") or self.key


#: Only links checked against the manufacturer's own support site belong here.
#: The ``models`` tokens are normalized (lower case, separators removed).
OFFICIAL_DOCUMENTS: tuple[OfficialDocument, ...] = (
    OfficialDocument(
        key="epson.xp-700",
        title={
            "fr": "Epson XP-700 — manuels et pilotes",
            "en": "Epson XP-700 — manuals and drivers",
        },
        url="https://www.epson.eu/en_EU/support/sc/epson-expression-premium-xp-700/s/s1123",
        brands=("epson",),
        models=("xp700", "xp700series"),
    ),
    OfficialDocument(
        key="epson.et-2750",
        title={
            "fr": "Epson ET-2750 — manuels et pilotes",
            "en": "Epson ET-2750 — manuals and drivers",
        },
        url="https://www.epson.eu/en_EU/support/sc/epson-ecotank-et-2750/s/s1560",
        brands=("epson",),
        models=("et2750", "et2750series"),
    ),
    OfficialDocument(
        key="lexmark.cx510de",
        title={
            "fr": "Lexmark CX510de — manuels et guides",
            "en": "Lexmark CX510de — manuals and guides",
        },
        url=("https://support.lexmark.com/en_xc/manuals-guides/printer/CX510/Lexmark-CX510de.html"),
        brands=("lexmark",),
        models=("cx510de", "cx510"),
    ),
    OfficialDocument(
        key="canon.pixma-g3411",
        title={
            "fr": "Canon PIXMA G3411 — pilotes et manuels",
            "en": "Canon PIXMA G3411 — drivers and manuals",
        },
        url=(
            "https://canon-europe.com/support/consumer/products/printers/pixma/"
            "g-series/pixma-g3411.html"
        ),
        brands=("canon",),
        models=("pixmag3411", "g3411"),
    ),
    OfficialDocument(
        key="kyocera.ecosys-m2040dn",
        title={
            "fr": "Kyocera ECOSYS M2040dn — guides",
            "en": "Kyocera ECOSYS M2040dn — guides",
        },
        url=(
            "https://www.kyoceradocumentsolutions.com/support_product/model_en.html"
            "?r=116&s=2&m=107&p=21"
        ),
        brands=("kyocera",),
        models=("ecosysm2040dn", "m2040dn"),
    ),
    OfficialDocument(
        key="ricoh.mp-c4504ex",
        title={
            "fr": "Ricoh MP C4504ex — manuels et pilotes",
            "en": "Ricoh MP C4504ex — manuals and drivers",
        },
        url="https://support.ricoh.com/bb/html/dr_ut_e/inf1/model/mpc4504ex/mpc4504ex.htm",
        brands=("ricoh",),
        models=("mpc4504ex", "mpc4504"),
    ),
)


def _normalize(text: str) -> str:
    return "".join(char for char in text.lower() if char.isalnum())


def official_documents(
    *,
    brand: str,
    model: str,
    manifest_id: str = "",
) -> list[OfficialDocument]:
    """Verified manufacturer pages for a machine, newest catalogue order kept."""
    brand_key = brand.strip().lower()
    haystacks = [value for value in (_normalize(model), _normalize(manifest_id)) if value]
    matches: list[OfficialDocument] = []
    for document in OFFICIAL_DOCUMENTS:
        if brand_key not in document.brands:
            continue
        if any(token in haystack for token in document.models for haystack in haystacks):
            matches.append(document)
    return matches


class MachineDocuments:
    """Local documents copied into the journal of one machine."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or journal_documents_dir()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def folder(self, reference: str) -> Path:
        return self.base_dir / reference_slug(reference)

    def list(self, reference: str) -> list[Path]:
        folder = self.folder(reference)
        if not folder.is_dir():
            return []
        return sorted(
            (
                path
                for path in folder.iterdir()
                if path.is_file() and path.suffix.lower() in DOCUMENT_SUFFIXES
            ),
            key=lambda path: path.name.lower(),
        )

    def add(self, reference: str, source: Path) -> Path:
        source = Path(source)
        suffix = source.suffix.lower()
        if suffix not in DOCUMENT_SUFFIXES:
            raise ValueError(f"unsupported document format: {suffix or '(none)'}")
        if not source.is_file():
            raise FileNotFoundError(str(source))
        size = source.stat().st_size
        if size == 0 or size > MAX_DOCUMENT_BYTES:
            raise ValueError(f"document size out of range: {size} bytes")

        folder = self.folder(reference)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / self._safe_name(source.name)
        counter = 2
        while target.exists():
            target = folder / f"{self._safe_name(source.stem)} ({counter}){suffix}"
            counter += 1
        shutil.copyfile(source, target)
        return target

    def remove(self, reference: str, path: Path) -> None:
        folder = self.folder(reference).resolve()
        candidate = Path(path).resolve()
        if candidate.parent != folder:
            raise ValueError("document is outside this machine's folder")
        candidate.unlink(missing_ok=True)

    @staticmethod
    def _safe_name(name: str) -> str:
        cleaned = _UNSAFE_NAME_RE.sub("_", name).strip(" .")
        return cleaned or "document"
