# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Printable intervention report for one printer.

The journal is the raw material; this module turns it into a document a
technician can hand to a customer: identity of the machine, firmware history,
dated events and a signature block. It produces HTML with print CSS, so the
interface can save it as HTML or render it to PDF without a second template.
"""

from __future__ import annotations

import base64
import html
import mimetypes
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from prnreset.core import i18n
from prnreset.core.branding import AUTHOR
from prnreset.core.journal import JournalEntry, PrinterRecord

__all__ = ["ReportSummary", "build_report_html", "report_filename", "summarize"]

#: Event kinds counted in the summary.
SUMMARY_KINDS: tuple[tuple[str, str], ...] = (
    ("backup", "report.count.backup"),
    ("restore", "report.count.restore"),
    ("reset", "report.count.reset"),
    ("firmware_update", "report.count.firmware"),
)


@dataclass(frozen=True)
class ReportSummary:
    """Counts shown at the top of the report."""

    total: int = 0
    backups: int = 0
    restores: int = 0
    resets: int = 0
    firmware_updates: int = 0


def summarize(entries: Iterable[JournalEntry]) -> ReportSummary:
    items = list(entries)
    return ReportSummary(
        total=len(items),
        backups=sum(1 for entry in items if entry.kind == "backup"),
        restores=sum(1 for entry in items if entry.kind == "restore"),
        resets=sum(1 for entry in items if entry.kind == "reset"),
        firmware_updates=sum(1 for entry in items if entry.kind == "firmware_update"),
    )


def _e(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _kind_label(kind: str) -> str:
    return i18n.t(f"journal.kind.{kind}")


def _firmware_history(entries: list[JournalEntry]) -> str:
    updates = [entry for entry in entries if entry.kind == "firmware_update"]
    if not updates:
        return f'<p class="muted">{_e(i18n.t("report.no_firmware_update"))}</p>'

    rows: list[str] = []
    for entry in updates:
        before = entry.details.get("before", entry.firmware or "-")
        after = entry.details.get("after", "-")
        source = entry.details.get("file", "")
        digest = entry.details.get("sha256", "")
        digest_html = f'<br><span class="mono">{_e(digest)}</span>' if digest else ""
        rows.append(
            "<tr>"
            f"<td>{_e(entry.iso)}</td>"
            f"<td>{_e(before)}</td>"
            f"<td>{_e(after)}</td>"
            f"<td>{_e(source)}{digest_html}</td>"
            "</tr>"
        )
    return (
        "<table>"
        "<thead><tr>"
        f"<th>{_e(i18n.t('report.column.date'))}</th>"
        f"<th>{_e(i18n.t('report.column.before'))}</th>"
        f"<th>{_e(i18n.t('report.column.after'))}</th>"
        f"<th>{_e(i18n.t('report.column.file'))}</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def _event_rows(entries: list[JournalEntry]) -> str:
    if not entries:
        return (
            "<table><tbody><tr><td>"
            f'<span class="muted">{_e(i18n.t("report.no_events"))}</span>'
            "</td></tr></tbody></table>"
        )

    rows: list[str] = []
    for entry in entries:
        detail = entry.summary
        extra = entry.details.get("detail")
        if extra and extra not in detail:
            detail = f"{detail} — {extra}"
        rows.append(
            "<tr>"
            f'<td class="nowrap">{_e(entry.iso)}</td>'
            f'<td class="nowrap">{_e(_kind_label(entry.kind))}</td>'
            f"<td>{_e(detail)}</td>"
            f'<td class="nowrap">{_e(entry.firmware)}</td>'
            "</tr>"
        )
    return (
        "<table>"
        "<thead><tr>"
        f"<th>{_e(i18n.t('report.column.date'))}</th>"
        f"<th>{_e(i18n.t('report.column.event'))}</th>"
        f"<th>{_e(i18n.t('report.column.detail'))}</th>"
        f"<th>{_e(i18n.t('report.column.firmware'))}</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def _photo_block(record: PrinterRecord, photo_path: Path | None) -> str:
    """Embed the machine photo so the report stays a single portable file."""
    if photo_path is None:
        return ""
    path = Path(photo_path)
    if not path.is_file():
        return ""
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    if not data:
        return ""
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    encoded = base64.b64encode(data).decode("ascii")
    alt = i18n.t("report.photo", name=record.display_name)
    return (
        f"<h2>{_e(i18n.t('report.photo_title'))}</h2>"
        f'<div class="photo"><img src="data:{mime};base64,{encoded}" alt="{_e(alt)}"></div>'
    )


def build_report_html(
    record: PrinterRecord,
    entries: Iterable[JournalEntry],
    *,
    generated: float | None = None,
    photo_path: Path | None = None,
) -> str:
    """Build a self-contained, printable HTML report for one machine."""
    items = list(entries)
    summary = summarize(items)
    generated_iso = time.strftime(
        "%Y-%m-%d %H:%M:%S",
        time.localtime(time.time() if generated is None else generated),
    )

    identity = [
        (i18n.t("report.model"), record.model or record.manifest_id),
        (i18n.t("report.serial"), record.serial or "-"),
        (i18n.t("report.device"), record.device_key or "-"),
        (i18n.t("report.firmware"), record.firmware or "-"),
        (i18n.t("report.first_seen"), record.first_seen_iso or "-"),
        (i18n.t("report.last_seen"), record.last_seen_iso or "-"),
    ]
    identity_rows = "".join(
        f"<tr><th>{_e(label)}</th><td>{_e(value)}</td></tr>" for label, value in identity
    )

    counts = [
        (i18n.t("report.count.total"), summary.total),
        (i18n.t("report.count.backup"), summary.backups),
        (i18n.t("report.count.restore"), summary.restores),
        (i18n.t("report.count.reset"), summary.resets),
        (i18n.t("report.count.firmware"), summary.firmware_updates),
    ]
    count_rows = "".join(
        f'<div class="count"><span>{_e(label)}</span><strong>{_e(value)}</strong></div>'
        for label, value in counts
    )
    photo_html = _photo_block(record, photo_path)

    return f"""<!DOCTYPE html>
