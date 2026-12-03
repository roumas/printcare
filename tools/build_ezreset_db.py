#!/usr/bin/env python3
"""Regenerate ``src/prnreset/resources/db/epson-ezreset.json``.

The Epson maintenance database shipped as ``resources/db/epson.json`` comes
from the merged ``epson-waste-reset`` database (1 271 models). The catalogue
of the ``CiRIP/ez-reset`` project covers **1 057 further Epson models** with
a machine-readable description of their service channel: the EEPROM read
key, the write key, the waste-counter cells and the values that reset them.

This script converts that catalogue into the compact JSON format the
application loads at runtime, and compares it with the primary database.

Parsing conventions
-------------------

The conventions are **not** invented here: they are taken from the reference
generator of ``Ircama/epson_print_conf`` (``parse_devices.py``), which is
the tool that produced the primary database:

``<service><factory>``
    The EEPROM read key, as two bytes.

``<service><keyword>``
    The EEPROM write key, **already encoded**: every byte is stored one
    above the raw value (``0`` stays ``0``). The raw key is recovered by
    subtracting one from every byte, which is the convention of the
    primary database.

``<waste><query><counter>``
    The cells of a counter. Every ``<entry>`` is appended in document
    order, then the text of the ``<counter>`` element itself. The
    ``<max>`` element gives the full scale: the divider is ``max / 100``,
    so that the value is read as a percentage.

``<waste><reset>``
    The values written by a reset, as ``(address, value)`` pairs.

``<waste><reset><close>``
    An optional *commit* step: after the counters are written, one cell is
    read, masked and written back. The upstream project needs it for the
    L3xxx/L4xxx families: zeroing the counters alone leaves an overflow
    flag active.

The ``<filter>`` element
-----------------------

Some counters share one EEPROM cell with another counter and carry a
``<filter>`` element such as ``0x0F -1 254``. **No upstream implementation
applies it**: ``parse_devices.py`` only copies it into the generated
configuration when ``--full`` is given, and neither ``epson_print_conf``
nor ``ez-reset`` reads it back. The filter is therefore imported as
documentation only, and the counters are assembled the way every upstream
reader assembles them: the address list is reversed and the cells are read
as a big-endian integer.

Usage
-----

::

    python tools/build_ezreset_db.py --source path/to/devices.xml
    python tools/build_ezreset_db.py --verify
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "src" / "prnreset" / "resources" / "db" / "epson-ezreset.json"
DEFAULT_PRIMARY = REPO_ROOT / "src" / "prnreset" / "resources" / "db" / "epson.json"

#: Provenance recorded in the generated file.
PROVENANCE = {
    "catalogue": {
        "project": "CiRIP/ez-reset",
        "url": "https://github.com/CiRIP/ez-reset",
        "license": "AGPL-3.0",
        "file": "src/ez_reset/devices.xml",
        "role": "per-model service channel, waste counters and reset values",
    },
    "reference_generator": {
        "project": "Ircama/epson_print_conf",
        "url": "https://github.com/Ircama/epson_print_conf",
        "license": "EUPL-1.2",
        "file": "parse_devices.py",
        "role": "parsing conventions: entry concatenation, divider, keyword decoding",
    },
}

#: Labels given to the counters, in the order the catalogue lists them.
COUNTER_LABELS = (
    "main_waste",
    "borderless_waste",
    "third_waste",
    "fourth_waste",
    "fifth_waste",
    "sixth_waste",
)


# --------------------------------------------------------------------------
# XML helpers
# --------------------------------------------------------------------------


def parse_hex_tokens(text: str) -> list[int]:
    """Parse a whitespace-separated list of hexadecimal values.

    No range check: an EEPROM cell address can go up to 0xFFFF.
    """
    return [int(token, 16) for token in text.split()]


def parse_hex_bytes(text: str) -> list[int]:
    """Parse a whitespace-separated list of hexadecimal byte values."""
    values: list[int] = []
    for token in text.split():
        value = int(token, 16)
        if not 0 <= value <= 0xFF:
            raise ValueError(f"byte value out of range: {token!r}")
        values.append(value)
    return values


def decode_keyword(values: list[int]) -> bytes:
    """Undo the one-byte shift the catalogue applies to the write key."""
    return bytes(0 if value == 0 else value - 1 for value in values)


def _compact(text: str) -> str:
    """Reduce a model name to letters and digits, for comparisons."""
    return "".join(ch for ch in text.lower() if ch.isalnum())


def _numeric_prefix(text: str) -> str:
    """Return the part of a model name that precedes its first digit."""
    match = re.search(r"\d", text)
    if match is None:
        return ""
    return text[: match.start()]


def _is_code(text: str) -> bool:
    """Tell whether a part looks like a model code rather than a label."""
    return " " not in text and any(ch.isdigit() for ch in text)


def expand_names(short: str, title: str) -> list[str]:
    """Turn a catalogue group into the individual models it covers.

    The catalogue lists a group as ``"ET-2750/2751/2756"``: the first entry
    is the full name, the following ones only carry the numeric part.

    The short list is the catalogue's own reference and is trusted. The
    title is only used to repair a part that contradicts the rest of its
    group, which happens in the catalogue: the ``NX200`` series is listed
    as ``"NX200/NX205/SX209"``, where the last model should be an
    ``NX209``. A title that contradicts *several* parts is a copy-paste
    error of the whole entry — the ``WF-2110`` series carries the title of
    the ``WF-2010`` one — and is ignored.
    """
    short_parts = [part.strip() for part in short.split("/") if part.strip()]
    if not short_parts:
        return []
    title_parts = [part.strip() for part in title.split("/") if part.strip()]

    prefix = _numeric_prefix(short_parts[0])

    def candidate_for(index: int, raw: str) -> str:
        if index == 0:
            return raw
        if raw[:1].isdigit() and prefix:
            return prefix + raw
        return raw

    # How many parts of the title contradict the short list?
    contradictions = 0
    for index, raw in enumerate(short_parts):
        if index >= len(title_parts):
            continue
        reference = title_parts[index]
        if _compact(raw) not in _compact(reference) and _compact(reference) not in _compact(raw):
            contradictions += 1

    names: list[str] = []
    for index, raw in enumerate(short_parts):
        candidate = candidate_for(index, raw)
        if index < len(title_parts) and contradictions == 1:
            reference = title_parts[index]
            differs = _compact(raw) not in _compact(reference) and _compact(
                reference
            ) not in _compact(raw)
            if differs and _is_code(raw) and _is_code(reference):
                candidate = candidate_for(index, reference)
        names.append(candidate)
    return names


def _text_of(element: ET.Element | None) -> str:
    """Return the text of an element, ignoring its children."""
    if element is None or element.text is None:
        return ""
    return element.text.strip()


def extract_counters(waste: ET.Element | None) -> list[dict[str, Any]]:
    """Extract the waste counters of a specification."""
    counters: list[dict[str, Any]] = []
    if waste is None:
        return counters

    query = waste.find("query")
    if query is None:
        return counters

    for index, counter in enumerate(query.findall("counter")):
        addresses: list[int] = []
        filters: list[str] = []
        divider: float | None = None

        for child in counter:
            if child.tag == "entry":
                addresses.extend(parse_hex_tokens(_text_of(child)))
                entry_filter = child.find("filter")
                filters.append(_text_of(entry_filter) or "")
            elif child.tag == "max":
                divider = int(_text_of(child)) / 100

        # The text of the counter itself holds the cells of the counters
        # that are written without an <entry> element.
        addresses.extend(parse_hex_tokens(_text_of(counter)))

        if not addresses:
            continue

        entry: dict[str, Any] = {
            "id": COUNTER_LABELS[index] if index < len(COUNTER_LABELS) else f"waste{index}",
            "addresses": addresses,
            "divider": divider,
        }
        # The filter is documentation only: no upstream reader applies it.
        documented = [text for text in filters if text]
        if documented:
            entry["filter"] = " | ".join(documented)
        counters.append(entry)
    return counters


def extract_reset(waste: ET.Element | None) -> tuple[dict[int, int], dict[int, int]]:
    """Extract the reset values and the optional commit mask."""
    values: dict[int, int] = {}
    commit: dict[int, int] = {}
    if waste is None:
        return values, commit

    reset = waste.find("reset")
    if reset is None:
        return values, commit

    # The reset is a list of (address, value) pairs. The address is an
    # EEPROM cell, up to 0xFFFF; the value is a single byte.
    raw = parse_hex_tokens(_text_of(reset))
    for index in range(0, len(raw) - 1, 2):
        address, value = raw[index], raw[index + 1]
        if address > 0xFFFF:
            continue
        if value > 0xFF:
            continue
        values[address] = value

    close = reset.find("close")
    if close is not None:
        query = _text_of(close.find("query"))
        var = _text_of(close.find("var"))
        write = _text_of(close.find("write"))
        address = _parse_address(query)
        mask = _parse_mask(var)
        target = _parse_address(write)
        if address is not None and mask is not None and target == address:
            commit[address] = mask
    return values, commit


def _parse_address(text: str) -> int | None:
    """Read the address of a ``<close>`` step."""
    match = re.match(r"^\s*(0x[0-9a-fA-F]+)", text)
    return int(match.group(1), 16) if match else None


def _parse_mask(text: str) -> int | None:
    """Read the mask of a ``<close>`` step."""
    match = re.search(r"(0x[0-9a-fA-F]+)\s*&", text)
    return int(match.group(1), 16) if match else None


def extract_spec(spec: ET.Element) -> dict[str, Any] | None:
    """Extract the service channel and the counters of a specification."""
    factory = spec.find("./service/factory")
    if factory is None:
        return None

    read_key = parse_hex_bytes(_text_of(factory))
    if len(read_key) != 2:
        return None

    keyword = spec.find("./service/keyword")
    write_key = b""
    if keyword is not None:
        write_key = decode_keyword(parse_hex_bytes(_text_of(keyword)))
    if not write_key:
        return None

    waste = spec.find("waste")
    counters = extract_counters(waste)
    reset, commit = extract_reset(waste)

    return {
        "read_key": bytes(read_key),
        "write_key": write_key,
        "counters": counters,
        "reset": reset,
        "commit": commit,
    }


# --------------------------------------------------------------------------
# Catalogue conversion
# --------------------------------------------------------------------------


def convert(root: ET.Element) -> tuple[dict[str, Any], list[str]]:
    """Convert the catalogue into the runtime database format."""
    specs = {element.tag: element for element in root.find("devices")}

    models: dict[str, Any] = {}
    warnings: list[str] = []
    for printer in root.findall(".//printer"):
        if printer.get("brand") != "epson":
            continue

        relevant: list[dict[str, Any]] = []
        for name in (printer.get("specs") or "").split(","):
            spec = specs.get(name)
            if spec is None:
                continue
            extracted = extract_spec(spec)
            if extracted is not None:
                relevant.append(extracted)
        if not relevant:
            continue

        # Every Epson entry of the catalogue points at exactly one
        # specification that describes its service channel.
        data = relevant[-1]

        group = printer.get("model") or printer.get("short") or printer.get("title") or ""
        for name in expand_names(printer.get("short") or "", printer.get("title") or ""):
            entry = {
                "read_key": data["read_key"].hex(),
                "write_key": data["write_key"].hex(),
                "reset": {str(address): value for address, value in sorted(data["reset"].items())},
                "counters": data["counters"],
                "source": "ez-reset",
                "group": group,
                "specs": (printer.get("specs") or "").split(","),
            }
            if data["commit"]:
                entry["commit"] = {
                    str(address): mask for address, mask in sorted(data["commit"].items())
                }

            previous = models.get(name)
            if previous is not None:
                if previous["read_key"] != entry["read_key"]:
                    warnings.append(
                        f"{name}: two catalogue entries disagree on the read key "
                        f"({previous['read_key']} vs {entry['read_key']}); the first one wins"
                    )
                continue
            if not entry["counters"] and not entry["reset"]:
                # The catalogue describes a service channel but no waste
                # counter: there is nothing for this tool to read or to
                # write, so the model is left out.
                continue
            models[name] = entry
    return models, warnings


def render(document: dict[str, Any]) -> str:
    """Render the database with one model per line, like the primary one."""
    meta = json.dumps(document["_meta"], indent=1, ensure_ascii=False, sort_keys=True)
    meta = "\n".join(" " + line if line else line for line in meta.splitlines())

    lines = ["{", f' "_meta": {meta},', ' "models": {']
    names = sorted(document["models"])
    for index, name in enumerate(names):
        entry = json.dumps(
            document["models"][name], ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        comma = "," if index < len(names) - 1 else ""
        lines.append(f"  {json.dumps(name, ensure_ascii=False)}: {entry}{comma}")
    lines.append(" }")
    lines.append("}")
    return "\n".join(lines) + "\n"


LICENSE_HEADER = """\
# SPDX-License-Identifier: AGPL-3.0-only
#
# Epson maintenance parameters imported from the CiRIP/ez-reset catalogue.
#
# This file is a derived work. The per-model service channel, waste-counter
# addresses and reset values originate from:
#
#   - CiRIP/ez-reset  (AGPL-3.0)  src/ez_reset/devices.xml
#
# The parsing conventions follow Ircama/epson_print_conf (EUPL-1.2),
# parse_devices.py.
#
# The catalogue is redistributed under AGPL-3.0-only, the licence of this
# project. See NOTICE.md.
"""


# --------------------------------------------------------------------------
# Verification
# --------------------------------------------------------------------------


def verify(primary_path: Path, secondary_path: Path) -> int:
    """Compare the two databases and report their agreement."""
    sys.path.insert(0, str(REPO_ROOT / "src"))
    from prnreset.core.epson_db import load_database

    primary = load_database(primary_path)
    secondary = load_database(secondary_path)
    report = primary.compare(secondary)

    print(f"primary  : {primary_path.name} ({len(primary)} models)")
    print(f"secondary: {secondary_path.name} ({len(secondary)} models)")
    print()
    print(f"models present in both : {report.compared}")
    print(f"  read key agrees      : {report.read_key_match}/{report.compared}")
    print(f"  write key agrees     : {report.write_key_match}/{report.compared}")
    print(f"  reset map identical  : {report.reset_match}/{report.compared}")
    print(f"  reset map is a subset: {report.reset_subset}/{report.compared}")
    print(f"  same counter cells   : {report.cells_match}/{report.compared}")
    print(f"  same counter layout  : {report.layout_match}/{report.compared}")
    print(f"  models only in the primary   : {report.only_in_first}")
    print(f"  models only in the secondary : {report.only_in_second}")

    if report.disagreements:
        print()
        print(f"=== {len(report.disagreements)} disagreement(s) ===")
        for line in report.disagreements[:40]:
            print("  " + line)
        if len(report.disagreements) > 40:
            print(f"  ... and {len(report.disagreements) - 40} more")
    return 0


# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        help="path to the upstream devices.xml",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"where to write the JSON database (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--primary",
        type=Path,
        default=DEFAULT_PRIMARY,
        help="path to the primary database, used by --verify",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="compare the primary database with the generated one and report",
    )
    parser.add_argument(
        "--print-license",
        action="store_true",
        help="print the licence header to paste at the top of the generated file",
    )
    args = parser.parse_args(argv)

    if args.print_license:
        print(LICENSE_HEADER)
        return 0

    if args.verify:
        return verify(args.primary, args.output)

    if args.source is None:
        parser.error("--source is required to generate the database")

    root = ET.parse(args.source).getroot()
    models, warnings = convert(root)

    document = {
        "_meta": {
            "name": "Epson maintenance parameters (ez-reset catalogue)",
            "license": "AGPL-3.0-only",
            "description": (
                "Per-model EEPROM read/write keys, waste-counter addresses and "
                "reset values, imported from the ez-reset device catalogue."
            ),
            "provenance": PROVENANCE,
        },
        "models": models,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(document), encoding="utf-8")
    print(f"wrote {args.output} ({len(models)} models)")
    for warning in warnings:
        print(f"warning: {warning}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
