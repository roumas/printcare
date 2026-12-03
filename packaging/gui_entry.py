# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Entry point used by PyInstaller to package the desktop interface.

PyInstaller analyses a script, not a ``python -m`` command. This stub is
the only thing the frozen application runs: it hands over to the same
``main`` the console script uses, so the packaged app and the development
run share one code path.
"""

from __future__ import annotations

from prnreset.ui.app import main

if __name__ == "__main__":
    raise SystemExit(main())
