# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors
#
# The maintenance parameters used here come from the open-source projects
# listed in NOTICE.md.

"""Manifests generated from the Canon service-mode database.

Canon printers are not reset over a documented protocol. What this project
can give the user is the part that is documented and that actually decides
whether the repair goes well: **how to put the printer into service mode**.

The database (``resources/db/canon.json``) holds the procedure of each
Canon family. This module turns it into a manifest — the physical steps, the
warnings, the way to tell that the printer did enter service mode — so that
the procedure page shows them like any other model.

What this module deliberately does **not** do is pretend that the counter
can be read. The Canon vendor protocol is obfuscated, the absorber counter
register has not been identified in a portable way, and a reset this project
cannot verify afterwards is a reset this project does not perform. The
counter is therefore declared, labelled, and marked as not reachable.
"""

from __future__ import annotations

from prnreset.core.canon_db import CanonModelProfile, database
from prnreset.core.manifest import model_slug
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
    WriteStrategy,
)

__all__ = [
    "canon_manifest",
    "generated_manifest",
    "manifest_from_profile",
    "profile_for_slug",
]

#: The USB vendor identifier of every Canon printer.
CANON_VID = "0x04A9"


def _localized(fr: str, en: str) -> dict[str, str]:
    return {"fr": fr, "en": en}


def _counter_spec() -> CounterSpec:
    """Declare the absorber counter, without pretending it can be read."""
    return CounterSpec(
        id="waste_ink_absorber",
        label=_localized(
            "Compteur d'encre usagée (absorbeur)",
            "Waste-ink counter (absorber)",
        ),
        kind=CounterKind.CUSTOM,
        description=_localized(
            "Le compteur d'absorbeur est une valeur de l'EEPROM de l'imprimante. "
            "Le protocole propriétaire de Canon est obfusqué et le registre qui "
            "le porte n'a pas été identifié de façon portable : ce modèle ne "
            "peut donc pas être lu par cet outil. La procédure de mode service, "
            "elle, est documentée et reste applicable.",
            "The absorber counter is a value in the printer's EEPROM. Canon's "
            "proprietary protocol is obfuscated and the register that holds it "
            "has not been identified in a portable way, so this model cannot "
            "be read by this tool. The service-mode procedure, on the other "
            "hand, is documented and still applies.",
        ),
        read_strategy=ReadStrategy.NONE,
        write_strategy=WriteStrategy.NONE,
        threshold=100,
        writable=False,
        unit="%",
        # The Canon value is the share of the absorber that has been
        # used, not the life that is left.
        level=LevelSense.CONSUMED,
    )


def _protocol_notes(profile: CanonModelProfile) -> tuple[dict[str, str], ...]:
    """The vendor control mode, explained for this series."""
    db = database()
    notes = [
        _localized(
            "Le mode service de Canon ne s'atteint pas par USB : une personne "
            "doit presser les boutons. La procédure ci-dessus est celle de la "
            "série ; le nombre d'appuis compte exactement.",
            "Canon's service mode is not reached over USB: a person has to "
            "press the buttons. The procedure above is the one of the series; "
            "the number of taps counts exactly.",
        ),
        _localized(
            "Le signal que la séquence a été enregistrée est la "
            "ré-énumération USB : l'imprimante change d'identité (par exemple "
            "04a9:12fe au lieu de 04a9:1865 sur une PIXMA G6020).",
            "The sign that the sequence was registered is the USB "
            "re-enumeration: the printer changes identity (for instance "
            "04a9:12fe instead of 04a9:1865 on a PIXMA G6020).",
        ),
        _localized(
            "Le canal de maintenance de Canon utilise des transferts de "
            "contrôle USB de type fournisseur (0x41 en écriture, 0xC1 en "
            "lecture) sur l'interface d'imprimante, en mode service.",
            "Canon's maintenance channel uses vendor USB control transfers "
            "(0x41 out, 0xC1 in) on the printer interface, in service mode.",
        ),
        _localized(
            "Les trames de commande sont obfusquées par un chiffrement lié à "
            "un mot-clé que l'imprimante renvoie à chaque session : rien ne "
            "peut être écrit ni relu sans lui.",
            "The command frames are obfuscated by a cipher bound to a keyword "
            "the printer returns for every session: nothing can be written or "
            "read back without it.",
        ),
        _localized(
            "Une remise à zéro n'est validée que par un arrêt propre au "
            "bouton marche : le firmware y gare la tête d'impression et écrit "
            "l'EEPROM. Une coupure de courant ne valide pas l'écriture.",
            "A reset is only committed by a clean shutdown with the power "
            "button: the firmware parks the printhead and flushes the EEPROM. "
            "An abrupt power cut does not commit the write.",
        ),
    ]
    if profile.support:
        operations = ", ".join(profile.support)
        notes.append(
            _localized(
                f"Le catalogue du fabricant annonce pour cette série les "
                f"opérations suivantes : {operations}. C'est ce que sait faire "
                f"l'outil du fabricant, pas ce que fait cet outil.",
                f"The vendor catalogue advertises the following operations for "
                f"this series: {operations}. That is what the manufacturer's "
                f"tool does, not what this tool does.",
            )
        )
        commands = []
        for operation in profile.support:
            entry = db.functions.get(operation)
            if entry is None:
                continue
            commands.append(
                f"{operation} = sélecteur {entry.get('selector', '')} / "
                f"remise à zéro {entry.get('clear', '')}"
            )
        if commands:
            notes.append(
                _localized(
                    "Chaînes de commande du protocole fabricant : " + " ; ".join(commands) + ".",
                    "Vendor protocol command sequences: " + " ; ".join(commands) + ".",
                )
            )
    return tuple(notes)


