# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Lexmark laser printers: embedded web server and supply page.

Lexmark exposes the state of its consumables in the **Embedded Web Server**
(EWS), the web interface every networked Lexmark has had for twenty years.
The page that matters is ``/cgi-bin/dynamic/printer/SuppliesStatus.html``:
it lists the toner cartridges, the maintenance kit, the imaging kit and the
waste toner bottle, with the remaining life of each one.

Two things make this page awkward to read, and both are handled here:

* **The markup is ancient.** The pages are hand-written HTML from the 2010s:
  upper-case tags, unquoted attributes, nested tables used as progress bars.
  A tolerant parser is therefore used instead of a strict one, and the
  progress bars are read from their ``title`` attribute, which carries the
  percentage in a language-independent way.

* **The labels follow the language of the printer.** A French printer says
  « Cartouche noire » and « Kit maintenance »; an English one says
  « Black cartridge » and « Maintenance kit ». The parser therefore works on
  canonical part keys and recognises the labels of both languages.

What the page does **not** offer is a way to reset anything: the CX510
generation of the EWS has no maintenance page and no reset endpoint. The
reset is a procedure on the machine itself (the diagnostic menu), which the
manifest documents; this module is strictly read-only.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser

from prnreset.core.http import HttpSession

__all__ = [
    "SUPPLIES_PATH",
    "SUPPLY_ALIASES",
    "LexmarkEws",
    "LexmarkSupply",
    "normalize_label",
    "parse_supplies",
]

#: Path of the supply page on the embedded web server.
SUPPLIES_PATH = "/cgi-bin/dynamic/printer/SuppliesStatus.html"

#: Canonical part key -> the labels the EWS may use for it.
#:
#: The first key of each entry is the canonical one used by the manifests.
SUPPLY_ALIASES: dict[str, tuple[str, ...]] = {
    "toner_cyan": (
        "Cartouche cyan",
        "Cyan cartridge",
        "Cyan toner cartridge",
    ),
    "toner_magenta": (
        "Cartouche magenta",
        "Magenta cartridge",
        "Magenta toner cartridge",
    ),
    "toner_yellow": (
        "Cartouche jaune",
        "Yellow cartridge",
        "Yellow toner cartridge",
    ),
    "toner_black": (
        "Cartouche noire",
        "Black cartridge",
        "Black toner cartridge",
    ),
    "maintenance_kit": (
        "Kit maintenance",
        "Kit de maintenance",
        "Maintenance kit",
    ),
    "imaging_kit": (
        "Kit trait. image",
        "Kit traitement image",
        "Imaging kit",
        "Image processing kit",
    ),
    "waste_toner": (
        "Bouteille récup. toner",
        "Bouteille de récupération de toner",
        "Waste toner bottle",
        "Waste toner container",
    ),
}

#: Canonical field key -> the labels the EWS may use for it.
FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "life": (
        "Durée vie restante",
        "Durée de vie restante",
        "Remaining life",
        "Life remaining",
    ),
    "capacity": (
        "Capacité cartouche",
        "Capacité de la cartouche",
        "Cartridge capacity",
    ),
    "serial": (
        "No de série",
        "Numéro de série",
        "Serial number",
        "Part number",
    ),
    "type": ("Type",),
}


def normalize_label(text: str) -> str:
    """Reduce a label to a comparable form.

    Accents are dropped, the case is lowered and every separator is removed,
    so that « Kit trait. image » and « Kit Trait Image » compare equal.
    """
    decomposed = unicodedata.normalize("NFKD", text)
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", without_accents.lower())


def _clean(text: str) -> str:
    """Collapse the whitespace of an extracted text."""
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


@dataclass(frozen=True)
class LexmarkSupply:
    """One consumable, as reported by the embedded web server."""

    #: Canonical key of the part (``toner_black``, ``maintenance_kit``…).
    key: str
    #: The label as the printer displays it.
    label: str
    #: Remaining life, in percent. ``None`` when the printer does not say.
    life_percent: int | None = None
    #: Estimated pages left, when the printer gives an estimate.
    pages_remaining: int | None = None
    #: Free-text status (« OK », « Très bas… »).
    status: str | None = None
    #: Serial number of the part.
    serial: str | None = None
    #: Advertised capacity, as free text.
    capacity: str | None = None
    #: Kind of part (« Original », « Remanufactured »…).
    kind: str | None = None

    def field(self, name: str) -> int | str | None:
        """Return one field of the supply, by its canonical name."""
        return {
            "life_percent": self.life_percent,
            "pages_remaining": self.pages_remaining,
            "status": self.status,
            "serial": self.serial,
            "capacity": self.capacity,
            "kind": self.kind,
        }.get(name)


