# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Error-code troubleshooting.

A printer that refuses to work always says *something*: an Epson ``@BDC
ST2`` error code, a PJL ``CODE=`` line, or a Printer MIB alert description.
This module turns those raw signals into a cause and a list of solutions,
using a small knowledge base shipped as JSON.

The knowledge base is deliberately separate from the code so that a
contributor can add a code without touching Python. Unknown codes are not
hidden: they are reported with their raw text and generic advice.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from prnreset.core import pjl
from prnreset.core.epson_status import EpsonStatus
from prnreset.core.transport import Transport, TransportError

__all__ = [
    "CODE_BRANDS",
    "Fault",
    "FaultReport",
    "explain_epson",
    "explain_pjl_text",
    "find_brand_codes",
    "lookup_code",
    "read_faults",
    "read_pjl_status",
    "read_snmp_texts",
]

KNOWLEDGE_PATH = Path(__file__).resolve().parent.parent / "resources" / "knowledge" / "faults.json"

#: Printer MIB objects that carry a human-readable state.
PRT_CONSOLE_TEXT_OID = "1.3.6.1.2.1.43.16.5.1.2"
PRT_ALERT_DESC_OID = "1.3.6.1.2.1.43.18.1.1.8"

#: Ink colour tokens, translated for the generated ink-level faults.
COLOUR_LABELS: dict[str, dict[str, str]] = {
    "black": {"fr": "noir", "en": "black"},
    "matte_black": {"fr": "noir mat", "en": "matte black"},
    "cyan": {"fr": "cyan", "en": "cyan"},
    "magenta": {"fr": "magenta", "en": "magenta"},
    "yellow": {"fr": "jaune", "en": "yellow"},
    "light_cyan": {"fr": "cyan clair", "en": "light cyan"},
    "light_magenta": {"fr": "magenta clair", "en": "light magenta"},
    "light_black": {"fr": "noir clair", "en": "light black"},
    "light_light_black": {"fr": "noir très clair", "en": "light light black"},
    "orange": {"fr": "orange", "en": "orange"},
    "green": {"fr": "vert", "en": "green"},
    "unknown": {"fr": "inconnue", "en": "unknown"},
}


@dataclass(frozen=True)
class Fault:
    """One explained problem."""

    key: str
    code: str
    title: dict[str, str]
    cause: dict[str, str]
    solutions: tuple[dict[str, str], ...]
    severity: str
    source: str
    #: What a technician needs on top: internal cause, part, procedure.
    #: Shown in technician mode only.
    technician: dict[str, str] = field(default_factory=dict)
    #: Where to go to fix it: ``{"type": "page"|"guide"|"backup", "target": ...}``.
    actions: tuple[dict[str, str], ...] = ()

    def summary(self) -> dict[str, Any]:
        """What a backup or the journal keeps of this fault."""
        return {
            "key": self.key,
            "code": self.code,
            "title": dict(self.title),
            "severity": self.severity,
        }


@dataclass
class FaultReport:
    """Everything the tool could learn about the state of a printer."""

    device: str = ""
    model: str = ""
    brand: str = ""
    source: str = ""
    faults: list[Fault] = field(default_factory=list)
    status_fields: dict[str, str] = field(default_factory=dict)
    reason: str = ""

    @property
    def has_faults(self) -> bool:
        return bool(self.faults)

    def add(self, faults: list[Fault], source: str) -> None:
        seen = {(fault.code, fault.key) for fault in self.faults}
        for fault in faults:
            if (fault.code, fault.key) in seen:
                continue
            self.faults.append(fault)
            seen.add((fault.code, fault.key))
        if faults and source not in self.source.split(", "):
            self.source = f"{self.source}, {source}".strip(", ")


@lru_cache(maxsize=1)
def _knowledge() -> dict[str, dict[str, Any]]:
    if not KNOWLEDGE_PATH.exists():
        return {}
    return json.loads(KNOWLEDGE_PATH.read_text(encoding="utf-8"))


def _entry(key: str) -> dict[str, Any] | None:
    return _knowledge().get(key)


def _format(mapping: dict[str, str], **kwargs: object) -> dict[str, str]:
    """Format every language of a localized string with the same values."""
    result: dict[str, str] = {}
    for lang, text in mapping.items():
        try:
            result[lang] = text.format(**kwargs)
        except (KeyError, ValueError):
            result[lang] = text
    return result


