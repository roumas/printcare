# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the level judgement.

A gauge is a judgement about the health of a part. The direction of
the scale matters: 10 % of a new cartridge is bad news, and 10 % of a
waste pad left is good news.
"""

from __future__ import annotations

import pytest

from prnreset.core.levels import LEVEL_CRITICAL, LEVEL_OK, LEVEL_UNKNOWN, LEVEL_WARN, judge_level
from prnreset.core.models import CounterKind, CounterSpec, LevelSense


def _counter(**kwargs) -> CounterSpec:
    base = {
        "id": "part",
        "label": {"en": "Part"},
        "kind": CounterKind.EEPROM,
        "offset": 280,
        "unit": "%",
    }
    base.update(kwargs)
    return CounterSpec(**base)


def test_a_remaining_level_is_good_when_it_is_high() -> None:
    counter = _counter(level=LevelSense.REMAINING)
    verdict = judge_level(counter, 80)
    assert verdict.state == LEVEL_OK
    assert verdict.percent == 80.0
    assert verdict.remaining


def test_a_remaining_level_is_worrying_when_it_is_low() -> None:
    counter = _counter(level=LevelSense.REMAINING)
    assert judge_level(counter, 20).state == LEVEL_WARN


def test_a_remaining_level_is_critical_when_it_is_almost_gone() -> None:
    counter = _counter(level=LevelSense.REMAINING)
    assert judge_level(counter, 5).state == LEVEL_CRITICAL


def test_a_consumed_level_is_good_when_it_is_low() -> None:
    counter = _counter(level=LevelSense.CONSUMED)
    verdict = judge_level(counter, 20)
    assert verdict.state == LEVEL_OK
    assert verdict.percent == 20.0
    assert not verdict.remaining


def test_a_consumed_level_is_worrying_when_it_is_high() -> None:
    counter = _counter(level=LevelSense.CONSUMED)
    assert judge_level(counter, 80).state == LEVEL_WARN


def test_a_consumed_level_is_critical_when_it_is_almost_used_up() -> None:
    counter = _counter(level=LevelSense.CONSUMED)
    assert judge_level(counter, 95).state == LEVEL_CRITICAL


def test_the_two_directions_are_opposites() -> None:
    # The same number, the opposite meaning.
    remaining = judge_level(_counter(level=LevelSense.REMAINING), 10)
    consumed = judge_level(_counter(level=LevelSense.CONSUMED), 10)
    assert remaining.state == LEVEL_CRITICAL
    assert consumed.state == LEVEL_OK


def test_a_life_percentage_is_read_as_remaining_by_default() -> None:
    counter = _counter(field="life_percent", unit=None)
    verdict = judge_level(counter, 10)
    assert verdict.percent == 10.0
    assert verdict.remaining
    assert verdict.state == LEVEL_CRITICAL


def test_a_raw_count_is_scaled_by_the_threshold() -> None:
    # 9500 pages on a pad that is due at 10000: 95 % of the way there.
    counter = _counter(unit=None, threshold=10000)
    verdict = judge_level(counter, 9500)
    assert verdict.percent == 95.0
    assert verdict.state == LEVEL_CRITICAL


def test_a_status_without_a_number_has_no_level() -> None:
    counter = _counter(field="status")
    verdict = judge_level(counter, "OK")
    assert verdict.state == LEVEL_UNKNOWN
    assert verdict.percent is None


def test_a_missing_value_has_no_level() -> None:
    counter = _counter()
    verdict = judge_level(counter, None)
    assert verdict.state == LEVEL_UNKNOWN


def test_a_counter_without_a_scale_has_no_level() -> None:
    counter = _counter(unit=None, threshold=None)
    verdict = judge_level(counter, 42)
    assert verdict.state == LEVEL_UNKNOWN


def test_the_level_is_kept_between_zero_and_a_hundred() -> None:
    counter = _counter(level=LevelSense.CONSUMED)
    assert judge_level(counter, 150).percent == 100.0
    assert judge_level(counter, -10).percent == 0.0


@pytest.mark.parametrize("value", [0, 1, 99, 100])
def test_every_percentage_gives_a_known_level(value: int) -> None:
    counter = _counter(level=LevelSense.REMAINING)
    assert judge_level(counter, value).known
