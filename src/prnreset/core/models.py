# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Manifest schema.

The manifest is the single source of truth for a printer model. Adding support for
a new model should normally be a YAML file, not a code change.

Design rules
------------
* Everything a contributor can observe about a printer lives here.
* The schema is strict (``extra="forbid"``) so typos are caught at load time.
* Counter descriptions are localized dicts, not strings, so the UI can render
  FR and EN from the same manifest.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
_HEX_RE = re.compile(r"^(0x)?[0-9a-fA-F]+$")


class CounterKind(str, Enum):
    """Where the counter lives and how it must be reached."""

    EEPROM = "eeprom"
    FLASH = "flash"
    PJL = "pjl"
    SNMP = "snmp"
    HTTP = "http"
    CUSTOM = "custom"


class ValueEncoding(str, Enum):
    UINT8 = "uint8"
    UINT16_LE = "uint16_le"
    UINT16_BE = "uint16_be"
    UINT32_LE = "uint32_le"
    UINT32_BE = "uint32_be"
    INT32_LE = "int32_le"
    ASCII = "ascii"


class ReadStrategy(str, Enum):
    """How the raw byte blob is obtained before decoding counters."""

    EEPROM_DUMP = "eeprom_dump"
    RAW_COMMAND = "raw_command"
    NONE = "none"


class WriteStrategy(str, Enum):
    """How a counter value is written back."""

    EEPROM_PATCH = "eeprom_patch"
    RAW_COMMAND = "raw_command"
    NONE = "none"