def _make_fault(key: str, *, code: str, source: str, **kwargs: object) -> Fault | None:
    entry = _entry(key)
    if entry is None:
        return None
    return Fault(
        key=key,
        code=code,
        title=_format(entry["title"], code=code, **kwargs),
        cause=_format(entry["cause"], code=code, **kwargs),
        solutions=tuple(_format(item, code=code, **kwargs) for item in entry.get("solutions", [])),
        severity=entry.get("severity", "caution"),
        source=source,
        technician=_format(entry.get("technician", {}), code=code, **kwargs),
        actions=tuple(dict(action) for action in entry.get("actions", [])),
    )


# ------------------------------------------------------------ brand codes

#: Brands whose own codes have a sheet, and how a code looks in their texts.
#: HP and Lexmark put the code first on the panel ("13.20.00 Jam in tray 2",
#: "31.40 Missing cartridge"); Kyocera prefixes service calls with C; Canon
#: uses four hexadecimal digits (support codes); Brother says "Error 46".
BRAND_CODE_PATTERNS: dict[str, re.Pattern[str]] = {
    "canon": re.compile(r"\b([0-9A-F]{4})\b"),
    "brother": re.compile(r"(?:error|erreur|err\.?|init)\s*#?\s*([0-9A-F]{2})\b", re.IGNORECASE),
    "hp": re.compile(r"^\s*(\d{2})(?:\.[0-9A-Z]+)*\b", re.IGNORECASE),
    "kyocera": re.compile(r"\b(C\d{4})\b", re.IGNORECASE),
    "lexmark": re.compile(r"^\s*(\d{2,3})(?:\.[0-9A-Z]+)*\b", re.IGNORECASE),
}

#: Brands offered by the code search, in display order.
CODE_BRANDS: tuple[str, ...] = ("epson", "canon", "brother", "hp", "kyocera", "lexmark")


def _brand_key(brand: str, code: str) -> str:
    return f"{brand}.code.{code.upper()}"


def find_brand_codes(brand: str, text: str) -> list[str]:
    """The codes of ``brand`` that ``text`` mentions and that have a sheet."""
    pattern = BRAND_CODE_PATTERNS.get(brand.strip().lower())
    if pattern is None or not text:
        return []
    found: list[str] = []
    for match in pattern.finditer(text):
        code = match.group(1).upper()
        if _entry(_brand_key(brand.lower(), code)) is not None and code not in found:
            found.append(code)
    return found


def _pjl_code_key(code: str) -> str | None:
    """The fault matching an HP PJL status code, from its documented range."""
    if not code.isdigit() or len(code) != 5:
        return None
    value = int(code)
    if value == 40021:
        return "generic.cover"
    if value in (40022,) or 42000 <= value <= 42999 or 44000 <= value <= 44999:
        return "generic.jam"
    if value == 40038:
        return "generic.consumable"
    if 41000 <= value <= 41999:
        return "generic.paper"
    if 50000 <= value <= 50999:
        return "pjl.hardware"
    return None


def lookup_code(brand: str, code: str) -> list[Fault]:
    """Explain a code typed by hand, without a printer: the code search.

    ``brand`` is one of :data:`CODE_BRANDS`. Epson codes are the status
    codes of the ST2 block (``0x10`` or ``10``). A code without a sheet
    returns the generic "unknown code" fault, so the answer is never empty.
    """
    brand = brand.strip().lower()
    raw = code.strip()
    source = "lookup"
    if not raw:
        return []
    if brand == "epson":
        text = raw.lower().removeprefix("0x")
        try:
            value = int(text, 16)
        except ValueError:
            value = -1
        if 0 <= value <= 0xFF:
            fault = _make_fault(_epson_error_key(value), code=f"0x{value:02X}", source=source)
            return [fault] if fault is not None else []
    else:
        cleaned = re.sub(r"^(?:error|erreur|err\.?|code)\s*", "", raw, flags=re.IGNORECASE)
        candidates = [cleaned.upper()]
        head = re.match(r"([0-9A-Za-z]+)", cleaned)
        if head:
            candidates.append(head.group(1).upper())
        for candidate in candidates:
            fault = _make_fault(_brand_key(brand, candidate), code=raw, source=source)
            if fault is not None:
                return [fault]
        pjl_key = _pjl_code_key(cleaned)
        if pjl_key is not None:
            fault = _make_fault(pjl_key, code=raw, source=source, detail=raw)
            if fault is not None:
                return [fault]
    fault = _make_fault("generic.unknown", code=raw, source=source, detail=raw)
    return [fault] if fault is not None else []


def _epson_error_key(code: int) -> str:
    key = f"epson.err.0x{code:02x}"
    return key if _entry(key) is not None else "epson.err.unknown"


