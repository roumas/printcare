# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""ESC/P and ESC/P2 helpers.

ESC/P is the classic command set for dot-matrix and inkjet printers. Some
maintenance counters are exposed through undocumented ESC/P extensions that
vendors inherited from Epson, so the manifest can carry raw command strings.

Command strings in manifests use a tiny textual notation:

* ``"\\x1b@``          - escape sequences
* ``"HEX:1b 40"``     - raw hexadecimal bytes
* plain text          - sent as-is (ASCII)

This keeps manifests readable while remaining exact on the wire.
"""

from __future__ import annotations

import re

__all__ = ["ESC", "FS", "parse_command", "parse_hex"]

ESC = b"\x1b"
FS = b"\x1c"

_ESCAPES = {
    "n": b"\n",
    "r": b"\r",
    "t": b"\t",
    "e": b"\x1b",
    "f": b"\x0c",
    "0": b"\x00",
    "\\": b"\\",
    "x": ESC,
}

_HEX_RE = re.compile(r"^[0-9a-fA-F]{2}$")


def parse_hex(text: str) -> bytes:
    """Parse a hexadecimal string into bytes.

    Accepts ``"1b 40"``, ``"1b40"``, ``"1B:40"`` and ``"0x1b 0x40"``.
    """
    cleaned = text.replace("0x", "").replace("0X", "")
    cleaned = re.sub(r"[\s,:_-]+", " ", cleaned).strip()
    if not cleaned:
        return b""
    # A group may hold several bytes ("1b40") or a single one ("1b").
    cleaned = cleaned.replace(" ", "")
    if len(cleaned) % 2:
        raise ValueError(f"hex string has an odd number of digits: {text!r}")
    out = bytearray()
    for index in range(0, len(cleaned), 2):
        chunk = cleaned[index : index + 2]
        if not _HEX_RE.match(chunk):
            raise ValueError(f"invalid hex byte: {chunk!r}")
        out.append(int(chunk, 16))
    return bytes(out)


def parse_command(text: str) -> bytes:
    """Parse a manifest command string into raw bytes.

    ``HEX:`` prefix wins over everything else. Otherwise ``\\xNN`` and the
    common shorthand escapes are expanded.
    """
    if text.startswith("HEX:"):
        return parse_hex(text[4:])

    out = bytearray()
    i = 0
    while i < len(text):
        char = text[i]
        if char == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt == "x" and i + 3 < len(text):
                try:
                    out.append(int(text[i + 2 : i + 4], 16))
                    i += 4
                    continue
                except ValueError:
                    pass
            if nxt in _ESCAPES:
                out.extend(_ESCAPES[nxt])
                i += 2
                continue
            out.append(ord(nxt))
            i += 2
            continue
        out.extend(char.encode("latin-1", errors="replace"))
        i += 1
    return bytes(out)
