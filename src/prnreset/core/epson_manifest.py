# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors
#
# The maintenance database used here comes from the open-source projects
# listed in NOTICE.md.

"""Manifests generated from the Epson maintenance database.

The YAML manifests describe a handful of models **thoroughly**: the
physical procedure, the labels, the warnings. The maintenance database
knows about more than 1 200 models but only in a machine-readable way.

This module bridges the two: when a model has no YAML manifest, one is
generated from its database profile so that the model is usable straight
away. The generated manifest is marked as unverified, and a real YAML
manifest always takes precedence over a generated one.
"""

from __future__ import annotations

import re

from prnreset.core.epson_db import EpsonModelProfile, database
from prnreset.core.manifest import model_slug as _model_slug
from prnreset.core.models import (
    CounterKind,
    CounterSpec,
    LevelSense,
    NetworkSpec,
    PrinterManifest,
    ProtocolSpec,
    ReadStrategy,
    ServiceModeSpec,
    UsbIds,
    ValueEncoding,
    WriteStrategy,
)

__all__ = [
    "epson_manifest",
    "generated_manifest",
    "manifest_from_profile",
    "model_slug",
    "profile_for_slug",
]

#: Labels of the counters the database names explicitly.
_LABELS: dict[str, dict[str, str]] = {
    "main_waste": {
        "fr": "Compteur principal d'encre usagée",
        "en": "Main waste-ink counter",
    },
    "borderless_waste": {
        "fr": "Compteur d'encre usagée en mode sans bordure",
        "en": "Borderless waste-ink counter",
    },
    "third_waste": {
        "fr": "Compteur d'encre usagée n° 3",
        "en": "Waste-ink counter n° 3",
    },
    "fourth_waste": {
        "fr": "Compteur d'encre usagée n° 4",
        "en": "Waste-ink counter n° 4",
    },
    "fifth_waste": {
        "fr": "Compteur d'encre usagée n° 5",
        "en": "Waste-ink counter n° 5",
    },
    "sixth_waste": {
        "fr": "Compteur d'encre usagée n° 6",
        "en": "Waste-ink counter n° 6",
    },
    "color_waste": {
        "fr": "Compteur d'encre usagée couleur",
        "en": "Colour waste-ink counter",
    },
    "mono_waste": {
        "fr": "Compteur d'encre usagée noir",
        "en": "Black waste-ink counter",
    },
}


def model_slug(name: str) -> str:
    """Turn a model name into a stable identifier fragment.

    The fragment has to be unique for each model: ``BX305FW`` and
    ``BX305FW+`` are two different printers, so the ``+`` is spelled out
    rather than dropped.
    """
    return _model_slug(name)


def _label_for(counter_id: str) -> dict[str, str]:
    """Return a localized label for a database counter."""
    known = _LABELS.get(counter_id)
    if known is not None:
        return dict(known)
    match = re.fullmatch(r"waste(\d+)", counter_id)
    if match is not None:
        index = int(match.group(1))
        return {
            "fr": f"Compteur d'encre usagée {index + 1}",
            "en": f"Waste-ink counter {index + 1}",
        }
    return {
        "fr": f"Compteur {counter_id}",
        "en": f"Counter {counter_id}",
    }


