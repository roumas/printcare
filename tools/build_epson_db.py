#!/usr/bin/env python3
"""Regenerate ``src/prnreset/resources/db/epson.json``.

The Epson maintenance database (per-model read/write keys, waste-counter
addresses and reset values) is **not** written by hand: it is the merged
output of two independent upstream projects, cross-validated against each
other by their authors. This script converts that merged database into the
compact JSON format the application loads at runtime.

Provenance
----------

The merged database comes from:

* ``Ircama/epson_print_conf`` — EUPL-1.2 — verified profiles with counter
  dividers (107 models).
* ``atufi/reinkpy`` — AGPL-3.0 — the wide model coverage.

``MAkcanca/epson-waste-reset`` performs the merge and the cross-validation
and is the upstream of the artefact consumed here. Both source licences are
compatible with this project's AGPL-3.0 licence (see ``NOTICE.md``).

Usage
-----

::

    python tools/build_epson_db.py --source path/to/models.py
    python tools/build_epson_db.py --source path/to/models.py --print-license

Without ``--source`` the script only validates the shipped database.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "src" / "prnreset" / "resources" / "db" / "epson.json"

#: Provenance recorded in the generated file.
PROVENANCE = {
    "merged_database": {
        "project": "MAkcanca/epson-waste-reset",
        "url": "https://github.com/MAkcanca/epson-waste-reset",
        "license": "EUPL-1.2",
        "commit": "e1d0f2ef020031bac19102f3d8817e891e3088b0",
    },
    "sources": [
        {
            "project": "Ircama/epson_print_conf",
            "url": "https://github.com/Ircama/epson_print_conf",
            "license": "EUPL-1.2",
            "role": "verified model profiles with counter dividers",
        },
        {
            "project": "atufi/reinkpy",
            "url": "https://codeberg.org/atufi/reinkpy",
            "license": "AGPL-3.0",
            "role": "wide model coverage (EEPROM addresses and keys)",
        },
    ],
}


def load_upstream(path: Path) -> dict[str, Any]:
    """Import the upstream ``models.py`` without polluting ``sys.path``."""
    spec = importlib.util.spec_from_file_location("_upstream_epson_models", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return dict(module.MODELS)


def convert(models: dict[str, Any]) -> dict[str, Any]:
    """Convert the upstream structure into the runtime format."""
    out: dict[str, Any] = {}
    for name in sorted(models):
        entry = models[name]
        read_key = bytes(entry["read_key"])
        write_key = bytes(entry["write_key"])
        if len(read_key) != 2:
            raise SystemExit(f"{name}: read key is not two bytes")
        if not write_key:
            raise SystemExit(f"{name}: empty write key")

        counters = []
        for counter_id, addresses, divider in entry.get("counters", []):
            counters.append(
                {
                    "id": counter_id,
                    "addresses": [int(a) for a in addresses],
                    "divider": None if divider is None else float(divider),
                }
            )

        out[name] = {
            "read_key": read_key.hex(),
            "write_key": write_key.hex(),
            "reset": {str(int(addr)): int(value) for addr, value in entry["reset"].items()},
            "counters": counters,
            "source": entry.get("source", "unknown"),
        }
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        help="path to the upstream models.py (the merged database)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"where to write the JSON database (default: {DEFAULT_OUTPUT})",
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

    if args.source is None:
        print(f"validating {args.output}")
        data = json.loads(args.output.read_text(encoding="utf-8"))
        models = data.get("models", {})
        print(f"  {len(models)} models")
        for name, entry in list(models.items())[:3]:
            print(f"  {name}: {entry['read_key']} / {entry['write_key']}")
        return 0

    upstream = load_upstream(args.source)
    converted = convert(upstream)
    document = {
        "_meta": {
            "name": "Epson maintenance parameter database",
            "license": "AGPL-3.0-only",
            "description": (
                "Per-model EEPROM read/write keys, waste-counter addresses and "
                "reset values for Epson inkjets."
            ),
            "provenance": PROVENANCE,
        },
        "models": converted,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(document), encoding="utf-8")
    print(f"wrote {args.output} ({len(converted)} models)")
    return 0


def render(document: dict[str, Any]) -> str:
    """Render the database with one model per line.

    A fully indented dump triples the size of a 1 200-entry file and makes
    every diff unreadable. One model per line keeps the file reviewable
    while staying valid JSON.
    """
    meta = json.dumps(document["_meta"], indent=1, ensure_ascii=False, sort_keys=True)
    # Re-indent the metadata block to sit inside the object.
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
# Epson maintenance parameter database.
#
# This file is a derived work. It contains per-model maintenance constants
# (EEPROM read/write keys, waste-counter addresses and reset values) that
# originate from the open-source projects listed in NOTICE.md:
#
#   - Ircama/epson_print_conf  (EUPL-1.2)
#   - atufi/reinkpy            (AGPL-3.0)
#
# merged and cross-validated by MAkcanca/epson-waste-reset (EUPL-1.2).
#
# The merged database is redistributed under AGPL-3.0-only, which the
# EUPL-1.2 appendix explicitly lists as a compatible licence.
"""


if __name__ == "__main__":
    sys.exit(main())
