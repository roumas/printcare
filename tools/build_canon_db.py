#!/usr/bin/env python3
"""Regenerate ``src/prnreset/resources/db/canon.json``.

What the file holds
-------------------

Two things, both machine-readable:

``procedures``
    The **service-mode entry procedure** of each Canon family: the ordered
    physical actions, in French and in English, plus the warnings the
    manufacturer states (a wrong number of taps starts a mode that *looks*
    like service mode but does not answer service commands).

``models``
    The models the catalogue covers, the procedure that applies to them, and
    what the vendor protocol claims it supports for them (``method``,
    ``support``, and the firmware range ``min``/``max``).

Where the data comes from
-------------------------

The upstream ``CiRIP/ez-reset`` device catalogue carries the procedures as
HTML fragments in ``<help><msg>`` elements, one per Canon family, and the
protocol capabilities in the ``CANON-IPL`` block. The catalogue is licensed
under the AGPL-3.0, the licence of this project (see ``NOTICE.md``).

The upstream text is prose. This project needs **ordered, localized steps**,
so the procedures are transcribed here, by hand, into the table
``PROCEDURES``. The transcription is not trusted blindly: every procedure
declares the phrases that must still be found in the upstream English text
(``expect``). When the upstream catalogue changes a procedure, the build
fails and the transcription is revisited. That is the same discipline the
Epson import follows: the machine data is imported, and the human layer is
checked against it.

Usage
-----

::

    python tools/build_canon_db.py --source path/to/devices.xml
    python tools/build_canon_db.py --verify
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
DEFAULT_OUTPUT = REPO_ROOT / "src" / "prnreset" / "resources" / "db" / "canon.json"

#: Provenance recorded in the generated file.
PROVENANCE = {
    "catalogue": {
        "project": "CiRIP/ez-reset",
        "url": "https://github.com/CiRIP/ez-reset",
        "license": "AGPL-3.0",
        "file": "src/ez_reset/devices.xml",
        "role": "per-family service-mode procedure and vendor protocol capabilities",
    },
    "field_guide": {
        "project": "Jesssullivan/canon-megatank-reset",
        "url": "https://github.com/Jesssullivan/canon-megatank-reset",
        "license": "Zlib (code) / CC-BY-4.0 (documentation)",
        "file": "docs/research/canon-service-mode-field-guide.md",
        "role": "service-mode entry, USB re-enumeration signal and commit behaviour",
    },
}

#: Matches a Cyrillic character, used to tell the Russian variant of a
#: procedure from the English one.
_CYRILLIC = re.compile(r"[\u0400-\u04FF]")

#: Matches the ``<UL>`` blocks of the upstream help fragments.
_LIST_OPEN = re.compile(r"<UL>", re.IGNORECASE)
_LIST_CLOSE = re.compile(r"</UL>", re.IGNORECASE)
_ITEM = re.compile(r"<LI>(.*?)</LI>", re.IGNORECASE | re.DOTALL)


# --------------------------------------------------------------------------
# The transcribed procedures
# --------------------------------------------------------------------------
#
# Each entry holds the ordered steps, the warnings, and the phrases that must
# still be present in the upstream English text.


PROCEDURES: dict[str, dict[str, Any]] = {
    "CANON-ST5": {
        "slug": "canon-st5",
        "taps": 5,
        "hold": "resume/cancel",
        "tap": "resume/cancel",
        "expect": [
            'Press and hold "resume/cancel" button',
            'Press ON button while holding "resume/cancel" button',
            'press "resume/cancel" button 5 times',
            "Release ON button",
        ],
        "steps": [
            {
                "fr": "Pour exécuter une fonction de service, l'imprimante doit "
                "démarrer en mode service.",
                "en": "To execute any service function, the printer must start in service mode.",
            },
            {
                "fr": "Le câble d'alimentation doit être branché et l'imprimante éteinte.",
                "en": "The power cord must be connected and the printer powered off.",
            },
            {
                "fr": "Appuyez sur le bouton « reprise/annulation » (triangle dans "
                "un cercle) et maintenez-le enfoncé.",
                "en": "Press and hold the « resume/cancel » button (triangle in a circle).",
            },
            {
                "fr": "Sans relâcher, appuyez sur le bouton « Marche » : vous "
                "maintenez maintenant les deux boutons.",
                "en": "Without releasing it, press the « ON » button: you are now holding both.",
            },
            {
                "fr": "Tout en maintenant « Marche », appuyez 5 fois sur « reprise/annulation ».",
                "en": "While holding « ON », press « resume/cancel » 5 times.",
            },
            {
                "fr": "À chaque appui, les voyants d'erreur et de marche "
                "s'allument alternativement.",
                "en": "Each time you press « resume/cancel », the error and power "
                "LEDs light alternately.",
            },
            {
                "fr": "Relâchez le bouton « Marche ».",
                "en": "Release the « ON » button.",
            },
        ],
        "warnings": [
            {
                "fr": "Le bouton « reprise/annulation » doit être pressé EXACTEMENT 5 fois.",
                "en": "The « resume/cancel » button must be pressed EXACTLY 5 times.",
            },
            {
                "fr": "L'imprimante peut démarrer dans un mode différent, "
                "indistinguable du mode service, si une autre combinaison est "
                "utilisée : les fonctions de service ne fonctionneront alors pas.",
                "en": "The printer may start in a different mode, "
                "indistinguishable from service mode, when another combination "
                "is used: service functions will then not work.",
            },
        ],
    },
    "CANON-SY5": {
        "slug": "canon-sy5",
        "taps": 5,
        "hold": "ON",
        "tap": "resume/cancel",
        "expect": [
            "Press and hold ON button, wait until QR indicator is ON",
            'press "resume/cancel" button 5 times',
            "Release ON button",
        ],
        "steps": [
            {
                "fr": "Pour exécuter une fonction de service, l'imprimante doit "
                "démarrer en mode service.",
                "en": "To execute any service function, the printer must start in service mode.",
            },
            {
                "fr": "Le câble d'alimentation doit être branché et l'imprimante éteinte.",
                "en": "The power cord must be connected and the printer powered off.",
            },
            {
                "fr": "Appuyez sur le bouton « Marche » et maintenez-le enfoncé "
                "jusqu'à ce que le voyant QR s'allume.",
                "en": "Press and hold the « ON » button until the QR indicator lights up.",
            },
            {
                "fr": "Tout en maintenant « Marche », appuyez 5 fois sur « reprise/annulation ».",
                "en": "While holding « ON », press « resume/cancel » 5 times.",
            },
            {
                "fr": "À chaque appui, le voyant QR s'allume et s'éteint alternativement.",
                "en": "Each time you press « resume/cancel », the QR indicator "
                "turns on and off alternately.",
            },
            {
                "fr": "Relâchez le bouton « Marche ».",
                "en": "Release the « ON » button.",
            },
        ],
        "warnings": [],
    },
    "CANON-SE5": {
        "slug": "canon-se5",
        "taps": 5,
        "hold": "resume/cancel",
        "tap": "resume/cancel",
        "expect": [
            'Press and hold "resume/cancel" button',
            'press "resume/cancel" button 5 times',
            "If at the end error LED is still ON",
            "replace eeprom chip",
        ],
        "steps": [
            {
                "fr": "Pour exécuter une fonction de service, l'imprimante doit "
                "démarrer en mode service.",
                "en": "To execute any service function, the printer must start in service mode.",
            },
            {
                "fr": "Le câble d'alimentation doit être branché et l'imprimante éteinte.",
                "en": "The power cord must be connected and the printer powered off.",
            },
            {
                "fr": "Appuyez sur le bouton « reprise/annulation » (triangle dans "
                "un cercle) et maintenez-le enfoncé.",
                "en": "Press and hold the « resume/cancel » button (triangle in a circle).",
            },
            {
                "fr": "Sans relâcher, appuyez sur le bouton « Marche » : vous "
                "maintenez maintenant les deux boutons.",
                "en": "Without releasing it, press the « ON » button: you are now holding both.",
            },
            {
                "fr": "Tout en maintenant « Marche », appuyez 5 fois sur « reprise/annulation ».",
                "en": "While holding « ON », press « resume/cancel » 5 times.",
            },
            {
                "fr": "À chaque appui, les voyants d'erreur et de marche "
                "s'allument alternativement.",
                "en": "Each time you press « resume/cancel », the error and power "
                "LEDs light alternately.",
            },
            {
                "fr": "Relâchez le bouton « Marche ».",
                "en": "Release the « ON » button.",
            },
        ],
        "warnings": [
            {
                "fr": "Le bouton « reprise/annulation » doit être pressé EXACTEMENT 5 fois.",
                "en": "The « resume/cancel » button must be pressed EXACTLY 5 times.",
            },
            {
                "fr": "L'imprimante peut démarrer dans un mode différent, "
                "indistinguable du mode service, si une autre combinaison est "
                "utilisée : les fonctions de service ne fonctionneront alors pas.",
                "en": "The printer may start in a different mode, "
                "indistinguishable from service mode, when another combination "
                "is used: service functions will then not work.",
            },
            {
                "fr": "Si, à la fin, le voyant d'erreur reste allumé sans "
                "clignoter et que le voyant de marche est éteint, le mode "
                "service a été bloqué.",
                "en": "If, at the end, the error LED is still on (not blinking) "
                "and the power LED is off, service mode was blocked.",
            },
            {
                "fr": "La seule solution connue dans ce cas est le remplacement de la puce EEPROM.",
                "en": "The only known solution in this case is to replace the EEPROM chip.",
            },
        ],
    },
    "CANON-SC5": {
        "slug": "canon-sc5",
        "taps": 5,
        "hold": "resume/cancel (écran)",
        "tap": "resume/cancel (écran)",
        "expect": [
            'Press and hold LCD area where "resume/cancel" button normally appears',
            "wait until LCD is ON",
            'tap "resume/cancel" 5 times',
            "wait until power LED will stop blinking",
        ],
        "steps": [
            {
                "fr": "Pour exécuter une fonction de service, l'imprimante doit "
                "démarrer en mode service.",
                "en": "To execute any service function, the printer must start in service mode.",
            },
            {
                "fr": "Le câble d'alimentation doit être branché et l'imprimante éteinte.",
                "en": "The power cord must be connected and the printer powered off.",
            },
            {
                "fr": "Appuyez sur la zone de l'écran LCD où se trouve "
                "normalement le bouton « reprise/annulation » (triangle dans un "
                "cercle, en haut à droite) et maintenez-la enfoncée.",
                "en": "Press and hold the LCD area where the « resume/cancel » "
                "button normally appears (triangle in a circle, upper right).",
            },
            {
                "fr": "Sans relâcher, appuyez sur « Marche » et attendez que l'écran LCD s'allume.",
                "en": "Without releasing it, press « ON » and wait until the LCD is on.",
            },
            {
                "fr": "Tout en maintenant « Marche », appuyez 5 fois sur la zone "
                "« reprise/annulation ».",
                "en": "While holding « ON », tap the « resume/cancel » area 5 times.",
            },
            {
                "fr": "À chaque appui, le voyant de marche s'allume et s'éteint "
                "alternativement ; il doit être éteint à la fin.",
                "en": "Each time you tap « resume/cancel », the power LED turns "
                "on and off alternately; it must be off at the end.",
            },
            {
                "fr": "Si l'état du voyant ne change pas pendant un appui, "
                "l'imprimante n'a pas enregistré l'appui : il ne compte pas.",
                "en": "If the LED state does not change while you tap the "
                "« resume/cancel » area, the printer did not register the tap "
                "and it does not count.",
            },
            {
                "fr": "Relâchez « Marche » et attendez que le voyant de marche "
                "cesse de clignoter ; il doit être allumé à la fin.",
                "en": "Release « ON » and wait until the power LED stops "
                "blinking; it must be on at the end.",
            },
        ],
        "warnings": [],
    },
    "CANON-SH5": {
        "slug": "canon-sh5",
        "taps": 5,
        "hold": "copy (écran)",
        "tap": "stop/cancel (écran)",
        "expect": [
            'Press and hold LCD area where "copy" button normally appears',
            'tap "stop/cancel" area 5 times',
            "LCD screen will turn off",
        ],
        "steps": [
            {
                "fr": "Pour exécuter une fonction de service, l'imprimante doit "
                "démarrer en mode service.",
                "en": "To execute any service function, the printer must start in service mode.",
            },
            {
                "fr": "Le câble d'alimentation doit être branché et l'imprimante éteinte.",
                "en": "The power cord must be connected and the printer powered off.",
            },
            {
                "fr": "Appuyez sur la zone de l'écran LCD où se trouve "
                "normalement le bouton « copie » (tiers gauche de l'écran) et "
                "maintenez-la enfoncée.",
                "en": "Press and hold the LCD area where the « copy » button "
                "normally appears (left third of the screen).",
            },
            {
                "fr": "Sans relâcher, appuyez sur « Marche » et attendez que "
                "l'écran LCD s'allume, puis relâchez « copie ».",
                "en": "Without releasing it, press « ON » and wait until the LCD "
                "is on, then release « copy ».",
            },
            {
                "fr": "Tout en maintenant « Marche », appuyez 5 fois sur la zone "
                "« stop/annulation » (triangle dans un cercle, en haut à droite).",
                "en": "While holding « ON », tap the « stop/cancel » area 5 times "
                "(triangle in a circle, upper right).",
            },
            {
                "fr": "À chaque appui, le voyant de marche s'allume et s'éteint "
                "alternativement ; il doit être éteint à la fin.",
                "en": "Each time you tap « stop/cancel », the power LED turns "
                "on and off alternately; it must be off at the end.",
            },
            {
                "fr": "Relâchez « Marche » : si tout s'est bien passé, l'écran LCD s'éteint.",
                "en": "Release « ON »: if everything was done right, the LCD screen turns off.",
            },
        ],
        "warnings": [],
    },
    "CANON-SR5": {
        "slug": "canon-sr5",
        "taps": 5,
        "hold": "ON",
        "tap": "resume/cancel",
        "expect": [
            "Press and hold ON button",
            'press "resume/cancel" (triangle in the circle) button 5 times',
            "If at the end error LED is still ON",
            "replace eeprom chip",
        ],
        "steps": [
            {
                "fr": "Pour exécuter une fonction de service, l'imprimante doit "
                "démarrer en mode service.",
                "en": "To execute any service function, the printer must start in service mode.",
            },
            {
                "fr": "Le câble d'alimentation doit être branché et l'imprimante éteinte.",
                "en": "The power cord must be connected and the printer powered off.",
            },
            {
                "fr": "Appuyez sur le bouton « Marche » et maintenez-le enfoncé.",
                "en": "Press and hold the « ON » button.",
            },
            {
                "fr": "Tout en maintenant « Marche », appuyez 5 fois sur "
                "« reprise/annulation » (triangle dans un cercle).",
                "en": "While holding « ON », press « resume/cancel » (triangle in "
                "a circle) 5 times.",
            },
            {
                "fr": "À chaque appui, les voyants d'erreur et de marche "
                "s'allument alternativement.",
                "en": "Each time you press « resume/cancel », the error and power "
                "LEDs light alternately.",
            },
            {
                "fr": "Relâchez le bouton « Marche ».",
                "en": "Release the « ON » button.",
            },
        ],
        "warnings": [
            {
                "fr": "Le bouton « reprise/annulation » doit être pressé EXACTEMENT 5 fois.",
                "en": "The « resume/cancel » button must be pressed EXACTLY 5 times.",
            },
            {
                "fr": "L'imprimante peut démarrer dans un mode différent, "
                "indistinguable du mode service, si une autre combinaison est "
                "utilisée : les fonctions de service ne fonctionneront alors pas.",
                "en": "The printer may start in a different mode, "
                "indistinguishable from service mode, when another combination "
                "is used: service functions will then not work.",
            },
            {
                "fr": "Si, à la fin, le voyant d'erreur reste allumé sans "
                "clignoter et que le voyant de marche est éteint, le mode "
                "service a été bloqué.",
                "en": "If, at the end, the error LED is still on (not blinking) "
                "and the power LED is off, service mode was blocked.",
            },
            {
                "fr": "La seule solution connue dans ce cas est le remplacement de la puce EEPROM.",
                "en": "The only known solution in this case is to replace the EEPROM chip.",
            },
        ],
    },
    "CANON-SR6": {
        "slug": "canon-sr6",
        "taps": 6,
        "hold": "ON",
        "tap": "resume/cancel",
        "expect": [
            "Press and hold ON button",
            "button 6 times",
            "EXACTLY 6 times",
        ],
        "steps": [
            {
                "fr": "Pour exécuter une fonction de service, l'imprimante doit "
                "démarrer en mode service.",
                "en": "To execute any service function, the printer must start in service mode.",
            },
            {
                "fr": "Le câble d'alimentation doit être branché et l'imprimante éteinte.",
                "en": "The power cord must be connected and the printer powered off.",
            },
            {
                "fr": "Appuyez sur le bouton « Marche » et maintenez-le enfoncé.",
                "en": "Press and hold the « ON » button.",
            },
            {
                "fr": "Tout en maintenant « Marche », appuyez 6 fois sur "
                "« reprise/annulation » (triangle dans un cercle).",
                "en": "While holding « ON », press « resume/cancel » (triangle in "
                "a circle) 6 times.",
            },
            {
                "fr": "À chaque appui, les voyants d'erreur et de marche "
                "s'allument alternativement.",
                "en": "Each time you press « resume/cancel », the error and power "
                "LEDs light alternately.",
            },
            {
                "fr": "Relâchez le bouton « Marche ».",
                "en": "Release the « ON » button.",
            },
        ],
        "warnings": [
            {
                "fr": "Le bouton « reprise/annulation » doit être pressé EXACTEMENT 6 fois.",
                "en": "The « resume/cancel » button must be pressed EXACTLY 6 times.",
            },
            {
                "fr": "L'imprimante peut démarrer dans un mode différent, "
                "indistinguable du mode service, si une autre combinaison est "
                "utilisée : les fonctions de service ne fonctionneront alors pas.",
                "en": "The printer may start in a different mode, "
                "indistinguishable from service mode, when another combination "
                "is used: service functions will then not work.",
            },
            {
                "fr": "Si, à la fin, le voyant d'erreur reste allumé sans "
                "clignoter et que le voyant de marche est éteint, le mode "
                "service a été bloqué.",
                "en": "If, at the end, the error LED is still on (not blinking) "
                "and the power LED is off, service mode was blocked.",
            },
            {
                "fr": "La seule solution connue dans ce cas est le remplacement de la puce EEPROM.",
                "en": "The only known solution in this case is to replace the EEPROM chip.",
            },
        ],
    },
}


#: Models that belong to a series but are not named after it.
#:
#: The upstream catalogue only knows series. The mapping below is limited to
#: what the upstream documentation states: the ``canon-megatank-reset``
#: project validated its procedure on a PIXMA **G6020**, which belongs to
#: the **G6000 series** (the catalogue has no ``G6020`` row at all). Every
#: other model-to-series mapping has to be established the same way, from a
#: source, before it is added here.
MODEL_ALIASES: dict[str, tuple[str, ...]] = {
    "G6000 series": ("G6020",),
}


# --------------------------------------------------------------------------
# XML helpers
# --------------------------------------------------------------------------


def _strip_tags(text: str) -> str:
    """Turn an HTML fragment into plain text.

    The upstream fragments are HTML escaped inside the XML, so the XML parser
    has already turned ``<UL>`` into ``<UL>``; the tags are still
    there and have to be removed here. The entities have already been
    decoded by the parser as well.
    """
    without_tags = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", without_tags).strip()


def _list_blocks(raw: str) -> list[str]:
    """Split a help fragment into its ``<UL>`` blocks.

    The upstream catalogue is not always well-formed: several families
    (``CANON-SY5``, ``CANON-SC5``, ``CANON-SH5``) never close their list.
    The blocks are therefore cut on the opening tag and truncated on the
    closing one **when it is there**.
    """
    blocks: list[str] = []
    for part in _LIST_OPEN.split(raw)[1:]:
        close = _LIST_CLOSE.search(part)
        blocks.append(part[: close.start()] if close else part)
    return blocks


def extract_lists(element: ET.Element | None) -> dict[str, list[str]]:
    """Extract the ``<UL>`` blocks of a help element, by language.

    The upstream catalogue stores the procedure as HTML fragments. Some
    families carry the Russian and the English version in two separate
    ``<msg>`` elements, others in two ``<UL>`` blocks of the same element.
    The language is therefore told apart by the presence of Cyrillic
    characters, not by an attribute.
    """
    lists: dict[str, list[str]] = {"en": [], "ru": []}
    if element is None:
        return lists

    raw = "".join(element.itertext())
    for block in _list_blocks(raw):
        items = [_strip_tags(item) for item in _ITEM.findall(block)]
        items = [item for item in items if item]
        if not items:
            continue
        language = "ru" if _CYRILLIC.search(" ".join(items)) else "en"
        lists[language].extend(items)
    return lists


def _firmware_version(text: str | None) -> int | None:
    """Parse a firmware version of the catalogue.

    The versions are **four-digit hexadecimal numbers**, written sometimes
    with the ``0x`` prefix (``0x00``) and sometimes without (``2030``).
    The ``<information>`` table settles the ambiguity: it spells the same
    ranges out (``0000 - 9000``, ``1020 - 9000``).
    """
    if text is None:
        return None
    text = text.strip()
    if not text:
        return None
    try:
        return int(text, 16)
    except ValueError:
        return None


def extract_ipl_capabilities(root: ET.Element) -> dict[str, dict[str, Any]]:
    """Read the per-model capabilities of the ``CANON-IPL`` block.

    The block lists, for every model, the firmware range it applies to, the
    cipher *method* and the list of operations the vendor tool advertises.
    A model may have several rows: the row whose range covers the firmware
    of the printer is the one that applies.
    """
    capabilities: dict[str, dict[str, Any]] = {}
    block = root.find(".//CANON-IPL/printers")
    if block is None:
        return capabilities

    for row in block:
        # Each row is a ``<model>`` or a ``<device>`` element whose text is
        # the name of the series.
        name = (row.text or "").strip()
        if not name:
            name = (row.findtext("model") or row.findtext("device") or "").strip()
        if not name:
            continue
        support = (row.findtext("support") or "").strip()
        entry = {
            "method": _int_or_none(row.findtext("method")),
            "min": _firmware_version(row.findtext("min")),
            "max": _firmware_version(row.findtext("max")),
            "support": [part for part in support.split(";") if part],
        }
        existing = capabilities.get(name)
        if existing is None:
            existing = dict(entry)
            existing["rows"] = [dict(entry)]
            capabilities[name] = existing
            continue
        # A model with several rows: keep the widest range, and merge the
        # advertised operations. The rows themselves are kept, because the
        # method that applies depends on the firmware of the printer.
        existing["min"] = min(
            value for value in (existing["min"], entry["min"]) if value is not None
        )
        existing["max"] = max(
            value for value in (existing["max"], entry["max"]) if value is not None
        )
        for operation in entry["support"]:
            if operation not in existing["support"]:
                existing["support"].append(operation)
        existing["rows"].append(dict(entry))
    return capabilities


def extract_functions(root: ET.Element) -> dict[str, dict[str, Any]]:
    """Read the operation table of the ``CANON-IPL`` block.

    Every absorber operation is a *selector* followed by a *clear*: the
    selector addresses the row of the absorber, the clear resets it. The
    label is what the ``support`` list of a model refers to.
    """
    functions: dict[str, dict[str, Any]] = {}
    block = root.find(".//CANON-IPL/functions")
    if block is None:
        return functions

    for group in block:
        rows = group.findall("row")
        for row in rows:
            label = (row.findtext("label") or "").strip()
            commands = [
                (command.text or "").strip() for command in row.findall("./commands/command")
            ]
            if not label or not commands:
                continue
            key = f"{group.tag}:{label}"
            entry = {
                "selector": commands[0],
                "clear": commands[1] if len(commands) > 1 else "",
            }
            functions[key] = entry
            if len(rows) == 1:
                # The ``support`` list of a model names the group alone
                # (``query``), while the function table names the row
                # (``query:normal``). Both keys have to resolve.
                functions[group.tag] = entry
    return functions


def _int_or_none(text: str | None) -> int | None:
    if text is None:
        return None
    text = text.strip()
    if not text:
        return None
    try:
        return int(text, 0)
    except ValueError:
        return None


def extract_commands(root: ET.Element) -> dict[str, str]:
    """Read the command prefixes of the ``CANON-IPL`` block.

    The block gives, for each command of the maintenance protocol, its
    direction and its prefix. The prefix is the frame as the vendor tool
    builds it: ``[cmd][arg_hi][arg_lo][…]``. The ``0x0000000`` word of the
    catalogue is a single zero byte on the wire, so the prefixes come out
    as the real on-wire headers.
    """
    commands: dict[str, str] = {}
    block = root.find(".//CANON-IPL/commands")
    if block is None:
        return commands

    for command in block:
        prefix = (command.findtext("prefix") or "").strip()
        if not prefix:
            continue
        action = (command.findtext("action") or "").strip()
        commands[command.tag] = prefix
        if action:
            commands[f"{command.tag}:action"] = action
    return commands


def extract_methods(root: ET.Element) -> dict[str, dict[str, Any]]:
    """Read the cipher tables of the ``CANON-IPL`` block.

    The block carries one ``<method>`` per cipher family. A method holds
    the keyword selector (``codes``/``index``/``value``), the command
    transform (five index arrays, seven code arrays and the shift
    programs) and, for the functor-3 method, the table of the function
    blocks.

    The ``<printers>`` rows name the method that applies to a series, and
    a series may have several methods, each covering a firmware range.
    """
    methods: dict[str, dict[str, Any]] = {}

    resolution = root.find(".//CANON-IPL/resolution")
    default_keyword_value = ""
    if resolution is not None:
        for method in resolution.findall("method"):
            value = (method.findtext("./keyword/value") or "").strip()
            if value:
                default_keyword_value = value
                break

    encoders = root.find(".//CANON-IPL/encoders")
    if encoders is None:
        return methods

    for method in encoders.findall("method"):
        handler = (method.findtext("handler") or "").strip()
        if not handler:
            continue
        functor = (method.findtext("functor") or "").strip()
        number = _int_or_none(handler)
        if number is None:
            continue

        keyword = method.find("keyword")
        command = method.find("command")

        entry: dict[str, Any] = {
            "handler": _int_or_none(handler),
            "functor": _int_or_none(functor),
            "keyword": {
                "codes": ((keyword.findtext("codes") if keyword is not None else "") or "").strip(),
                "index": ((keyword.findtext("index") if keyword is not None else "") or "").strip(),
                "value": default_keyword_value,
            },
        }

        if command is not None:
            entry["command"] = {
                "index": [(array.text or "").strip() for array in command.findall("./index/array")],
                "codes": [(array.text or "").strip() for array in command.findall("./codes/array")],
                "shift": [
                    [
                        [
                            {
                                "sign": (action.findtext("sign") or "").strip(),
                                "data": _int_or_none(action.findtext("data")) or 0,
                            }
                            for action in value.findall("action")
                        ]
                        for value in array.findall("value")
                    ]
                    for array in command.findall("./shift/array")
                ],
            }

        blocks: dict[str, dict[str, Any]] = {}
        functions = method.find("functions")
        if functions is not None:
            for function in functions.findall("function"):
                code = (function.findtext("code") or "").strip()
                if not code:
                    continue
                special = (function.findtext("special") or "").strip()
                indexes = (function.findtext("indexes") or "").strip()
                blocks[code] = {
                    "special": special,
                    "indexes": [token for token in indexes.split() if token],
                }
        if blocks:
            entry["functor_functions"] = blocks

        # The ``<printers>`` rows name the method by its number, so the
        # database is keyed by that number.
        methods[str(number)] = entry

    return methods


# --------------------------------------------------------------------------
# Conversion
# --------------------------------------------------------------------------


def convert(root: ET.Element) -> tuple[dict[str, Any], list[str]]:
    """Convert the catalogue into the runtime database format."""
    specs = {element.tag: element for element in root.find("devices")}

    procedures: dict[str, Any] = {}
    warnings: list[str] = []

    for tag, procedure in PROCEDURES.items():
        element = specs.get(tag)
        if element is None:
            warnings.append(f"{tag}: the catalogue does not define this specification")
            continue

        lists = extract_lists(element.find("help"))
        english = lists["en"]
        if not english:
            warnings.append(f"{tag}: no English procedure found in the catalogue")
            continue

        joined = " ".join(english)
        for phrase in procedure["expect"]:
            if phrase not in joined:
                raise ValueError(
                    f"{tag}: the upstream procedure no longer contains the phrase "
                    f"{phrase!r}. The transcription in this tool must be "
                    "reviewed before the database is regenerated."
                )

        procedures[procedure["slug"]] = {
            "family": tag,
            "taps": procedure["taps"],
            "hold": procedure["hold"],
            "tap": procedure["tap"],
            "steps": procedure["steps"],
            "warnings": procedure["warnings"],
            "source_text_en": english,
            "source_text_ru": lists["ru"],
        }

    capabilities = extract_ipl_capabilities(root)
    functions = extract_functions(root)
    methods = extract_methods(root)
    commands = extract_commands(root)

    models: dict[str, Any] = {}
    for printer in root.findall(".//printer"):
        if printer.get("brand") != "canon":
            continue
        name = (printer.get("model") or "").strip()
        if not name:
            continue
        spec_names = [part for part in (printer.get("specs") or "").split(",") if part]
        procedure = None
        for spec_name in spec_names:
            candidate = PROCEDURES.get(spec_name)
            if candidate is not None and candidate["slug"] in procedures:
                procedure = candidate["slug"]
                break
        if procedure is None:
            # The "unrecognised device" entry of the catalogue, and the
            # protocol-only block: there is no physical procedure to import.
            continue

        entry: dict[str, Any] = {
            "procedure": procedure,
            "display_name": (printer.get("title") or name).strip(),
            "source": "ez-reset",
        }
        capability = capabilities.get(name)
        if capability is not None:
            entry.update(capability)
        aliases = MODEL_ALIASES.get(name)
        if aliases:
            entry["aliases"] = list(aliases)
        models[name] = entry

    document = {
        "_meta": {
            "name": "Canon service-mode procedures (ez-reset catalogue)",
            "license": "AGPL-3.0-only",
            "description": (
                "Per-family service-mode entry procedure for Canon printers, the "
                "vendor protocol capabilities the catalogue advertises for each "
                "model, and the cipher tables of the vendor maintenance protocol."
            ),
            "provenance": PROVENANCE,
        },
        "procedures": procedures,
        "functions": functions,
        "methods": methods,
        "commands": commands,
        "models": models,
    }
    return document, warnings


def render(document: dict[str, Any]) -> str:
    """Render the database, one model per line, like the Epson ones."""
    meta = json.dumps(document["_meta"], indent=1, ensure_ascii=False, sort_keys=True)
    meta = "\n".join(" " + line if line else line for line in meta.splitlines())

    lines = ["{", f' "_meta": {meta},', ' "procedures": {']
    procedures = document["procedures"]
    for index, slug in enumerate(sorted(procedures)):
        entry = json.dumps(
            procedures[slug], ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        comma = "," if index < len(procedures) - 1 else ""
        lines.append(f"  {json.dumps(slug)}: {entry}{comma}")
    lines.append(" },")
    lines.append(' "functions": {')
    functions = document["functions"]
    for index, label in enumerate(sorted(functions)):
        entry = json.dumps(
            functions[label], ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        comma = "," if index < len(functions) - 1 else ""
        lines.append(f"  {json.dumps(label)}: {entry}{comma}")
    lines.append(" },")
    lines.append(' "methods": {')
    methods = document["methods"]
    for index, handler in enumerate(sorted(methods)):
        entry = json.dumps(
            methods[handler], ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        comma = "," if index < len(methods) - 1 else ""
        lines.append(f"  {json.dumps(handler)}: {entry}{comma}")
    lines.append(" },")
    lines.append(' "commands": {')
    commands = document["commands"]
    for index, name in enumerate(sorted(commands)):
        entry = json.dumps(commands[name], ensure_ascii=False)
        comma = "," if index < len(commands) - 1 else ""
        lines.append(f"  {json.dumps(name)}: {entry}{comma}")
    lines.append(" },")
    lines.append(' "models": {')
    models = document["models"]
    names = sorted(models)
    for index, name in enumerate(names):
        entry = json.dumps(models[name], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        comma = "," if index < len(names) - 1 else ""
        lines.append(f"  {json.dumps(name, ensure_ascii=False)}: {entry}{comma}")
    lines.append(" }")
    lines.append("}")
    return "\n".join(lines) + "\n"


LICENSE_HEADER = """\
# SPDX-License-Identifier: AGPL-3.0-only
#
# Canon service-mode procedures imported from the CiRIP/ez-reset catalogue.
#
# This file is a derived work. The per-family service-mode procedures and the
# vendor protocol capabilities originate from:
#
#   - CiRIP/ez-reset  (AGPL-3.0)  src/ez_reset/devices.xml
#
# The service-mode entry, the USB re-enumeration signal and the commit
# behaviour are documented by Jesssullivan/canon-megatank-reset
# (Zlib for the code, CC-BY-4.0 for the documentation).
#
# The catalogue is redistributed under AGPL-3.0-only, the licence of this
# project. See NOTICE.md.
"""


# --------------------------------------------------------------------------
# Verification
# --------------------------------------------------------------------------


def verify(path: Path) -> int:
    """Report what the generated database holds."""
    sys.path.insert(0, str(REPO_ROOT / "src"))
    from prnreset.core.canon_db import database

    db = database()
    print(f"database: {path.name}")
    print(f"  models    : {len(db)}")
    print(f"  procedures: {len(db.procedures)}")
    print()
    for slug in sorted(db.procedures):
        procedure = db.procedures[slug]
        users = [name for name in db.names if db.get(name).procedure == slug]
        print(
            f"  {slug:12} taps={procedure.taps}  "
            f"steps={len(procedure.steps)}  warnings={len(procedure.warnings)}  "
            f"models={len(users)}"
        )
    print()
    without_capability = [name for name in db.names if db.get(name).method is None]
    print(f"  models without a protocol capability row: {len(without_capability)}")
    for name in without_capability:
        print(f"    - {name}")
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
        "--verify",
        action="store_true",
        help="report what the generated database holds",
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
        return verify(args.output)

    if args.source is None:
        parser.error("--source is required to generate the database")

    root = ET.parse(args.source).getroot()
    document, warnings = convert(root)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(document), encoding="utf-8")
    print(
        f"wrote {args.output} "
        f"({len(document['models'])} models, {len(document['procedures'])} procedures)"
    )
    for warning in warnings:
        print(f"warning: {warning}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
