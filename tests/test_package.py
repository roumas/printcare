# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Test package bootstrap."""

from __future__ import annotations

import prnreset


def test_version_exposed() -> None:
    assert isinstance(prnreset.__version__, str)
    assert prnreset.__version__.count(".") >= 2
