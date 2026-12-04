# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Identity shown to the operator.

Kept in one place so the sidebar, the About box and the printable report all
name the same person. The name is a display string, not a credential.
"""

from __future__ import annotations

__all__ = ["APP_DISPLAY_NAME", "AUTHOR"]

#: The name shown to the operator. The Python package, the data folder and
#: the settings keep the technical name ``prn-reset-hub``, so an existing
#: installation keeps its backups and journal.
APP_DISPLAY_NAME = "PrintCare"

#: Name displayed in the interface and at the foot of every report.
AUTHOR = "Guy Cottrez"
