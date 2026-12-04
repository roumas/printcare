# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the firmware information and file-verification helpers."""

from __future__ import annotations

import hashlib

from prnreset.core import pjl
from prnreset.core.firmware import (
    OFFICIAL_SOURCES,
    firmware_info,
    official_url,
    read_pjl_firmware,
    verify_file,
)


def test_the_official_source_is_known_per_brand() -> None:
    assert official_url("Epson") == OFFICIAL_SOURCES["epson"]
    assert official_url("lexmark") == OFFICIAL_SOURCES["lexmark"]
    assert official_url("unknown brand").startswith("https://")


def test_the_pjl_configuration_command_is_well_formed() -> None:
    command = pjl.info_config()
    assert b"@PJL INFO CONFIG" in command
    assert command.endswith(pjl.UJL_END)


def test_a_file_is_verified_against_its_sha256(tmp_path) -> None:
    image = tmp_path / "firmware.bin"
    image.write_bytes(b"firmware image")
    expected = hashlib.sha256(b"firmware image").hexdigest()

    verification = verify_file(image, expected)

    assert verification.ok
    assert verification.matches
    assert verification.size == len(b"firmware image")
    assert verification.sha256 == expected


def test_a_mismatching_hash_is_reported(tmp_path) -> None:
    image = tmp_path / "firmware.bin"
    image.write_bytes(b"firmware image")

    verification = verify_file(image, "0" * 64)

    assert verification.ok
    assert not verification.matches


def test_a_missing_file_is_reported(tmp_path) -> None:
    verification = verify_file(tmp_path / "absent.bin", "0" * 64)
    assert not verification.ok
    assert verification.error


def test_the_driver_reader_wins_over_pjl() -> None:
    class Driver:
        def read_firmware(self, transport):
            return "RF11I5", "EPSON-CTRL vi"

    class Transport:
        supports_pjl = False

    info = firmware_info(Driver(), Transport(), brand="epson", model="XP-700")
    assert info.known
    assert info.current == "RF11I5"
    assert info.source == "EPSON-CTRL vi"
    assert info.official_url == OFFICIAL_SOURCES["epson"]


def test_a_channel_without_a_reader_explains_itself() -> None:
    class Transport:
        supports_pjl = False

    info = firmware_info(object(), Transport(), brand="epson", model="XP-700")
    assert not info.known
    assert "does not expose" in info.reason


def test_the_pjl_configuration_block_is_parsed() -> None:
    class Transport:
        def exchange(self, data, *, timeout=2.0):
            return b"@PJL INFO CONFIG\r\nVERSION=6.1\r\nID=HP\r\n"

    version, reason = read_pjl_firmware(Transport())
    assert version == "6.1"
    assert reason == ""