@dataclass
class _Cell:
    """One table cell, with the text and the attributes worth keeping."""

    text: str = ""
    titles: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)


@dataclass
class _Table:
    """One table of the page."""

    #: Position of the table in the document, used to keep the original order.
    order: int = 0
    rows: list[list[_Cell]] = field(default_factory=list)
    cell: _Cell | None = None


class _TableCollector(HTMLParser):
    """Collect the tables of a page, tolerating the loose markup.

    Nested tables (the progress bars) are collected as tables of their own;
    their text does not leak into the cell that contains them.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._tables: list[tuple[int, list[list[_Cell]]]] = []
        self._stack: list[_Table] = []
        self._counter = 0

    @property
    def tables(self) -> list[list[list[_Cell]]]:
        """The tables, in the order they appear in the document."""
        return [rows for _, rows in sorted(self._tables, key=lambda item: item[0])]

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        attributes = {name.lower(): (value or "") for name, value in attrs}

        if tag == "table":
            self._counter += 1
            self._stack.append(_Table(order=self._counter))
            return
        if tag == "tr":
            if self._stack:
                self._stack[-1].rows.append([])
            return
        if tag in ("td", "th"):
            if self._stack:
                table = self._stack[-1]
                if not table.rows:
                    table.rows.append([])
                cell = _Cell()
                table.rows[-1].append(cell)
                table.cell = cell
                self._record(cell, tag, attributes)
            return

        if not self._stack:
            return
        current = self._stack[-1].cell
        if current is None:
            return
        self._record(current, tag, attributes)

    @staticmethod
    def _record(cell: _Cell, tag: str, attributes: dict[str, str]) -> None:
        """Keep the attributes worth reading out of a cell."""
        if "title" in attributes:
            cell.titles.append(attributes["title"])
        if tag == "img" and "src" in attributes:
            cell.images.append(attributes["src"])

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("td", "th", "tr"):
            if self._stack:
                self._stack[-1].cell = None
            return
        if tag == "table":
            if not self._stack:
                return
            table = self._stack.pop()
            self._tables.append((table.order, table.rows))
            # The text of a nested table belongs to the cell that contains
            # it: the status « OK » of a part is written inside a small
            # table of its own. The same goes for the level of the
            # progress bar, whose percentage is a ``title`` attribute.
            if self._stack and self._stack[-1].cell is not None:
                parent = self._stack[-1].cell
                parent.text += " " + _table_text(table)
                parent.titles.extend(_table_titles(table))

    def handle_data(self, data: str) -> None:
        if not self._stack:
            return
        cell = self._stack[-1].cell
        if cell is not None:
            cell.text += data


def _table_text(table: _Table) -> str:
    """Flatten the text of a table."""
    return " ".join(cell.text for row in table.rows for cell in row)


def _table_titles(table: _Table) -> list[str]:
    """Collect the ``title`` attributes of a table."""
    return [title for row in table.rows for cell in row for title in cell.titles]


def _match_part(text: str) -> str | None:
    """Return the canonical key of a part, from its label."""
    needle = normalize_label(text)
    if not needle:
        return None
    for key, aliases in SUPPLY_ALIASES.items():
        for alias in aliases:
            if needle == normalize_label(alias):
                return key
    return None


def _match_field(text: str) -> str | None:
    """Return the canonical key of a field, from its label."""
    needle = normalize_label(text)
    if not needle:
        return None
    for key, aliases in FIELD_ALIASES.items():
        for alias in aliases:
            if needle == normalize_label(alias):
                return key
    return None


def _parse_percent(text: str) -> int | None:
    """Read a percentage out of a text such as ``~10%`` or ``100%``."""
    match = re.search(r"(\d{1,3})\s*%", text)
    if not match:
        return None
    value = int(match.group(1))
    return value if 0 <= value <= 100 else None


def _parse_pages(text: str) -> int | None:
    """Read an estimated page count out of a status text."""
    match = re.search(r"(\d[\d\s]*)\s+pages", text, re.IGNORECASE)
    if not match:
        return None
    digits = re.sub(r"\D", "", match.group(1))
    return int(digits) if digits else None


def parse_supplies(html: str) -> dict[str, LexmarkSupply]:
    """Read the supply page of a Lexmark embedded web server.

    The page is walked three times, because it describes the same parts in
    three different tables:

    1. the **bar table** gives the level of each part, as a percentage in the
       ``title`` attribute of the bar, plus a free-text status;
    2. the **"Autre" table** gives the status of the parts that have no
       level (imaging kit, waste toner bottle);
    3. the **detail table** gives, per part, the remaining life, the
       advertised capacity, the serial number and the kind of part.

    The three passes are merged into one dictionary keyed by the canonical
    part key.
    """
    collector = _TableCollector()
    collector.feed(html)
    collector.close()

    supplies: dict[str, LexmarkSupply] = {}

    def slot(key: str, label: str) -> LexmarkSupply:
        existing = supplies.get(key)
        if existing is None:
            existing = LexmarkSupply(key=key, label=label)
            supplies[key] = existing
        return existing

    for rows in collector.tables:
        # 1. Level and status from the bar table.
        for row in rows:
            if len(row) < 2:
                continue
            key = _match_part(_clean(row[0].text))
            if key is None:
                continue

            label = _clean(row[0].text)
            supply = slot(key, label)

            level = None
            for cell in row:
                for title in cell.titles:
                    level = _parse_percent(title)
                    if level is not None:
                        break
                if level is not None:
                    break

            status = ""
            for cell in row[1:]:
                text = _clean(cell.text)
                if text:
                    status = text

            if level is not None:
                supply = LexmarkSupply(
                    key=supply.key,
                    label=supply.label,
                    life_percent=level,
                    pages_remaining=supply.pages_remaining,
                    status=status or supply.status,
                    serial=supply.serial,
                    capacity=supply.capacity,
                    kind=supply.kind,
                )
            elif status and not supply.status:
                supply = LexmarkSupply(
                    key=supply.key,
                    label=supply.label,
                    life_percent=supply.life_percent,
                    pages_remaining=supply.pages_remaining,
                    status=status,
                    serial=supply.serial,
                    capacity=supply.capacity,
                    kind=supply.kind,
                )
            supplies[supply.key] = supply

        # 2. Status of the parts that have no level.
        for row in rows:
            if len(row) < 2:
                continue
            key = _match_part(_clean(row[0].text))
            if key is None:
                continue
            status = _clean(row[1].text)
            if not status:
                continue
            supply = supplies[key]
            if supply.status:
                continue
            supplies[key] = LexmarkSupply(
                key=supply.key,
                label=supply.label,
                life_percent=supply.life_percent,
                pages_remaining=supply.pages_remaining,
                status=status,
                serial=supply.serial,
                capacity=supply.capacity,
                kind=supply.kind,
            )

        # 3. The detail table: one row per field, under the part it belongs to.
        current = ""
        for row in rows:
            if not row:
                continue
            first = _clean(row[0].text)
            if not first:
                continue

            key = _match_part(first)
            if key is not None:
                current = key
                slot(current, first)
                continue

            field_key = _match_field(first)
            if field_key is None or not current or len(row) < 2:
                continue

            value = _clean(row[1].text)
            if not value:
                continue

            supply = supplies[current]
            life = supply.life_percent
            serial = supply.serial
            capacity = supply.capacity
            kind = supply.kind

            if field_key == "life":
                percent = _parse_percent(value)
                if percent is not None:
                    life = percent
            elif field_key == "serial":
                serial = value
            elif field_key == "capacity":
                capacity = value
            elif field_key == "type":
                kind = value

            supplies[current] = LexmarkSupply(
                key=supply.key,
                label=supply.label,
                life_percent=life,
                pages_remaining=supply.pages_remaining,
                status=supply.status,
                serial=serial,
                capacity=capacity,
                kind=kind,
            )

    # The page estimate ("135 pages restantes") is part of the status text.
    for key, supply in list(supplies.items()):
        if supply.pages_remaining is None and supply.status:
            pages = _parse_pages(supply.status)
            if pages is not None:
                supplies[key] = LexmarkSupply(
                    key=supply.key,
                    label=supply.label,
                    life_percent=supply.life_percent,
                    pages_remaining=pages,
                    status=supply.status,
                    serial=supply.serial,
                    capacity=supply.capacity,
                    kind=supply.kind,
                )

    return supplies


class LexmarkEws:
    """Client for the Lexmark embedded web server."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 8.0,
        session: HttpSession | None = None,
    ) -> None:
        self.base_url = base_url
        self.session = session or HttpSession(base_url, timeout=timeout, verify=False)

    def close(self) -> None:
        self.session.close()

    def model(self) -> str:
        """The model name, as the home page titles it (« Lexmark CX510de »)."""
        html = self.session.text("/")
        match = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
        return _clean(match.group(1)) if match else ""

    def supplies(self, path: str = SUPPLIES_PATH) -> dict[str, LexmarkSupply]:
        """Read every consumable of the printer."""
        return parse_supplies(self.session.text(path))
