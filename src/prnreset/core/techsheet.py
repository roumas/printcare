# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""The technical sheet of a printer, in French.

One self-contained HTML document per registered printer, built from what
the project knows about the model (its manifest: counters, service-mode
procedure, notes, known firmware), the fault knowledge base of its brand,
the verified manufacturer links, and the printer's own record (photo,
location, backups). The interface turns it into a PDF.

The sheet is written from the project's own data. It does not copy any
manufacturer manual: those are attached separately, as the operator's
own files, in the printer's ``documentation`` folder.
"""

from __future__ import annotations

import html
import time
from collections.abc import Iterable
from pathlib import Path

from prnreset.core.documentation import official_documents
from prnreset.core.fleet import FleetPrinter
from prnreset.core.guides import guides_for, printer_type
from prnreset.core.models import CounterKind, PrinterManifest

__all__ = ["SHEET_LANGUAGE", "build_techsheet_html", "techsheet_filename"]

#: The sheet is always written in French, whatever the interface language.
SHEET_LANGUAGE = "fr"

#: At most this many faults of the brand are listed.
MAX_FAULTS = 24

_KIND_LABELS = {
    CounterKind.EEPROM: "Mémoire EEPROM",
    CounterKind.FLASH: "Mémoire flash",
}


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _fr(mapping: dict[str, str] | None) -> str:
    if not mapping:
        return ""
    return mapping.get(SHEET_LANGUAGE) or mapping.get("en") or next(iter(mapping.values()), "")


def techsheet_filename(printer: FleetPrinter) -> str:
    safe = "".join(c if c.isalnum() or c in " -_." else "_" for c in printer.name).strip()
    return f"Fiche technique - {safe or printer.slug}.pdf"


def _rows(pairs: Iterable[tuple[str, str]]) -> str:
    return "".join(
        f"<tr><th>{_e(label)}</th><td>{_e(value) if value else '—'}</td></tr>"
        for label, value in pairs
    )


def _counters(manifest: PrinterManifest) -> str:
    if not manifest.counters:
        return "<p class='muted'>Aucun compteur de maintenance n'est décrit pour ce modèle.</p>"
    rows = []
    for counter in manifest.counters:
        kind = _KIND_LABELS.get(counter.kind, counter.kind.value.upper())
        threshold = (
            f"{counter.threshold} {counter.unit or ''}".strip() if counter.threshold else "—"
        )
        writable = "Oui" if counter.writable else "Non"
        rows.append(
            "<tr>"
            f"<td><b>{_e(_fr(counter.label) or counter.id)}</b>"
            f"<div class='muted'>{_e(_fr(counter.description))}</div></td>"
            f"<td>{_e(kind)}</td><td>{_e(threshold)}</td><td>{writable}</td>"
            "</tr>"
        )
    return (
        "<table class='grid'><tr><th>Compteur</th><th>Lecture</th>"
        "<th>Seuil</th><th>Réinitialisable</th></tr>" + "".join(rows) + "</table>"
    )


def _service_mode(manifest: PrinterManifest) -> str:
    mode = manifest.service_mode
    parts = []
    steps = [_fr(step) for step in mode.steps if _fr(step)]
    if steps:
        parts.append("<ol>" + "".join(f"<li>{_e(step)}</li>" for step in steps) + "</ol>")
    elif not mode.required:
        parts.append("<p>Aucun mode service n'est nécessaire pour ce modèle.</p>")
    detect = _fr(mode.detect)
    if detect:
        parts.append(f"<p><b>Comment vérifier :</b> {_e(detect)}</p>")
    for note in (_fr(mode.notes),):
        if note:
            parts.append(f"<p class='muted'>{_e(note)}</p>")
    return "".join(parts) or "<p class='muted'>Procédure non documentée.</p>"


def _notes(manifest: PrinterManifest) -> str:
    notes = [_fr(note) for note in (*manifest.notes, *manifest.protocol.notes) if _fr(note)]
    if not notes:
        return ""
    items = "".join(f"<li>{_e(note)}</li>" for note in notes)
    return f"<h2>Notes et précautions du modèle</h2><ul>{items}</ul>"


def _connection(manifest: PrinterManifest) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if manifest.usb is not None:
        pids = ", ".join(manifest.usb.pids) or "—"
        pairs.append(("USB (VID / PID)", f"{manifest.usb.vid} / {pids}"))
    network = manifest.network
    pairs.append(
        ("Réseau", f"SNMP {network.snmp_port} ({network.snmp_community}), PJL {network.pjl_port}")
    )
    if network.web_port:
        pairs.append(("Serveur web intégré", f"port {network.web_port}{network.web_base_path}"))
    if manifest.firmware_known_good:
        pairs.append(("Firmwares validés", ", ".join(manifest.firmware_known_good)))
    pairs.append(
        ("Recette vérifiée", "Oui" if manifest.verified else "Non (contribution à confirmer)")
    )
    return pairs


def _faults(brand: str, knowledge: dict[str, dict] | None) -> str:
    if not knowledge:
        return ""
    prefix = f"{brand.lower()}."
    entries = [(key, value) for key, value in knowledge.items() if key.startswith(prefix)]
    if not entries:
        return ""
    rows = []
    for _key, entry in entries[:MAX_FAULTS]:
        solutions = "".join(f"<li>{_e(_fr(s))}</li>" for s in entry.get("solutions", ()) if _fr(s))
        rows.append(
            "<tr>"
            f"<td><b>{_e(_fr(entry.get('title')))}</b></td>"
            f"<td>{_e(_fr(entry.get('cause')))}<ul>{solutions}</ul></td>"
            "</tr>"
        )
    more = len(entries) - MAX_FAULTS
    tail = (
        f"<p class='muted'>… et {more} autres codes dans la base de l'application.</p>"
        if more > 0
        else ""
    )
    return (
        "<h2>Pannes et messages courants</h2>"
        "<table class='grid'><tr><th>Message</th><th>Cause et remèdes</th></tr>"
        + "".join(rows)
        + "</table>"
        + tail
    )


def _maintenance(brand: str) -> str:
    """The routine-care guides that apply to this type of printer."""
    kind = printer_type(brand)
    parts = [
        "<h2>Entretien courant</h2>",
        "<p class='muted'>Les gestes d'entretien adaptés à une imprimante "
        + ("laser" if kind == "laser" else "à jet d'encre")
        + ", à faire depuis le panneau ou le pilote. L'application les présente aussi "
        "avec des animations, dans la page Entretien.</p>",
    ]
    for guide in guides_for(kind):
        steps = "".join(
            f"<li><b>{_e(guide.t(step.title, SHEET_LANGUAGE))}.</b> "
            f"{_e(guide.t(step.text, SHEET_LANGUAGE))}</li>"
            for step in guide.steps
        )
        parts.append(
            f"<h3>{_e(guide.t(guide.title, SHEET_LANGUAGE))} "
            f"<span class='muted'>(≈ {guide.minutes} min)</span></h3>"
            f"<p>{_e(guide.t(guide.summary, SHEET_LANGUAGE))}</p><ol>{steps}</ol>"
        )
        tip = guide.brand_tip(brand, SHEET_LANGUAGE)
        if tip:
            parts.append(f"<p class='muted'><b>Sur cette marque :</b> {_e(tip)}</p>")
        for warning in guide.warnings:
            parts.append(f"<p class='warn'>{_e(guide.t(warning, SHEET_LANGUAGE))}</p>")
    return "".join(parts)


STYLE = """
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 10pt; color: #0f172a; }
.header { background-color: #1e1b4b; color: #ffffff; padding: 14px 18px; }
.header h1 { font-size: 20pt; margin: 0; color: #ffffff; }
.header .sub { color: #c7d2fe; font-size: 10pt; }
.brand { color: #ffffff; font-size: 11pt; font-weight: bold; }
.care { color: #5eead4; }
h3 { font-size: 11pt; color: #1e1b4b; margin-top: 12px; margin-bottom: 2px; }
h2 { font-size: 13pt; color: #4338ca; border-bottom: 2px solid #c7d2fe;
     padding-bottom: 3px; margin-top: 18px; }
table.info th { text-align: left; color: #64748b; font-weight: normal; padding: 2px 16px 2px 0; }
table.info td { padding: 2px 0; }
table.grid { border-collapse: collapse; width: 100%; }
table.grid th { background-color: #eef2ff; color: #3730a3; text-align: left; padding: 5px; }
table.grid td { border-bottom: 1px solid #e2e8f0; padding: 5px; vertical-align: top; }
.muted { color: #64748b; font-size: 9pt; }
.warn { background-color: #fff7ed; border-left: 4px solid #f59e0b; padding: 8px 10px; }
"""


def build_techsheet_html(
    printer: FleetPrinter,
    manifest: PrinterManifest | None,
    *,
    photo: Path | None = None,
    backups: Iterable[Path] = (),
    documents: Iterable[Path] = (),
    knowledge: dict[str, dict] | None = None,
    generated: float | None = None,
    logo_uri: str = "",
) -> str:
    """The sheet as one HTML document, ready for a PDF writer.

    ``logo_uri`` names the application logo, registered as an image
    resource by the PDF writer; empty, the header shows the name only.
    """
    when = time.strftime("%d/%m/%Y à %H:%M", time.localtime(generated or time.time()))
    model_name = manifest.display_name if manifest else (f"{printer.brand} {printer.model}".strip())
    parts = [
        f"<html><head><meta charset='utf-8'><style>{STYLE}</style></head><body>",
        "<table width='100%' class='header' cellspacing='0' cellpadding='14'><tr><td>",
        f"<h1>{_e(printer.name)}</h1>",
        f"<div class='sub'>Fiche technique — {_e(model_name or 'Modèle inconnu')}</div>",
        "</td><td align='right' valign='middle' width='120'>",
        f"<img src='{_e(logo_uri)}' width='46' height='46'><br>" if logo_uri else "",
        "<span class='brand'>Print<span class='care'>Care</span></span>",
        "</td></tr></table>",
    ]

    identity = _rows(
        [
            ("Modèle", model_name),
            ("Marque", printer.brand.capitalize()),
            ("N° de série", printer.serial),
            ("Emplacement", printer.location),
            ("Client / propriétaire", printer.owner),
            ("Connexion", printer.device_key),
            ("Enregistrée le", printer.added.replace("T", " ")),
        ]
    )
    if photo is not None and photo.is_file():
        parts.append(
            "<table width='100%'><tr>"
            f"<td width='40%' valign='top'><img src='{_e(photo.as_uri())}' width='220'>"
            + (
                f"<div class='muted'>Photo : {_e(printer.photo_credit)}</div>"
                if printer.photo_credit
                else ""
            )
            + "</td>"
            f"<td valign='top'><h2>Identification</h2><table class='info'>{identity}</table></td>"
            "</tr></table>"
        )
    else:
        parts.append(f"<h2>Identification</h2><table class='info'>{identity}</table>")

    if printer.notes:
        parts.append(
            f"<h2>Notes de l'atelier</h2><p>{_e(printer.notes).replace(chr(10), '<br>')}</p>"
        )

    if manifest is not None:
        parts.append("<h2>Compteurs de maintenance</h2>")
        parts.append(_counters(manifest))
        parts.append(
            "<p class='warn'><b>Important :</b> remettre un compteur à zéro ne remplace pas "
            "la pièce. Remplacez ou videz d'abord le tampon, le bac ou le kit concerné, sinon "
            "l'encre peut déborder sur l'électronique.</p>"
        )
        parts.append("<h2>Mode service</h2>")
        parts.append(_service_mode(manifest))
        parts.append(_notes(manifest))
        parts.append(
            f"<h2>Connexion et firmware</h2><table class='info'>{_rows(_connection(manifest))}</table>"
        )
    else:
        parts.append(
            "<p class='muted'>Ce modèle n'est pas encore décrit dans la base de l'application : "
            "seule la fiche de l'atelier est disponible.</p>"
        )

    parts.append(_maintenance(printer.brand))
    parts.append(_faults(printer.brand, knowledge))

    links = official_documents(
        brand=printer.brand, model=printer.model, manifest_id=printer.manifest_id
    )
    attached = [p.name for p in documents if not p.name.lower().startswith("fiche technique")]
    if links or attached:
        parts.append("<h2>Documentation</h2><ul>")
        for link in links:
            parts.append(
                f"<li>{_e(link.localized(SHEET_LANGUAGE))} — <a href='{_e(link.url)}'>{_e(link.url)}</a></li>"
            )
        for name in attached:
            parts.append(
                f"<li>{_e(name)} <span class='muted'>(dans le dossier documentation)</span></li>"
            )
        parts.append("</ul>")

    backup_list = list(backups)
    parts.append("<h2>Sauvegardes de la mémoire</h2>")
    if backup_list:
        rows = "".join(
            f"<tr><td>{_e(p.name)}</td>"
            f"<td>{_e(time.strftime('%d/%m/%Y %H:%M', time.localtime(p.stat().st_mtime)))}</td></tr>"
            for p in backup_list[:30]
        )
        parts.append(f"<table class='grid'><tr><th>Fichier</th><th>Date</th></tr>{rows}</table>")
    else:
        parts.append("<p class='muted'>Aucune sauvegarde classée pour cette imprimante.</p>")

    parts.append(
        f"<p class='muted' style='margin-top:24px;'>Document généré par PrintCare le {when}. "
        "Il décrit les données de maintenance connues de l'application ; il ne remplace pas "
        "le manuel du fabricant.</p></body></html>"
    )
    return "".join(parts)
