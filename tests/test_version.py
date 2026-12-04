# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""One version number, everywhere."""

from __future__ import annotations

import tomllib
from pathlib import Path

from prnreset.version import __version__

ROOT = Path(__file__).resolve().parent.parent


def test_the_package_and_the_application_share_one_version() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["version"] == __version__


def test_a_backup_records_the_running_version(monkeypatch, tmp_path) -> None:
    from prnreset.core.driver import get_driver
    from prnreset.core.manifest import build_registry
    from prnreset.core.safety import SafetyPolicy
    from prnreset.core.session import PrinterSession, build_transport
    from prnreset.core.simulator import reset_simulated_memory, simulated_device

    monkeypatch.setenv("PRNRESET_DATA_DIR", str(tmp_path))
    reset_simulated_memory()
    manifest = build_registry().require("epson.et-2750")
    device = simulated_device()
    session = PrinterSession(
        device=device,
        manifest=manifest,
        driver=get_driver(manifest),
        transport=build_transport(device, manifest),
        policy=SafetyPolicy(),
    )
    session.connect()
    assert session.take_backup().header.tool_version == __version__
    reset_simulated_memory()