<html lang="{_e(i18n.current_language())}">
<head>
<meta charset="utf-8">
<title>{_e(i18n.t("report.title"))} — {_e(record.display_name)}</title>
<style>
    @page {{ size: A4; margin: 14mm; }}
    * {{ box-sizing: border-box; }}
    body {{
        font-family: "Segoe UI", "DejaVu Sans", sans-serif;
        color: #16181d; background: #ffffff; margin: 0;
        font-size: 10pt; line-height: 1.4;
    }}
    h1 {{ font-size: 18pt; margin: 0 0 2mm 0; }}
    h2 {{ font-size: 12pt; margin: 7mm 0 2mm 0; border-bottom: 1px solid #d7dce5; padding-bottom: 1mm; }}
    .muted {{ color: #6b7280; }}
    .meta {{ color: #59616f; font-size: 9pt; }}
    .header {{ border-bottom: 3px solid #2563eb; padding-bottom: 3mm; margin-bottom: 4mm; }}
    .brand {{ color: #2563eb; font-weight: 700; letter-spacing: .5px; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 1mm; }}
    th, td {{ text-align: left; vertical-align: top; padding: 1.2mm 1.6mm; border-bottom: 1px solid #e6e9ef; }}
    thead th {{ background: #f3f5f9; font-size: 8.5pt; text-transform: uppercase; letter-spacing: .3px; }}
    tbody tr:nth-child(even) {{ background: #fafbfd; }}
    .nowrap {{ white-space: nowrap; }}
    .mono {{ font-family: "Cascadia Mono", "Consolas", monospace; font-size: 7.5pt; word-break: break-all; }}
    .counts {{ display: flex; gap: 3mm; margin: 2mm 0 1mm 0; }}
    .count {{ flex: 1; border: 1px solid #e3e7ee; border-radius: 2mm; padding: 2mm; }}
    .count span {{ display: block; color: #6b7280; font-size: 8pt; }}
    .count strong {{ font-size: 14pt; }}
    .signature {{ display: flex; gap: 8mm; margin-top: 10mm; }}
    .signature div {{ flex: 1; border-top: 1px solid #59616f; padding-top: 2mm; color: #59616f; font-size: 8.5pt; }}
    .photo img {{ display: block; max-width: 90mm; max-height: 70mm; border: 1px solid #e3e7ee; border-radius: 2mm; }}
    .footer {{ margin-top: 8mm; color: #8b93a1; font-size: 8pt; border-top: 1px solid #e3e7ee; padding-top: 2mm; }}
    @media print {{ .no-print {{ display: none; }} }}
</style>
</head>
<body>
<div class="header">
    <div class="brand">prn-reset-hub</div>
    <h1>{_e(i18n.t("report.title"))}</h1>
    <div class="meta">{_e(i18n.t("report.generated", date=generated_iso))}</div>
    <div class="meta">{_e(i18n.t("report.reference", reference=record.reference))}</div>
</div>

<h2>{_e(i18n.t("report.machine"))}</h2>
<table><tbody>{identity_rows}</tbody></table>
{photo_html}

<h2>{_e(i18n.t("report.summary"))}</h2>
<div class="counts">{count_rows}</div>

<h2>{_e(i18n.t("report.firmware_history"))}</h2>
{_firmware_history(items)}

<h2>{_e(i18n.t("report.history"))}</h2>
{_event_rows(items)}

<div class="signature">
    <div>{_e(i18n.t("report.signature_technician"))}</div>
    <div>{_e(i18n.t("report.signature_date"))}</div>
    <div>{_e(i18n.t("report.signature_customer"))}</div>
</div>

<div class="footer">{_e(i18n.t("report.footer", author=AUTHOR))}</div>
</body>
</html>
"""


def report_filename(record: PrinterRecord, *, extension: str = "html") -> str:
    """Build a filesystem-safe, dated report filename."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = f"rapport_{record.reference}_{stamp}"
    for char in ("/", "\\", " ", ":", "*", "?", '"', "<", ">", "|"):
        base = base.replace(char, "_")
    return f"{base}.{extension.lstrip('.')}"
