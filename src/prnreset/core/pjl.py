# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""PJL (Printer Job Language) command helpers.

PJL is the vendor-neutral command language implemented by virtually every
network and USB printer. It is also the only *documented* maintenance-ish
channel available without vendor tools, which makes it the backbone of this
project for identification and for reading status.

Reference: HP PCL/PJL Reference Guide.
"""

from __future__ import annotations

import re

__all__ = [
    "UJL_END",
    "build_command",
    "enter_language",
    "info_config",
    "info_id",
    "info_status",
    "info_ustatus",
    "parse_device_id",
    "parse_key_value_lines",
    "set_paper",
]

# Universal Job Language terminator.
UJL_END = b"\x1b%-12345X"


def build_command(*parts: str) -> bytes:
    """Build a PJL command block.

    Example::

        build_command("INFO ID")  -> b"@PJL INFO ID\\r\\n"
    """
    body = "".join(f"@PJL {p.strip()}\r\n" for p in parts if p.strip())
    return body.encode("ascii", errors="replace") + UJL_END


def info_id() -> bytes:
    """``@PJL INFO ID`` - returns the device identity string.

    Typical answer::

        MFG:HP;MDL:HP LaserJet MFP M428fdw;CMD:PCL,PCLm,PJL,UEL;CLS:PRINTER
    """
    return build_command("INFO ID")


def info_status() -> bytes:
    """``@PJL INFO STATUS`` - device status page."""
    return build_command("INFO STATUS")


def info_config() -> bytes:
    """``@PJL INFO CONFIG`` - device configuration, including the firmware.

    Laser printers answer a block of ``VERSION=``, ``PERSONALITY=`` and
    ``ID=`` lines. The firmware assistant extracts the version field; the
    block is never used to identify the model, which ``INFO ID`` does.
    """
    return build_command("INFO CONFIG")


def info_ustatus() -> bytes:
    """``@PJL INFO USTATUS`` - unsolicited job status."""
    return build_command("INFO USTATUS")


def enter_language(language: str = "PCL") -> bytes:
    """Switch the printer interpreter (``PCL``, ``POSTSCRIPT``, ``PDF``...)."""
    return build_command(f"ENTER LANGUAGE={language}")


def set_paper(source: str = "AUTO", media: str = "A4") -> bytes:
    """Select the paper source and size (used before sending raw test jobs)."""
    return build_command(f"SET PAPER={source}", f"SET MEDIATYPE={media}")


_DEVICE_ID_RE = re.compile(r"([A-Z0-9_]+):([^;]*)")


def parse_device_id(payload: bytes | str) -> dict[str, str]:
    """Parse the ``INFO ID`` answer into a dict.

    Keys are upper-cased (``MFG``, ``MDL``, ``CMD``, ``CLS``, ``MODEL``...).
    """
    text = payload.decode("latin-1", errors="replace") if isinstance(payload, bytes) else payload
    # The payload can contain several blocks; keep the first ID-looking one.
    for line in text.splitlines():
        line = line.strip()
        if "MFG:" not in line.upper():
            continue
        found: dict[str, str] = {}
        for key, value in _DEVICE_ID_RE.findall(line):
            found[key.upper()] = value.strip()
        if found:
            return found
    return _parse_bare_model(text)


def _parse_bare_model(text: str) -> dict[str, str]:
    """Read the model name out of a non-standard ``INFO ID`` answer.

    Lexmark does not answer the usual ``MFG:…;MDL:…`` block but the bare
    model name in quotes::

        @PJL INFO ID
        "Lexmark CX510de"

    The model is still enough to identify the machine, so it is reported as
    the ``MDL`` key, and the manufacturer is inferred when the name starts
    with it.
    """
    if "@PJL INFO ID" not in text.upper():
        return {}
    match = re.search(r'"([^"\r\n]{2,80})"', text)
    if not match:
        return {}
    model = match.group(1).strip()
    if not model:
        return {}
    identity = {"MDL": model}
    if model.lower().startswith("lexmark"):
        identity["MFG"] = "Lexmark"
    return identity


def parse_key_value_lines(payload: bytes | str) -> dict[str, str]:
    """Parse ``KEY value`` style lines, as found in ``INFO STATUS``.

    The status page mixes indented blocks, repeated keys and free text. Only
    the first occurrence of each key is kept, which matches the order in which
    the fields matter for a maintenance summary.
    """
    text = payload.decode("latin-1", errors="replace") if isinstance(payload, bytes) else payload
    result: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("@PJL"):
            continue
        match = re.match(r"^([A-Za-z][A-Za-z0-9 _/-]{1,40}?)\s{2,}(.+)$", line)
        if not match:
            continue
        key = match.group(1).strip().title()
        value = match.group(2).strip()
        if key and value and key not in result:
            result[key] = value
    return result