class LevelSense(str, Enum):
    """What a percentage counter means.

    A gauge cannot be drawn without it: 10 % of a new toner cartridge
    is good news, and 10 % of a waste pad left is bad news. The two
    numbers look the same and mean the opposite.
    """

    #: 100 % is a brand-new part.
    REMAINING = "remaining"
    #: 100 % is a part at the end of its life.
    CONSUMED = "consumed"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class UsbIds(StrictModel):
    """USB identity. A model may expose several PIDs (normal vs service mode)."""

    vid: str
    pids: tuple[str, ...] = ()
    product: str | None = None
    interface: int = 0

    @field_validator("vid")
    @classmethod
    def _check_vid(cls, v: str) -> str:
        if not _HEX_RE.match(v):
            raise ValueError(f"invalid VID: {v!r}")
        return v.lower() if v.startswith("0x") else f"0x{v.lower()}"

    @field_validator("pids")
    @classmethod
    def _check_pids(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        out = []
        for pid in v:
            if not _HEX_RE.match(pid):
                raise ValueError(f"invalid PID: {pid!r}")
            out.append(pid.lower() if pid.startswith("0x") else f"0x{pid.lower()}")
        return tuple(out)


class NetworkSpec(StrictModel):
    """Network reachability. Most laser counters are exposed via SNMP, not USB."""

    snmp_community: str = "public"
    snmp_port: int = 161
    pjl_port: int = 9100
    web_port: int | None = None
    web_base_path: str = "/"


class ServiceModeSpec(StrictModel):
    """Prerequisites to access maintenance areas.

    ``steps`` holds ordered instructions. Each step is a localized mapping
    (``{"fr": ..., "en": ...}``) so the UI renders exactly one language.
    Write one *physical action* per step, not one per language.

    ``enter_commands`` holds raw transport commands (hex or PJL text) that put
    the device into service mode when the protocol requires it.
    """

    required: bool = True
    steps: tuple[dict[str, str], ...] = ()
    enter_commands: tuple[str, ...] = ()
    detect: dict[str, str] = Field(default_factory=dict)
    verify_pjl: str | None = None
    notes: dict[str, str] = Field(default_factory=dict)


class CounterSpec(StrictModel):
    """A single maintenance counter."""

    id: str
    label: dict[str, str]
    kind: CounterKind
    description: dict[str, str] = Field(default_factory=dict)
    unit: str | None = None
    #: How to read a percentage: the life left, or the life used.
    level: LevelSense | None = None

    # Byte-oriented counters (EEPROM / FLASH)
    offset: int | None = None
    encoding: ValueEncoding = ValueEncoding.UINT32_BE
    read_strategy: ReadStrategy = ReadStrategy.EEPROM_DUMP
    write_strategy: WriteStrategy = WriteStrategy.NONE
    threshold: int | None = None
    writable: bool = False
    write_offset: int | None = None
    write_value: int = 0
    write_mask: int | None = None
    write_command: str | None = None
    #: Explicit list of the storage cells a multi-cell counter is made of.
    #:
    #: Epson waste counters span several EEPROM cells whose order is not
    #: the numerical order of their addresses. When this list is present it
    #: is authoritative; otherwise the counter is assumed to occupy
    #: ``offset``..``offset + byte_width - 1``.
    cells: tuple[int, ...] = ()

    # Protocol-oriented counters
    oid: str | None = None
    scale: float | None = None
    pjl_command: str | None = None
    pjl_extract: str | None = None
    url: str | None = None
    json_path: str | None = None
    regex: str | None = None
    #: Named extraction strategy, for the pages that need more than a regex.
    #:
    #: ``json_path`` and ``regex`` cover the simple cases; some vendor web
    #: interfaces describe their state in a structured document that has to
    #: be parsed properly. ``parser`` names the strategy (``lexmark-supplies``
    #: reads the Lexmark supply page), ``selector`` chooses the item in it
    #: and ``field`` chooses the value to report.
    parser: str | None = None
    selector: str | None = None
    field: str | None = None

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not re.match(r"^[a-z0-9][a-z0-9_-]{0,47}$", v):
            raise ValueError(f"invalid counter id: {v!r}")
        return v

    @field_validator("label")
    @classmethod
    def _check_label(cls, v: dict[str, str]) -> dict[str, str]:
        if "en" not in v:
            raise ValueError("counter label must provide at least an 'en' translation")
        return v

    @model_validator(mode="after")
    def _check_consistency(self) -> CounterSpec:
        if self.kind in (CounterKind.EEPROM, CounterKind.FLASH):
            if self.offset is None and not self.cells:
                raise ValueError(
                    f"counter {self.id!r}: 'offset' or 'cells' is required for byte counters"
                )
            if self.cells and self.offset is None:
                object.__setattr__(self, "offset", min(self.cells))
        if self.kind is CounterKind.SNMP and not self.oid:
            raise ValueError(f"counter {self.id!r}: 'oid' is required for SNMP counters")
        if self.kind is CounterKind.PJL and not self.pjl_command:
            raise ValueError(f"counter {self.id!r}: 'pjl_command' is required for PJL counters")
        if self.kind is CounterKind.HTTP and not self.url:
            raise ValueError(f"counter {self.id!r}: 'url' is required for HTTP counters")
        if self.parser and self.kind is not CounterKind.HTTP:
            raise ValueError(f"counter {self.id!r}: 'parser' is only meaningful for HTTP counters")
        if self.parser and not self.selector:
            raise ValueError(f"counter {self.id!r}: 'selector' is required with 'parser'")
        if self.writable and self.write_strategy is WriteStrategy.NONE:
            raise ValueError(f"counter {self.id!r}: writable counters need a write_strategy")
        if self.write_strategy is WriteStrategy.EEPROM_PATCH and self.write_offset is None:
            raise ValueError(f"counter {self.id!r}: eeprom_patch needs 'write_offset'")
        return self

    @property
    def byte_width(self) -> int:
        return {
            ValueEncoding.UINT8: 1,
            ValueEncoding.UINT16_LE: 2,
            ValueEncoding.UINT16_BE: 2,
            ValueEncoding.UINT32_LE: 4,
            ValueEncoding.UINT32_BE: 4,
            ValueEncoding.INT32_LE: 4,
            ValueEncoding.ASCII: 8,
        }[self.encoding]

    @property
    def cell_addresses(self) -> tuple[int, ...]:
        """The storage cells this counter is made of.

        The explicit ``cells`` list wins when it is present; otherwise the
        counter occupies ``offset``..``offset + byte_width - 1``.
        """
        if self.cells:
            return self.cells
        if self.offset is None:
            return ()
        return tuple(range(self.offset, self.offset + self.byte_width))


class ProtocolSpec(StrictModel):
    """Transport-level capabilities for a model.

    ``notes`` is a list of localized mappings, exactly like the manifest-level
    ``notes``: one physical fact per entry, translated in every language.
    """

    pjl: bool = False
    escp: bool = False
    read_strategy: ReadStrategy = ReadStrategy.NONE
    write_strategy: WriteStrategy = WriteStrategy.NONE
    read_commands: dict[str, str] = Field(default_factory=dict)
    write_commands: dict[str, str] = Field(default_factory=dict)
    eeprom_access: str | None = None
    notes: tuple[dict[str, str], ...] = ()


class PrinterManifest(StrictModel):
    """Everything known about one printer model."""

    id: str
    brand: str
    model: str
    display_name: str
    aliases: tuple[str, ...] = ()
    usb: UsbIds | None = None
    network: NetworkSpec = Field(default_factory=NetworkSpec)
    service_mode: ServiceModeSpec = Field(default_factory=ServiceModeSpec)
    counters: tuple[CounterSpec, ...] = ()
    protocol: ProtocolSpec = Field(default_factory=ProtocolSpec)
    notes: tuple[dict[str, str], ...] = ()
    verified: bool = False
    firmware_known_good: tuple[str, ...] = ()
    last_reviewed: str | None = None

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not _ID_RE.match(v):
            raise ValueError(f"invalid manifest id: {v!r}")
        return v

    @field_validator("counters")
    @classmethod
    def _unique_counter_ids(cls, v: tuple[CounterSpec, ...]) -> tuple[CounterSpec, ...]:
        seen: set[str] = set()
        for c in v:
            if c.id in seen:
                raise ValueError(f"duplicate counter id: {c.id!r}")
            seen.add(c.id)
        return v

    @property
    def writable_counters(self) -> tuple[CounterSpec, ...]:
        return tuple(c for c in self.counters if c.writable)

    def counter(self, counter_id: str) -> CounterSpec | None:
        for c in self.counters:
            if c.id == counter_id:
                return c
        return None

    def localized(self, field: dict[str, str], lang: str, fallback: str = "en") -> str:
        """Resolve a localized dict with graceful fallback chain."""
        if not field:
            return ""
        if lang in field:
            return field[lang]
        if fallback in field:
            return field[fallback]
        return next(iter(field.values()), "")


def manifest_to_dict(manifest: PrinterManifest) -> dict[str, Any]:
    """Serialize a manifest back to plain data (for export / community sync)."""
    return manifest.model_dump(mode="json")
