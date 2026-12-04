# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Maintenance guides: head cleaning, nozzle check, refills, jams...

Step-by-step explanations of the routine care a printer needs, written for
the operator and shipped as JSON next to the fault knowledge base, so they
can be reviewed and improved without touching the code. Each guide names
the animation the interface plays beside it; a step can name its own.

Nothing here talks to a printer: the guides explain what to do from the
printer's own panel or driver.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

__all__ = [
    "GUIDES_PATH",
    "PRINTER_TYPES",
    "Guide",
    "GuideStep",
    "guides",
    "guides_for",
    "printer_type",
]

GUIDES_PATH = (
    Path(__file__).resolve().parent.parent / "resources" / "knowledge" / "maintenance_guides.json"
)

PRINTER_TYPES = ("inkjet", "laser")

#: Brands that only make laser printers among those the project knows.
#: The others are taken as inkjet, the common case for this tool.
LASER_BRANDS = frozenset({"lexmark", "kyocera", "ricoh", "xerox", "konica", "konica minolta"})

Text = dict[str, str]


def _pick(text: Text | None, lang: str) -> str:
    if not text:
        return ""
    return text.get(lang) or text.get("en") or next(iter(text.values()), "")


@dataclass(frozen=True)
class GuideStep:
    title: Text
    text: Text
    #: Animation of this step; empty means the guide's own.
    animation: str = ""


@dataclass(frozen=True)
class Guide:
    id: str
    order: int
    types: tuple[str, ...]
    animation: str
    minutes: int
    difficulty: int
    title: Text
    summary: Text
    tools: tuple[Text, ...] = ()
    steps: tuple[GuideStep, ...] = ()
    warnings: tuple[Text, ...] = ()
    brands: dict[str, Text] = field(default_factory=dict)

    def t(self, part: Text | None, lang: str) -> str:
        """One text of the guide in ``lang`` (English, then any, as fallbacks)."""
        return _pick(part, lang)

    def step_animation(self, index: int) -> str:
        return self.steps[index].animation or self.animation

    def brand_tip(self, brand: str, lang: str) -> str:
        return _pick(self.brands.get(brand.strip().lower()), lang)

    def applies_to(self, kind: str | None) -> bool:
        return kind is None or kind in self.types


def _guide(key: str, data: dict[str, Any]) -> Guide:
    return Guide(
        id=key,
        order=int(data.get("order", 99)),
        types=tuple(data.get("types") or PRINTER_TYPES),
        animation=str(data.get("animation", "")),
        minutes=int(data.get("minutes", 0)),
        difficulty=max(1, min(3, int(data.get("difficulty", 1)))),
        title=data["title"],
        summary=data.get("summary", {}),
        tools=tuple(data.get("tools", ())),
        steps=tuple(
            GuideStep(step["title"], step["text"], str(step.get("animation", "")))
            for step in data.get("steps", ())
        ),
        warnings=tuple(data.get("warnings", ())),
        brands=dict(data.get("brands", {})),
    )


@cache
def guides(path: Path = GUIDES_PATH) -> tuple[Guide, ...]:
    """Every guide, in reading order."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return tuple(sorted((_guide(k, v) for k, v in raw.items()), key=lambda g: g.order))


def printer_type(brand: str) -> str:
    """``laser`` or ``inkjet``, guessed from the brand."""
    return "laser" if brand.strip().lower() in LASER_BRANDS else "inkjet"


def guides_for(kind: str | None = None) -> list[Guide]:
    """The guides for one type of printer, or all of them."""
    return [g for g in guides() if g.applies_to(kind)]
