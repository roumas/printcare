# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Read-only hex view of a printer's maintenance memory.

The dump is the machine's own view: addresses, raw bytes and the ASCII
column, with the cells a reset would change highlighted. It is what a
repair forum calls the "BIOS": not the firmware, the saved settings and
counters the firmware keeps in EEPROM or NVRAM.
"""

from __future__ import annotations

from html import escape

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QTextBrowser, QWidget

from prnreset.core import i18n
from prnreset.core.plan import MaintenancePlan

__all__ = ["MemoryView"]

#: Bytes per row of the dump, the classic 16.
ROW_WIDTH = 16


class MemoryView(QTextBrowser):
    """Hex dump of a :class:`MaintenancePlan`, changed cells highlighted."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("memoryView")
        self.setReadOnly(True)
        self.setOpenExternalLinks(False)
        self.setOpenLinks(False)
        font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        font.setPointSize(9)
        self.setFont(font)
        self.setFixedHeight(260)

    def clear_plan(self) -> None:
        self.clear()

    def set_plan(self, plan: MaintenancePlan) -> None:
        if not plan.storage_available or not plan.payload:
            self.clear()
            return
        self.setHtml(self._html(plan))

    def _html(self, plan: MaintenancePlan) -> str:
        changed = {change.address for change in plan.effective_changes}
        payload = plan.payload
        base = plan.base

        header = "".join(f"<th>{column:02X}</th>" for column in range(ROW_WIDTH))
        rows: list[str] = [
            "<table cellspacing='0' cellpadding='3' width='100%'>",
            f"<tr><th>Adresse</th>{header}<th>ASCII</th></tr>",
        ]
        for offset in range(0, len(payload), ROW_WIDTH):
            cells: list[str] = []
            text: list[str] = []
            for column in range(ROW_WIDTH):
                index = offset + column
                if index >= len(payload):
                    cells.append("<td></td>")
                    continue
                value = payload[index]
                address = base + index
                if address in changed:
                    cells.append(
                        "<td style='background-color:#fde68a;color:#92400e;"
                        f"font-weight:bold;'>{value:02X}</td>"
                    )
                else:
                    cells.append(f"<td>{value:02X}</td>")
                character = chr(value)
                text.append(escape(character) if 32 <= value < 127 else ".")
            rows.append(
                f"<tr><td style='color:#6b7280;'>0x{base + offset:04X}</td>"
                f"{''.join(cells)}<td style='color:#6b7280;'>{''.join(text)}</td></tr>"
            )
        rows.append("</table>")
        return "".join(rows)


def dump_text(plan: MaintenancePlan) -> str:
    """Plain-text hex dump, for copying out of the interface."""
    lines = [i18n.t("read.memory_dump_header", base=f"0x{plan.base:04X}", size=len(plan.payload))]
    for offset in range(0, len(plan.payload), ROW_WIDTH):
        chunk = plan.payload[offset : offset + ROW_WIDTH]
        hex_part = " ".join(f"{value:02X}" for value in chunk)
        text = "".join(chr(value) if 32 <= value < 127 else "." for value in chunk)
        lines.append(f"0x{plan.base + offset:04X}  {hex_part:<47}  {text}")
    return "\n".join(lines)
