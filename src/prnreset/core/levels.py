# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Turning a counter reading into a level.

A counter is a number; a gauge is a judgement. This module holds the
judgement, apart from the drawing, so that it can be tested and so
that the interface and the command line agree.

The only subtlety is the direction of the scale. A toner cartridge at
10 % is a cartridge that is nearly empty — the bar must be red. A
waste pad at 10 % is a pad that is nearly unused — the bar must be
green. The manifest says which of the two a counter is, through
``CounterSpec.level``.
"""

from __future__ import annotations

from dataclasses import dataclass

from prnreset.core.models import CounterSpec, LevelSense

__all__ = ["LevelVerdict", "judge_level"]

#: The three states a level can be in.
LEVEL_OK = "ok"
LEVEL_WARN = "warn"
LEVEL_CRITICAL = "critical"
LEVEL_UNKNOWN = "unknown"


@dataclass(frozen=True)
class LevelVerdict:
    """What to draw, and why."""

    #: One of ``ok``, ``warn``, ``critical``, ``unknown``.
    state: str
    #: The level, from 0 to 100. ``None`` when it cannot be known.
    percent: float | None
    #: True when the value is the life left rather than the life used.
    remaining: bool
    #: A short explanation, for the tooltip.
    reason: str = ""

    @property
    def known(self) -> bool:
        return self.percent is not None


#: Below this, a remaining level is critical; above, it is fine.
_WARN_BELOW = 25.0
_CRITICAL_BELOW = 10.0

#: Above this, a consumed level is critical; below, it is fine.
_WARN_ABOVE = 75.0
_CRITICAL_ABOVE = 90.0


def judge_level(counter: CounterSpec, value: object) -> LevelVerdict:
    """Judge a counter reading.

    The verdict is about the *health* of the part, not about the number:
    the bar of a remaining level shrinks as the part wears out, and the
    bar of a consumed level grows.
    """
    if value is None or isinstance(value, str):
        # A part reported as « OK » has no level to draw.
        return LevelVerdict(state=LEVEL_UNKNOWN, percent=None, remaining=True)

    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return LevelVerdict(state=LEVEL_UNKNOWN, percent=None, remaining=True)

    scale = _scale_of(counter)
    if scale is None:
        return LevelVerdict(state=LEVEL_UNKNOWN, percent=None, remaining=True)

    percent = number / scale * 100.0
    percent = max(0.0, min(100.0, percent))

    if _sense_of(counter) is LevelSense.CONSUMED:
        if percent >= _CRITICAL_ABOVE:
            state = LEVEL_CRITICAL
        elif percent >= _WARN_ABOVE:
            state = LEVEL_WARN
        else:
            state = LEVEL_OK
        remaining = False
    else:
        if percent <= _CRITICAL_BELOW:
            state = LEVEL_CRITICAL
        elif percent <= _WARN_BELOW:
            state = LEVEL_WARN
        else:
            state = LEVEL_OK
        remaining = True

    return LevelVerdict(state=state, percent=round(percent, 1), remaining=remaining)


def _sense_of(counter: CounterSpec) -> LevelSense:
    """Which way the scale goes.

    The manifest says it when it matters; otherwise a life percentage
    is read as the life left, and anything else as the life used.
    """
    if counter.level is not None:
        return counter.level
    if counter.field == "life_percent":
        return LevelSense.REMAINING
    return LevelSense.CONSUMED


def _scale_of(counter: CounterSpec) -> float | None:
    """The value that means 100 % for this counter.

    A percentage is its own scale. A raw count is scaled by the
    threshold, which is the value at which the part is due for
    replacement: the bar then shows how close to the replacement it is.
    """
    if counter.unit == "%" or counter.field == "life_percent":
        return 100.0
    if counter.threshold:
        return float(counter.threshold)
    return None