def _epson_warning_key(code: int) -> str:
    if 0x10 <= code <= 0x17:
        return "epson.warn.ink_low"
    if 0x51 <= code <= 0x54:
        return "epson.warn.cleaning_disabled"
    if code == 0x44:
        return "epson.warn.black_print_mode"
    return "generic.unknown"


def explain_epson(
    status: EpsonStatus,
    *,
    source: str = "EPSON-CTRL ST2",
    ignore_cartridges: bool = False,
) -> list[Fault]:
    """Turn an Epson ST2 status into explained faults.

    ``ignore_cartridges`` drops the faults that only concern a cartridge
    (low ink, vendor cartridge warning). It is meant for a printer fitted
    with third-party cartridges that the firmware reports as unknown: the
    tool stops nagging about a supply the operator chose to use, while still
    reporting waste-pad, paper and hardware faults.
    """
    faults: list[Fault] = []
    if status.error_code is not None:
        fault = _make_fault(
            _epson_error_key(status.error_code),
            code=f"0x{status.error_code:02X}",
            source=source,
        )
        if fault is not None and not (ignore_cartridges and _is_cartridge_fault(fault)):
            faults.append(fault)

    for warning in status.warning_codes:
        fault = _make_fault(
            _epson_warning_key(warning),
            code=f"0x{warning:02X}",
            source=source,
            detail=f"0x{warning:02X}",
        )
        if fault is not None and not (ignore_cartridges and _is_cartridge_fault(fault)):
            faults.append(fault)

    if status.status_code == 0 and status.error_code is None:
        fault = _make_fault("epson.status.error", code="status", source=source)
        if fault is not None:
            faults.append(fault)

    if ignore_cartridges:
        return faults

    for ink in status.inks:
        if ink.percent is None or ink.percent > 10:
            continue
        labels = COLOUR_LABELS.get(ink.name, COLOUR_LABELS["unknown"])
        faults.append(
            Fault(
                key="epson.ink.low",
                code=f"ink:{ink.name}",
                title={
                    "fr": f"Cartouche presque vide : {labels['fr']}",
                    "en": f"Cartridge nearly empty: {labels['en']}",
                },
                cause={
                    "fr": f"La cartouche {labels['fr']} ne contient plus que {ink.percent} % d'encre.",
                    "en": f"The {labels['en']} cartridge has only {ink.percent} % ink left.",
                },
                solutions=(
                    {
                        "fr": f"Remplacez la cartouche {labels['fr']} par une cartouche du bon modèle.",
                        "en": f"Replace the {labels['en']} cartridge with one of the correct model.",
                    },
                ),
                severity="caution",
                source=source,
            )
        )
    return faults


#: Fault keys that only concern a cartridge, not the machine itself.
CARTRIDGE_FAULT_KEYS = frozenset(
    {
        "epson.ink.low",
        "epson.warn.ink_low",
        "generic.consumable",
        "canon.code.1600",
        "hp.code.10",
        "lexmark.code.88",
    }
)


def _is_cartridge_fault(fault: Fault) -> bool:
    return fault.key in CARTRIDGE_FAULT_KEYS


def explain_pjl_text(
    code: str,
    text: str,
    *,
    source: str = "PJL",
    ignore_cartridges: bool = False,
    brand: str = "",
) -> list[Fault]:
    """Explain a PJL status code from the text the printer displays.

    A code of the brand found in the text (``Error 46``, ``C6000``,
    ``13.20.00``…) has its own sheet and wins. Otherwise the words of the
    text decide, and the documented PJL range of ``code`` when the words
    say nothing useful.
    """
    brand_faults: list[Fault] = []
    for found in find_brand_codes(brand, text):
        fault = _make_fault(
            _brand_key(brand.lower(), found), code=found, source=source, detail=text.strip()
        )
        if fault is not None:
            brand_faults.append(fault)
    if brand_faults:
        if ignore_cartridges:
            brand_faults = [f for f in brand_faults if not _is_cartridge_fault(f)]
        return brand_faults

    lowered = text.lower().strip()
    if not lowered:
        key = "generic.unknown"
    elif "ready" in lowered and "not" not in lowered:
        return []
    elif any(word in lowered for word in ("jam", "stuck", "misfeed")):
        key = "generic.jam"
    elif any(word in lowered for word in ("cover", "door")) and "open" in lowered:
        key = "generic.cover"
    elif any(
        word in lowered for word in ("waste", "maintenance box", "maintenance tank", "overflow")
    ):
        key = "generic.waste"
    elif any(word in lowered for word in ("fuser", "temperature", "overheat")):
        key = "generic.fuser"
    elif any(word in lowered for word in ("drum", "imaging", "photoconductor")):
        key = "generic.drum"
    elif any(word in lowered for word in ("toner", "cartridge", "ink", "consumable", "supply")):
        key = "generic.consumable"
    elif any(word in lowered for word in ("memory", "storage")):
        key = "generic.memory"
    elif any(word in lowered for word in ("offline", "off line", "not connected")):
        key = "generic.offline"
    elif any(word in lowered for word in ("paper", "tray", "media")):
        key = "generic.paper"
    else:
        key = "generic.service"

    if key in ("generic.service", "generic.unknown"):
        key = _pjl_code_key(code) or key

    if ignore_cartridges and key == "generic.consumable":
        return []

    fault = _make_fault(key, code=code or "PJL", source=source, detail=text.strip() or "-")
    return [fault] if fault is not None else []


