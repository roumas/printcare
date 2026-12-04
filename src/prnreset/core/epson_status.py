# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors
#
# The ST2 status format and the code tables below follow the description
# published by the open-source "epson_print_conf" project
# (https://github.com/Ircama/epson_print_conf), licensed under the
# European Union Public Licence 1.2.

"""Decoding of the Epson ``@BDC ST2`` status block.

Epson printers answer a status query with a binary block that looks like::

    \\x00@BDC ST2\\r\\n<len_lo><len_hi>[type][len][value]...

The block carries the printer state, the ink levels, the serial number and,
when something is wrong, an error code and one or more warning codes. This
module decodes it without any I/O, so it is fully testable offline.

Only the fields this project uses are decoded. Unknown fields are kept in
:attr:`EpsonStatus.fields` so that a screenshot of the raw block can be
compared with what the interface shows.
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = [
    "COLOUR_NAMES",
    "ERROR_CODES",
    "ST2_MARKER",
    "STATUS_CODES",
    "WARNING_CODES",
    "EpsonStatus",
    "InkLevel",
    "parse_st2",
    "parse_version",
]

#: The marker every ST2 block starts with. The printer prefixes it with a NUL.
ST2_MARKER = b"@BDC ST2\r\n"

#: Cartridge colour identifiers, as reported in the ink field (``0x0F``).
COLOUR_NAMES: dict[int, str] = {
    0x01: "black",
    0x03: "cyan",
    0x04: "magenta",
    0x05: "yellow",
    0x06: "light_cyan",
    0x07: "light_magenta",
    0x0A: "light_black",
    0x0B: "matte_black",
    0x0F: "light_light_black",
    0x10: "orange",
    0x11: "green",
}

#: Printer states (field ``0x01``).
STATUS_CODES: dict[int, str] = {
    0x00: "error",
    0x01: "self_printing",
    0x02: "busy",
    0x03: "waiting",
    0x04: "idle",
    0x05: "paused",
    0x07: "cleaning",
    0x08: "factory",
    0x0A: "shutdown",
    0x0F: "nozzle_check",
    0x11: "charging",
}

#: Error codes (field ``0x02``). Kept as English tokens: the interface
#: translates them through its own knowledge base, and the token is stable.
ERROR_CODES: dict[int, str] = {
    0x00: "fatal_error",
    0x01: "other_interface_selected",
    0x02: "cover_open",
    0x04: "paper_jam",
    0x05: "ink_out",
    0x06: "paper_out",
    0x0C: "paper_mismatch",
    0x10: "waste_ink_overflow",
    0x11: "tear_off_position",
    0x12: "double_feed",
    0x1A: "cartridge_cover_open",
    0x1C: "cutter_error",
    0x1D: "cutter_jam",
    0x22: "maintenance_cartridge_missing",
    0x25: "rear_cover_open",
    0x29: "cdr_tray_out",
    0x2A: "memory_card_error",
    0x2B: "tray_cover_open",
    0x2C: "ink_cartridge_overflow",
    0x2F: "battery_voltage",
    0x30: "battery_temperature",
    0x31: "battery_empty",
    0x33: "initial_filling",
    0x36: "maintenance_cover_open",
    0x37: "scanner_cover_open",
    0x41: "maintenance_request",
    0x47: "printing_disabled",
    0x4A: "maintenance_box_near_end",
    0x4B: "driver_mismatch",
}

#: Warning codes (field ``0x04``).
WARNING_CODES: dict[int, str] = {
    0x10: "ink_low_black_yellow",
    0x11: "ink_low_magenta",
    0x12: "ink_low_yellow_cyan",
    0x13: "ink_low_cyan_matte_black",
    0x14: "ink_low_photo_black",
    0x15: "ink_low_red",
    0x16: "ink_low_blue",
    0x17: "ink_low_gloss",
    0x44: "black_print_mode",
    0x51: "cleaning_disabled_cyan",
    0x52: "cleaning_disabled_magenta",
    0x53: "cleaning_disabled_yellow",
    0x54: "cleaning_disabled_black",
}


@dataclass(frozen=True)
class InkLevel:
    """One ink cartridge, as reported in the ST2 block."""

    #: Cartridge slot identifier (``0x01``, ``0x03``...).
    colour: int
    #: Secondary ink-colour identifier, when the printer reports one.
    ink_color: int | None
    #: Level from 0 to 100, or ``None`` when the printer does not report it.
    percent: int | None
    #: Canonical colour name (``black``, ``cyan``...) or ``unknown``.
    name: str

    @property
    def label_key(self) -> str:
        """The i18n key of the cartridge name."""
        return f"ink.{self.name}"


@dataclass(frozen=True)
class EpsonStatus:
    """Decoded ST2 status block."""

    status_code: int | None = None
    error_code: int | None = None
    warning_codes: tuple[int, ...] = ()
    inks: tuple[InkLevel, ...] = ()
    serial: str = ""
    maintenance_boxes: tuple[int, ...] = ()
    #: Every raw field, keyed by its type byte. Used for the raw view.
    fields: dict[int, bytes] = field(default_factory=dict)

    @property
    def status_name(self) -> str:
        if self.status_code is None:
            return "unknown"
        return STATUS_CODES.get(self.status_code, f"unknown_{self.status_code}")

    @property
    def error_name(self) -> str:
        if self.error_code is None:
            return ""
        return ERROR_CODES.get(self.error_code, f"unknown_{self.error_code}")

    @property
    def warning_names(self) -> tuple[str, ...]:
        return tuple(WARNING_CODES.get(code, f"unknown_{code}") for code in self.warning_codes)

    @property
    def ready(self) -> bool:
        """Whether the printer says it is ready to accept a job."""
        return self.status_code in (0x03, 0x04)


def parse_st2(payload: bytes) -> EpsonStatus:
    """Decode an ``@BDC ST2`` answer.

    Raises :class:`ValueError` when the marker or the declared length is
    missing: a truncated block must be reported, never silently read as an
    empty status.
    """
    start = payload.find(ST2_MARKER)
    if start < 0:
        preview = payload[:40].decode("latin-1", errors="replace")
        raise ValueError(f"not an ST2 status block: {preview!r}")

    body = payload[start + len(ST2_MARKER) :]
    if len(body) < 2:
        raise ValueError("truncated ST2 block: the length is missing")
    declared = int.from_bytes(body[:2], "little")
    body = body[2:]
    if declared > len(body):
        raise ValueError(f"truncated ST2 block: {declared} bytes announced, {len(body)} present")
    body = body[:declared]

    fields: dict[int, bytes] = {}
    offset = 0
    while offset + 2 <= len(body):
        field_type = body[offset]
        length = body[offset + 1]
        value = body[offset + 2 : offset + 2 + length]
        offset += 2 + length
        if len(value) != length:
            break
        fields[field_type] = value

    status_code = fields[0x01][0] if fields.get(0x01) else None
    error_code = fields[0x02][0] if fields.get(0x02) else None
    warning_codes = tuple(fields[0x04]) if fields.get(0x04) else ()

    inks: list[InkLevel] = []
    ink_field = fields.get(0x0F)
    if ink_field:
        stride = ink_field[0] or 3
        index = 1
        while index + stride <= len(ink_field):
            entry = ink_field[index : index + stride]
            colour = entry[0]
            ink_color = entry[1] if stride >= 2 else None
            percent = entry[2] if stride >= 3 else None
            inks.append(
                InkLevel(
                    colour=colour,
                    ink_color=ink_color,
                    percent=percent,
                    name=COLOUR_NAMES.get(colour, "unknown"),
                )
            )
            index += stride

    serial = ""
    serial_field = fields.get(0x1F) or fields.get(0x40)
    if serial_field:
        serial = serial_field.decode("latin-1", errors="replace").strip()

    boxes: list[int] = []
    box_field = fields.get(0x37)
    if box_field:
        width = box_field[0] or 1
        index = 1
        while index + width <= len(box_field):
            boxes.append(box_field[index])
            index += width

    return EpsonStatus(
        status_code=status_code,
        error_code=error_code,
        warning_codes=warning_codes,
        inks=tuple(inks),
        serial=serial,
        maintenance_boxes=tuple(boxes),
        fields=fields,
    )


def parse_version(answer: bytes) -> str | None:
    """Extract the firmware version from a ``vi`` answer.

    The answer looks like ``vi:00:RF11I5;``. The six characters encode the
    firmware revision; when the date part is readable, it is appended in
    parentheses. A non-conforming answer returns ``None`` instead of a
    guess.
    """
    import datetime
    import re

    text = answer.decode("latin-1", errors="replace")
    match = re.search(r"vi:00:(.{6})", text)
    if not match:
        return None
    raw = match.group(1)
    try:
        year = ord(raw[4:5]) + 1945
        month = int(raw[5:6], 16)
        day = int(raw[2:4])
        date = datetime.date(year, month, day)
    except (ValueError, IndexError):
        return raw
    return f"{raw} ({date.isoformat()})"