def manifest_from_profile(profile: EpsonModelProfile) -> PrinterManifest:
    """Build a manifest from a database profile."""
    counters: list[CounterSpec] = []
    # A counter is only writable when the database knows what to write:
    # some models are described for reading only.
    writable = bool(profile.reset)
    for counter in profile.counters:
        counters.append(
            CounterSpec(
                id=counter.id,
                label=_label_for(counter.id),
                kind=CounterKind.EEPROM,
                cells=counter.addresses,
                encoding=ValueEncoding.UINT8,
                read_strategy=ReadStrategy.EEPROM_DUMP,
                write_strategy=WriteStrategy.EEPROM_PATCH if writable else WriteStrategy.NONE,
                threshold=100 if counter.divider else None,
                writable=writable,
                write_offset=min(counter.addresses) if writable else None,
                write_value=0,
                unit="%" if counter.divider else None,
                # The Epson value is the share of the pad that has been
                # used, not the life that is left: the bar grows as the
                # part wears out.
                level=LevelSense.CONSUMED if counter.divider else None,
                description={
                    "fr": (
                        "Compteur d'encre usagée lu dans l'EEPROM de l'imprimante. "
                        "La réinitialisation écrit l'ensemble des valeurs de "
                        "remise à zéro du modèle, car Epson entremêle ce "
                        "compteur avec les indicateurs qui le suivent."
                    ),
                    "en": (
                        "Waste-ink counter read from the printer's EEPROM. "
                        "Resetting writes the whole set of reset values of the "
                        "model, because Epson interleaves this counter with "
                        "the flags that track it."
                    ),
                },
            )
        )

    return PrinterManifest(
        id=f"epson.{model_slug(profile.name)}",
        brand="epson",
        model=profile.name,
        display_name=f"Epson {profile.name}",
        usb=UsbIds(vid="0x04B8"),
        network=NetworkSpec(snmp_community="public"),
        service_mode=ServiceModeSpec(required=False),
        counters=tuple(counters),
        protocol=ProtocolSpec(
            pjl=False,
            escp=False,
            read_strategy=ReadStrategy.EEPROM_DUMP,
            write_strategy=WriteStrategy.EEPROM_PATCH,
            eeprom_access=(
                "Commande propriétaire Epson (EPSON-CTRL) : trame de commande "
                "encodée en OID SNMP, ou canal IEEE 1284.4 sur l'interface USB "
                "d'imprimante de Windows."
            ),
            notes=(
                {
                    "fr": (
                        "Epson ne demande pas de mode service : la commande "
                        "EPSON-CTRL est disponible en fonctionnement normal."
                    ),
                    "en": (
                        "Epson asks for no service mode: the EPSON-CTRL "
                        "command is available while the printer is running."
                    ),
                },
                {
                    "fr": (
                        "Après la réinitialisation, éteignez l'imprimante "
                        "pendant 10 secondes puis rallumez-la : le compteur "
                        "n'est pris en compte qu'au redémarrage."
                    ),
                    "en": (
                        "After the reset, turn the printer off for 10 seconds "
                        "and back on: the counter is only taken into account "
                        "at the next start."
                    ),
                },
            ),
        ),
        notes=(
            {
                "fr": (
                    "Ce manifeste est généré à partir de la base de données "
                    "de maintenance Epson, pas d'un fichier YAML décrit à la "
                    "main : les libellés et la procédure sont donc génériques."
                ),
                "en": (
                    "This manifest is generated from the Epson maintenance "
                    "database rather than written by hand, so its labels and "
                    "procedure are generic."
                ),
            },
        ),
        verified=False,
    )


def epson_manifest(query: str) -> PrinterManifest | None:
    """Return a manifest for an Epson model of the database, if there is one."""
    profile = database().resolve(query)
    if profile is None:
        return None
    return manifest_from_profile(profile)


def profile_for_slug(slug: str) -> EpsonModelProfile | None:
    """Return the database profile whose identifier fragment is ``slug``.

    The lookup is exact, on purpose: a fuzzy match would give the wrong
    model for the names that only differ by a suffix (``BX305FW`` and
    ``BX305FW+``).
    """
    db = database()
    for name in db.names:
        if model_slug(name) == slug:
            return db.get(name)
    return None


def generated_manifest(manifest_id: str) -> PrinterManifest | None:
    """Return a generated manifest from its identifier.

    The identifiers of the generated manifests follow the
    ``epson.<model-slug>`` convention, so ``epson.l3150`` gives back the
    manifest of the L3150. This is what makes a model of the maintenance
    database reachable by identifier, the same way a hand-written manifest
    is.
    """
    prefix = "epson."
    if not manifest_id.startswith(prefix):
        return None
    slug = manifest_id[len(prefix) :]
    if not slug:
        return None
    profile = profile_for_slug(slug)
    if profile is None:
        return None
    return manifest_from_profile(profile)