def read_pjl_status(transport: Transport) -> tuple[str, str, str]:
    """Read ``@PJL INFO STATUS`` and return ``(code, display, raw)``."""
    try:
        payload = transport.exchange(pjl.info_status(), timeout=3.0)
    except (TransportError, OSError):
        return "", "", ""
    text = payload.decode("latin-1", errors="replace")
    code_match = re.search(r"CODE\s*=\s*(\d+)", text, re.IGNORECASE)
    display_match = re.search(r'DISPLAY\s*=\s*"?([^"\r\n]*)"?', text, re.IGNORECASE)
    code = code_match.group(1) if code_match else ""
    display = display_match.group(1).strip() if display_match else ""
    return code, display, text


def read_snmp_texts(transport: Transport) -> list[str]:
    """Walk the Printer MIB console and alert tables for readable states."""
    client = getattr(transport, "client", None)
    if client is None:
        return []
    texts: list[str] = []
    for oid in (PRT_CONSOLE_TEXT_OID, PRT_ALERT_DESC_OID):
        try:
            bindings = client.walk(oid, limit=32)
        except Exception:
            continue
        for binding in bindings:
            value = binding.value
            if isinstance(value, bytes):
                value = value.decode("latin-1", errors="replace")
            text = str(value).strip()
            if text and text not in texts:
                texts.append(text)
    return texts


def read_faults(
    driver: object,
    transport: Transport,
    *,
    brand: str,
    device: str,
    model: str,
    ignore_cartridges: bool = False,
) -> FaultReport:
    """Read the state of a printer and explain every code it reports.

    ``ignore_cartridges`` suppresses the faults that only concern a supply:
    a third-party cartridge the firmware reports as unknown is not a machine
    fault, and the operator asked the tool to stop treating it as one.
    """
    report = FaultReport(device=device, model=model, brand=brand)

    reader = getattr(driver, "read_status", None)
    if brand.lower() == "epson" and callable(reader):
        try:
            status = reader(transport)
        except Exception as exc:
            report.reason = str(exc)
        else:
            report.add(
                explain_epson(status, ignore_cartridges=ignore_cartridges),
                "EPSON-CTRL ST2",
            )
            report.status_fields["status"] = status.status_name
            if status.error_code is not None:
                report.status_fields["error"] = f"0x{status.error_code:02X}"
            if status.warning_codes:
                report.status_fields["warnings"] = ", ".join(
                    f"0x{code:02X}" for code in status.warning_codes
                )
            if status.serial:
                report.status_fields["serial"] = status.serial
            report.status_fields["ink_count"] = str(len(status.inks))

    for text in read_snmp_texts(transport):
        report.add(
            explain_pjl_text(
                "SNMP",
                text,
                source="SNMP Printer MIB",
                ignore_cartridges=ignore_cartridges,
                brand=brand,
            ),
            "SNMP Printer MIB",
        )
        report.status_fields.setdefault("snmp", text)

    if getattr(transport, "supports_pjl", True):
        code, display, raw = read_pjl_status(transport)
        if code or display:
            report.add(
                explain_pjl_text(
                    code,
                    display or raw,
                    source="PJL",
                    ignore_cartridges=ignore_cartridges,
                    brand=brand,
                ),
                "PJL",
            )
            if code:
                report.status_fields["pjl.code"] = code
            if display:
                report.status_fields["pjl.display"] = display

    if ignore_cartridges and report.faults:
        report.faults = [fault for fault in report.faults if not _is_cartridge_fault(fault)]

    if not report.faults and not report.status_fields and not report.reason:
        report.reason = "the printer did not report any status code"
    return report
