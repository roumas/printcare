# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the CLI argument parser.

The CLI must not crash on import and must expose every documented command.
"""

from __future__ import annotations

import pytest

from prnreset.cli import build_parser


def test_parser_builds() -> None:
    parser = build_parser()
    assert parser is not None


@pytest.mark.parametrize(
    "argv",
    [
        ["models"],
        ["show", "et-2750"],
        ["detect"],
        ["read", "--device", "usb:04b8:0106"],
        ["backup", "--device", "usb:04b8:0106"],
        ["reset", "pad", "--device", "usb:04b8:0106"],
        ["backups"],
        ["capture", "--target", "04b8:0106"],
        ["canon-probe", "--model", "g6020"],
        ["canon-dataset", "--count", "5"],
        ["canon-analyse", "captures/canon-codec.json"],
        ["doctor"],
    ],
)
def test_commands_parse(argv: list[str]) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    assert args.subcommand == argv[0]


def test_reset_defaults_to_dry_run() -> None:
    parser = build_parser()
    args = parser.parse_args(["reset", "pad", "--device", "usb:04b8:0106"])
    assert args.live is False
    assert args.physical_replaced is False


def test_reset_live_requires_explicit_flag() -> None:
    parser = build_parser()
    args = parser.parse_args(["reset", "pad", "--device", "usb:04b8:0106", "--live"])
    assert args.live is True
