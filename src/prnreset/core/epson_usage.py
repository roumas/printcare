# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Curated usage counters for Epson models.

The merged maintenance database describes the waste counters only: it has
no statistics section. The upstream ``epson_print_conf`` catalogue does
declare a ``stats`` block for several models, but the merged artefact this
project ships does not carry it.

This module fills that gap for the models whose statistics have been
verified against real hardware. It is deliberately small and explicit:
adding a model here means that its usage addresses have been read and
checked, not guessed from a neighbouring profile.

XP-700 family
-------------
The counters below were read on an XP-700 and are assembled as a big-endian
integer in the order the addresses are listed (the waste counters use the
opposite order, which is why they are decoded by another class):

======================  ============  ==================================
Counter                 Addresses     Meaning
======================  ============  ==================================
``print_passes``        99,98,97,96   Total print passes
``cdr``                 255,254       Total CD-R prints
``cleaning``            245           Timer cleaning counter
``scans``               453,452,451,450  Flatbed scans
``adf_scans``           457,456,455,454  ADF scans
``power_cleaning``      148           Power cleaning counter
======================  ============  ==================================

The page counter is **not** declared: the candidate addresses on the
XP-700 produce implausible values, so it is reported as unavailable rather
than invented.
"""

from __future__ import annotations

from dataclasses import dataclass

from prnreset.core.epson_db import EpsonUsageProfile, normalize_model_name

__all__ = ["USAGE_SPECS", "UsageReading", "usage_for"]


@dataclass(frozen=True)
class UsageReading:
    """One decoded usage counter."""

    counter_id: str
    value: int
    unit: str | None = None


def _specs(*entries: tuple[str, tuple[int, ...]]) -> tuple[EpsonUsageProfile, ...]:
    return tuple(
        EpsonUsageProfile(id=counter_id, addresses=addresses) for counter_id, addresses in entries
    )


#: Usage counters verified on real hardware, keyed by canonical model name.
USAGE_SPECS: dict[str, tuple[EpsonUsageProfile, ...]] = {
    "XP-700": _specs(
        ("print_passes", (99, 98, 97, 96)),
        ("cdr", (255, 254)),
        ("cleaning", (245,)),
        ("scans", (453, 452, 451, 450)),
        ("adf_scans", (457, 456, 455, 454)),
        ("power_cleaning", (148,)),
    ),
    "XP-701": _specs(
        ("print_passes", (99, 98, 97, 96)),
        ("cdr", (255, 254)),
        ("cleaning", (245,)),
        ("scans", (453, 452, 451, 450)),
        ("adf_scans", (457, 456, 455, 454)),
        ("power_cleaning", (148,)),
    ),
    "XP-702": _specs(
        ("print_passes", (99, 98, 97, 96)),
        ("cdr", (255, 254)),
        ("cleaning", (245,)),
        ("scans", (453, 452, 451, 450)),
        ("adf_scans", (457, 456, 455, 454)),
        ("power_cleaning", (148,)),
    ),
}


def usage_for(model_name: str) -> tuple[EpsonUsageProfile, ...]:
    """Return the curated usage counters of a model, if any."""
    if not model_name:
        return ()
    direct = USAGE_SPECS.get(model_name)
    if direct is not None:
        return direct
    needle = normalize_model_name(model_name)
    for name, specs in USAGE_SPECS.items():
        if normalize_model_name(name) == needle:
            return specs
    return ()
