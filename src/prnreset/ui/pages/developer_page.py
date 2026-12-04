# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Developer page: see what the application does, without hardware.

Shown only in developer mode. It never writes anything on its own and
gives no extra right: live mode still has to be armed by the technician.

* **Échanges**: the frames exchanged with the printers (real or simulated), in hex
  and ASCII, and the application's log messages.
* **Simulateur**: an Epson printer that exists only in memory, to try the
  whole path (detection, counters, backup, reset, restore) on a desk.
* **Environnement**: versions, folders and the error log, for a report.
"""

from __future__ import annotations

import logging
import platform
import sys
import time
from collections import deque
from typing import TYPE_CHECKING

import PySide6
from PySide6.QtCore import Qt, QTimer, QUrl, qVersion
from PySide6.QtGui import QDesktopServices, QFontDatabase, QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from prnreset.core import i18n
from prnreset.core.paths import user_data_dir
from prnreset.core.simulator import (
    INITIAL_CELLS,
    reset_simulated_memory,
    simulated_device,
)
from prnreset.core.traffic import clear_traffic, traffic
from prnreset.version import __version__

if TYPE_CHECKING:
    from prnreset.ui.main_window import MainWindow

__all__ = ["DeveloperPage", "LogBuffer", "hexdump"]


def hexdump(data: bytes, width: int = 16) -> str:
    """Classic hex dump: offset, bytes, printable characters."""
    lines = []
    for offset in range(0, len(data), width):
        chunk = data[offset : offset + width]
        hex_part = " ".join(f"{byte:02X}" for byte in chunk)
        text = "".join(chr(byte) if 32 <= byte < 127 else "." for byte in chunk)
        lines.append(f"  {offset:04X}  {hex_part:<{width * 3}} {text}")
    return "\n".join(lines) or "  (vide)"


class LogBuffer(logging.Handler):
    """Keeps the last log records of the application, for the console."""

    def __init__(self, size: int = 400) -> None:
        super().__init__(logging.DEBUG)
        self.records: deque[str] = deque(maxlen=size)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s — %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(self.format(record))


#: One buffer for the whole application, attached on first use.
_LOG_BUFFER: LogBuffer | None = None


def log_buffer() -> LogBuffer:
    global _LOG_BUFFER
    if _LOG_BUFFER is None:
        _LOG_BUFFER = LogBuffer()
        logger = logging.getLogger("prnreset")
        logger.addHandler(_LOG_BUFFER)
        logger.setLevel(logging.DEBUG)
    return _LOG_BUFFER


def _mono(widget: QPlainTextEdit) -> QPlainTextEdit:
    widget.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    widget.setReadOnly(True)
    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    widget.setObjectName("devConsole")
    return widget


class DeveloperPage(QWidget):
    def __init__(self, main_window: MainWindow) -> None:
        super().__init__()
        self.main_window = main_window
        self._shown: object = None
        log_buffer()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 18)
        outer.setSpacing(10)
        title = QLabel(i18n.t("dev.title"))
        title.setObjectName("pageTitle")
        outer.addWidget(title)
        subtitle = QLabel(i18n.t("dev.subtitle"))
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        outer.addWidget(subtitle)
        self.active_label = QLabel("")
        self.active_label.setObjectName("guideInfo")
        self.active_label.setWordWrap(True)
        outer.addWidget(self.active_label)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("devTabs")
        self.tabs.addTab(self._build_traffic(), i18n.t("dev.tab.traffic"))
        self.tabs.addTab(self._build_simulator(), i18n.t("dev.tab.simulator"))
        self.tabs.addTab(self._build_environment(), i18n.t("dev.tab.environment"))
        outer.addWidget(self.tabs, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh_traffic)

    # ------------------------------------------------------------ traffic

    def _build_traffic(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        row = QHBoxLayout()
        self.follow = QCheckBox(i18n.t("dev.follow"))
        self.follow.setChecked(True)
        row.addWidget(self.follow)
        row.addStretch(1)
        clear = QPushButton(i18n.t("dev.clear"))
        clear.clicked.connect(self._clear_traffic)
        row.addWidget(clear)
        layout.addLayout(row)
        self.traffic_view = _mono(QPlainTextEdit())
        layout.addWidget(self.traffic_view, 3)
        logs_title = QLabel(i18n.t("dev.logs"))
        logs_title.setObjectName("sectionTitle")
        layout.addWidget(logs_title)
        self.log_view = _mono(QPlainTextEdit())
        layout.addWidget(self.log_view, 1)
        return page

    def refresh_traffic(self) -> None:
        entries = traffic()
        records = list(log_buffer().records)
        self._show_active_printer()
        last = entries[-1] if entries else None
        signature = (
            len(entries),
            len(records),
            last.when if last else 0.0,
            len(last.received) if last else 0,
        )
        if signature == self._shown:
            return
        self._shown = signature
        blocks = []
        for entry in entries[-120:]:
            stamp = time.strftime("%H:%M:%S", time.localtime(entry.when))
            header = f"{stamp}  {entry.printer}"
            if entry.sent:
                header += f"  « {entry.command} »"
            parts = [header]
            if entry.sent:
                parts.append(f"          →\n{hexdump(entry.sent)}")
            if entry.received:
                parts.append(f"          ←\n{hexdump(entry.received)}")
            else:
                parts.append(f"          ← {i18n.t('dev.no_answer')}")
            blocks.append("\n".join(parts))
        self.traffic_view.setPlainText(
            "\n\n".join(blocks) if blocks else i18n.t("dev.traffic_empty")
        )
        self.log_view.setPlainText("\n".join(records) or i18n.t("dev.logs_empty"))
        if self.follow.isChecked():
            for view in (self.traffic_view, self.log_view):
                bar = view.verticalScrollBar()
                bar.setValue(bar.maximum())

    def _clear_traffic(self) -> None:
        clear_traffic()
        log_buffer().records.clear()
        self._shown = None
        self.refresh_traffic()

    def _show_active_printer(self) -> None:
        session = getattr(self.main_window, "current_session", None)
        if session is None:
            text = i18n.t("dev.active_none")
        else:
            device = session.device
            text = i18n.t(
                "dev.active",
                printer=device.description or device.device_key,
                model=session.manifest.display_name,
                key=device.device_key,
            )
        self.active_label.setText(text)

    # ---------------------------------------------------------- simulator

    def _build_simulator(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setSpacing(10)
        intro = QLabel(i18n.t("dev.sim.intro"))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        row = QHBoxLayout()
        self.add_sim_button = QPushButton(i18n.t("dev.sim.add"))
        self.add_sim_button.setObjectName("primaryButton")
        self.add_sim_button.clicked.connect(self.add_simulated_printer)
        row.addWidget(self.add_sim_button)
        reset = QPushButton(i18n.t("dev.sim.reset"))
        reset.setToolTip(i18n.t("dev.sim.reset_tip"))
        reset.clicked.connect(self.reset_simulator)
        row.addWidget(reset)
        row.addStretch(1)
        layout.addLayout(row)
        self.sim_status = QLabel("")
        self.sim_status.setObjectName("pageStatus")
        self.sim_status.setWordWrap(True)
        layout.addWidget(self.sim_status)
        facts = QLabel(
            i18n.t(
                "dev.sim.facts",
                cells=", ".join(f"{a}={v:02X}" for a, v in sorted(INITIAL_CELLS.items())),
            )
        )
        facts.setObjectName("guideInfo")
        facts.setWordWrap(True)
        layout.addWidget(facts)
        layout.addStretch(1)
        return page

    def add_simulated_printer(self) -> None:
        """Put the simulated printer in the detection list and go there."""
        detect = self.main_window.detect_page
        device = simulated_device()
        if all(d.device_key != device.device_key for d in detect.devices):
            detect.devices.insert(0, device)
        detect._populate()
        detect.table.selectRow(
            next(i for i, d in enumerate(detect.devices) if d.device_key == device.device_key)
        )
        self.sim_status.setText(i18n.t("dev.sim.added"))
        self.main_window.set_page_by_key("detect")

    def reset_simulator(self) -> None:
        reset_simulated_memory()
        self._shown = None
        self.sim_status.setText(i18n.t("dev.sim.reset_done"))

    # -------------------------------------------------------- environment

    def _build_environment(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        data = user_data_dir()
        rows = (
            ("PrintCare", __version__),
            ("Python", f"{platform.python_version()} ({sys.executable})"),
            ("Qt / PySide6", f"{qVersion()} / {PySide6.__version__}"),
            (i18n.t("dev.env.system"), platform.platform()),
            (i18n.t("dev.env.data"), str(data)),
            (i18n.t("dev.env.crash"), str(data / "crash.log")),
        )
        for label, value in rows:
            field = QLabel(value)
            field.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            field.setWordWrap(True)
            form.addRow(f"{label} :", field)
        layout.addLayout(form)
        row = QHBoxLayout()
        for key, target in (
            ("dev.env.open_data", data),
            ("dev.env.open_crash", data / "crash.log"),
            ("dev.env.open_audit", data / "audit.jsonl"),
        ):
            button = QPushButton(i18n.t(key))
            button.clicked.connect(
                lambda _c=False, path=target: QDesktopServices.openUrl(
                    QUrl.fromLocalFile(str(path))
                )
            )
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        return page

    # -------------------------------------------------------------- shown

    def showEvent(self, event: QShowEvent) -> None:
        self._shown = None
        self.refresh_traffic()
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(event)
