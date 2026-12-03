# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the collection of the Canon readback dataset.

The collector is driven against a recording fake, so the tests check the
exact transfers that would go on the wire — a dataset collected from a
wrong sequence would be worthless, and worthless is invisible.
"""

from __future__ import annotations

import json

import pytest

from prnreset.core.canon_cipher import CanonCipher
from prnreset.core.canon_codec import DESCRIPTOR_PLAINTEXT, encode_descriptor
from prnreset.core.canon_dataset import (
    collect_dataset,
    dataset_document,
    read_dataset,
    write_dataset,
)
from prnreset.core.canon_db import database
from prnreset.core.canon_session import CanonSession


class SessionControl:
    """A vendor control endpoint that answers like a printer in service mode.

    Every session hands out a **fresh** keyword, which is what the
    analysis needs: the codec is per-session.
    """

    def __init__(self, keywords: list[bytes], counter: bytes = bytes(20)) -> None:
        self.keywords = keywords
        self.counter = counter
        self.sent: list[bytes] = []
        self.reads: list[tuple[bytes, int]] = []
        self._sessions = 0

    def vendor_set(self, data: bytes) -> bytes:
        self.sent.append(data)
        return b""

    def vendor_get(self, header: bytes, length: int) -> bytes:
        self.reads.append((header, length))
        if header == bytes.fromhex("820000"):
            keyword = self.keywords[self._sessions % len(self.keywords)]
            self._sessions += 1
            return keyword
        if header == bytes.fromhex("840000"):
            keyword = self.keywords[(self._sessions - 1) % len(self.keywords)]
            return encode_descriptor(DESCRIPTOR_PLAINTEXT, keyword)
        if header == bytes.fromhex("8c0000"):
            return self.counter
        return b""


@pytest.fixture(scope="module")
def method():
    found = database().method(3)
    assert found is not None
    return found


@pytest.fixture
def control() -> SessionControl:
    return SessionControl(KEYWORDS)


KEYWORDS = [bytes.fromhex("e47c5a"), bytes.fromhex("112233"), bytes.fromhex("8b12d7")]


def _session(control: SessionControl, method) -> CanonSession:
    return CanonSession(control, CanonCipher(method))


# ------------------------------------------------------------ the collection


def test_the_dataset_holds_one_row_per_session(control: SessionControl, method) -> None:
    rows = collect_dataset(_session(control, method), 3, pause=0)

    assert len(rows) == 3
    assert [row.index for row in rows] == [0, 1, 2]


def test_every_session_gets_a_fresh_keyword(control: SessionControl, method) -> None:
    rows = collect_dataset(_session(control, method), 3, pause=0)

    assert [row.keyword for row in rows] == KEYWORDS


def test_the_session_is_opened_for_every_row(control: SessionControl, method) -> None:
    collect_dataset(_session(control, method), 3, pause=0)

    assert len(control.sent) == 3


def test_every_session_open_uses_the_template_keyword(
    control: SessionControl,
    method,
) -> None:
    """The live keyword of the previous session must not leak into the next."""
    collect_dataset(_session(control, method), 3, pause=0)

    expected = "8100009a4dc75bdb671ae91a005edf77db9b8f187c71b5"
    assert all(frame.hex() == expected for frame in control.sent)


def test_the_descriptor_oracle_passes(control: SessionControl, method) -> None:
    rows = collect_dataset(_session(control, method), 3, pause=0)

    assert all(row.descriptor_ok for row in rows)


def test_the_counter_reply_is_recorded_raw(control: SessionControl, method) -> None:
    rows = collect_dataset(_session(control, method), 2, pause=0)

    assert all(row.counter == bytes(20) for row in rows)


def test_a_row_that_fails_the_oracle_is_flagged(method) -> None:
    """A half-open session must not pass silently."""

    class Broken(SessionControl):
        def vendor_get(self, header: bytes, length: int) -> bytes:
            if header == bytes.fromhex("840000"):
                return bytes(20)
            return super().vendor_get(header, length)

    rows = collect_dataset(_session(Broken(KEYWORDS), method), 2, pause=0)

    assert not any(row.descriptor_ok for row in rows)


def test_the_dataset_needs_at_least_one_session(control: SessionControl, method) -> None:
    with pytest.raises(ValueError, match="at least one session"):
        collect_dataset(_session(control, method), 0, pause=0)


# ---------------------------------------------------------------- the format


def test_the_document_uses_the_upstream_layout() -> None:
    """The upstream analysis script reads ``{"rows": [...]}``."""
    document = dataset_document([])

    assert list(document) == ["rows"]
    assert document["rows"] == []


def test_a_row_carries_the_upstream_fields() -> None:
    from prnreset.core.canon_dataset import DatasetRow

    row = DatasetRow(
        index=7,
        keyword=bytes.fromhex("e47c5a"),
        descriptor=bytes(range(20)),
        counter=bytes(range(20, 40)),
        descriptor_ok=True,
    )
    entry = row.as_dict()

    assert entry["i"] == 7
    assert entry["kw"] == "e47c5a"
    assert entry["r84"] == bytes(range(20)).hex()
    assert entry["r8c"] == bytes(range(20, 40)).hex()
    assert entry["ok84"] is True


def test_the_dataset_round_trips(tmp_path) -> None:
    from prnreset.core.canon_dataset import DatasetRow

    rows = [
        DatasetRow(
            index=0,
            keyword=bytes.fromhex("e47c5a"),
            descriptor=encode_descriptor(DESCRIPTOR_PLAINTEXT, bytes.fromhex("e47c5a")),
            counter=bytes(20),
            descriptor_ok=True,
        )
    ]
    path = tmp_path / "dataset.json"
    write_dataset(path, rows)

    loaded = read_dataset(path)
    assert len(loaded) == 1
    assert loaded[0].keyword == rows[0].keyword
    assert loaded[0].counter == rows[0].counter
    assert loaded[0].descriptor_ok is True


def test_a_dataset_written_on_disk_is_json(tmp_path) -> None:
    path = tmp_path / "dataset.json"
    write_dataset(path, [])

    assert json.loads(path.read_text(encoding="utf-8")) == {"rows": []}


def test_the_oracle_is_re_run_when_a_dataset_is_read(tmp_path) -> None:
    """A dataset is not trusted: the flag is recomputed from the bytes."""
    path = tmp_path / "dataset.json"
    path.write_text(
        json.dumps(
            {
                "rows": [
                    {
                        "i": 0,
                        "kw": "e47c5a",
                        "r84": encode_descriptor(
                            DESCRIPTOR_PLAINTEXT, bytes.fromhex("e47c5a")
                        ).hex(),
                        "r8c": "00" * 20,
                        "ok84": False,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    rows = read_dataset(path)
    assert rows[0].descriptor_ok is True


def test_a_bare_list_of_rows_is_accepted(tmp_path) -> None:
    path = tmp_path / "dataset.json"
    path.write_text(
        json.dumps([{"kw": "e47c5a", "r84": "00" * 20, "r8c": "00" * 20}]),
        encoding="utf-8",
    )

    rows = read_dataset(path)
    assert len(rows) == 1
    assert rows[0].descriptor_ok is False