def manifest_from_profile(profile: CanonModelProfile) -> PrinterManifest:
    """Build a manifest from a database profile."""
    db = database()
    procedure = db.procedure(profile.procedure)

    steps: tuple[dict[str, str], ...] = procedure.steps if procedure else ()
    warnings: tuple[dict[str, str], ...] = procedure.warnings if procedure else ()

    aliases = [profile.name, profile.series, *profile.aliases]

    notes: list[dict[str, str]] = list(warnings)
    notes.append(
        _localized(
            "Ce manifeste est généré à partir de la base de données des "
            "procédures de mode service Canon, pas d'un fichier YAML décrit à "
            "la main : la procédure est celle du fabricant, les libellés et "
            "les avertissements sont génériques.",
            "This manifest is generated from the Canon service-mode database "
            "rather than written by hand: the procedure is the "
            "manufacturer's, the labels and the warnings are generic.",
        )
    )

    return PrinterManifest(
        id=f"canon.{model_slug(profile.name)}",
        brand="canon",
        model=profile.name,
        display_name=profile.display_name,
        aliases=tuple(dict.fromkeys(aliases)),
        usb=UsbIds(vid=CANON_VID),
        network=NetworkSpec(),
        service_mode=ServiceModeSpec(
            required=True,
            steps=steps,
            detect=_localized(
                "En mode service, l'imprimante se réénumère avec une identité "
                "USB différente : c'est le seul signe fiable. Un appui non "
                "enregistré se voit au voyant ou à l'écran, et ne compte pas.",
                "In service mode the printer re-enumerates with a different "
                "USB identity: it is the only reliable sign. An unregistered "
                "press shows on the LED or on the screen, and does not count.",
            ),
        ),
        counters=(_counter_spec(),),
        protocol=ProtocolSpec(
            pjl=False,
            escp=False,
            read_strategy=ReadStrategy.NONE,
            write_strategy=WriteStrategy.NONE,
            eeprom_access=(
                "Protocole propriétaire Canon, obfusqué : transferts de contrôle "
                "USB de type fournisseur en mode service. Aucun chemin "
                "d'écriture n'est implémenté, le compteur ne peut pas être "
                "relu après une écriture."
            ),
            notes=_protocol_notes(profile),
        ),
        notes=tuple(notes),
        verified=False,
    )


def canon_manifest(query: str) -> PrinterManifest | None:
    """Return a manifest for a Canon series of the database, if there is one."""
    profile = database().resolve(query)
    if profile is None:
        return None
    return manifest_from_profile(profile)


def profile_for_slug(slug: str) -> CanonModelProfile | None:
    """Return the database profile whose identifier fragment is ``slug``."""
    db = database()
    for name in db.names:
        if model_slug(name) == slug:
            return db.get(name)
    return None


def generated_manifest(manifest_id: str) -> PrinterManifest | None:
    """Return a generated manifest from its identifier.

    The identifiers follow the ``canon.<series-slug>`` convention, so
    ``canon.g6000-series`` gives back the manifest of the G6000 series.
    """
    prefix = "canon."
    if not manifest_id.startswith(prefix):
        return None
    slug = manifest_id[len(prefix) :]
    if not slug:
        return None
    profile = profile_for_slug(slug)
    if profile is None:
        return None
    return manifest_from_profile(profile)
