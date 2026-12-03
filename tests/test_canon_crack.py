# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the offline analysis of the Canon counter codec.

The analysis has to be able to *find* a codec that is there, and to say
clearly that it did not. Both directions are tested, on synthetic
datasets whose codec is known: a keyword-XOR one (the shape of the
descriptor register) and a nonlinear one (the shape the counter register
is believed to have).
"""

from __future__ import annotations

import pytest

from prnreset.core.canon_codec import DESCRIPTOR_PLAINTEXT, encode_descriptor
from prnreset.core.canon_crack import (
    analyse_counter,
    candidate_vector_formulas,
    candidate_word_formulas,
)
from prnreset.core.canon_dataset import DatasetRow
from prnreset.core.canon_db import database

#: The plaintext the synthetic datasets hide.
PLAINTEXT = bytes(range(0x40, 0x54))

#: The keywords of the synthetic sessions.
KEYWORDS = [
    bytes.fromhex("e47c5a"),
    bytes.fromhex("112233"),
    bytes.fromhex("8b12d7"),
    bytes.fromhex("010203"),
    bytes.fromhex("fedcba"),
    bytes.fromhex("00ff7f"),
]


def _dataset(codec) -> list[DatasetRow]:
    """Build a dataset whose counter replies follow ``codec``."""
    rows: list[DatasetRow] = []
    for index, keyword in enumerate(KEYWORDS):
        rows.append(
            DatasetRow(
                index=index,
                keyword=keyword,
                descriptor=encode_descriptor(DESCRIPTOR_PLAINTEXT, keyword),
                counter=codec(keyword),
                descriptor_ok=True,
            )
        )
    return rows


def _xor_kw0(keyword: bytes) -> bytes:
    """A codec of the shape the descriptor register uses."""
    return bytes(byte ^ keyword[0] for byte in PLAINTEXT)


def _nonlinear(keyword: bytes) -> bytes:
    """A codec that mixes the three keyword bytes in a way nothing explains."""
    key = (((keyword[0] ^ keyword[1]) * keyword[2]) + 0x5A) & 0xFF
    return bytes(byte ^ key for byte in PLAINTEXT)


# ------------------------------------------------------------- the machinery


def test_the_relative_key_cancels_the_plaintext() -> None:
    """The whole point of the analysis: the plaintext cancels out."""
    rows = _dataset(_nonlinear)
    report = analyse_counter(rows)

    finding = report.positions[0]
    reference = rows[0].keyword
    for row in rows:
        expected = _nonlinear(row.keyword)[0] ^ _nonlinear(reference)[0]
        assert finding.relative[row.keyword.hex()] == expected


def test_a_constant_reply_is_cracked() -> None:
    """A reply that never changes is its own plaintext."""
    rows = _dataset(lambda keyword: PLAINTEXT)
    report = analyse_counter(rows)

    assert report.cracked
    assert report.plaintext == PLAINTEXT
    assert report.counter_value == int.from_bytes(PLAINTEXT, "big")


def test_a_keyword_xor_codec_is_cracked() -> None:
    """The shape of the descriptor register must be recognised."""
    rows = _dataset(_xor_kw0)
    report = analyse_counter(rows)

    assert report.cracked
    assert report.plaintext == PLAINTEXT
    assert "kw[0]-repeated" in report.vector_formulas


def test_the_understood_positions_name_their_formula() -> None:
    rows = _dataset(_xor_kw0)
    report = analyse_counter(rows)

    assert all(finding.explained for finding in report.positions)
    assert all(finding.formula == "kw[0]" for finding in report.positions)


def test_a_nonlinear_codec_is_not_claimed_as_cracked() -> None:
    """Saying "not cracked" is a result, not a failure."""
    rows = _dataset(_nonlinear)
    report = analyse_counter(rows)

    assert not report.cracked
    assert report.plaintext is None
    assert "not cracked" in report.verdict


def test_the_verdict_names_the_number_of_understood_positions() -> None:
    report = analyse_counter(_dataset(_nonlinear))

    assert f"{len(report.positions)}" in report.verdict


def test_an_empty_dataset_is_reported_clearly() -> None:
    report = analyse_counter([])

    assert not report.cracked
    assert "empty" in report.verdict


def test_one_session_is_not_enough() -> None:
    """The plaintext only cancels out between two sessions."""
    report = analyse_counter(_dataset(_xor_kw0)[:1])

    assert not report.cracked
    assert "at least two sessions" in report.verdict


def test_rows_failing_the_oracle_are_dropped() -> None:
    """A half-open session would poison the analysis."""
    rows = _dataset(_xor_kw0)
    broken = DatasetRow(
        index=len(rows),
        keyword=bytes.fromhex("aabbcc"),
        descriptor=bytes(20),
        counter=bytes(20),
        descriptor_ok=False,
    )

    report = analyse_counter([*rows, broken])

    assert report.rows == len(rows) + 1
    assert report.good_rows == len(rows)
    assert report.descriptor_consistent is False


def test_the_report_counts_the_sessions() -> None:
    report = analyse_counter(_dataset(_xor_kw0))

    assert report.rows == len(KEYWORDS)
    assert report.good_rows == len(KEYWORDS)


# ----------------------------------------------------------------- candidates


def test_the_candidates_cover_the_keyword_bytes() -> None:
    names = [name for name, _ in candidate_word_formulas()]

    assert "kw[0]" in names
    assert "kw[1]" in names
    assert "kw[2]" in names
    assert "kw[0]^kw[1]" in names


def test_the_candidates_use_the_cipher_tables_when_a_method_is_given() -> None:
    method = database().method(3)
    assert method is not None

    names = [name for name, _ in candidate_word_formulas(method)]
    vectors = [name for name, _ in candidate_vector_formulas(method)]

    assert "bound[0]" in names
    assert "functor2-keystream" in vectors


def test_the_cipher_tables_are_not_used_without_a_method() -> None:
    names = [name for name, _ in candidate_word_formulas()]

    assert not any(name.startswith("bound[") for name in names)


@pytest.mark.parametrize(
    "codec",
    [_xor_kw0, _nonlinear],
)
def test_the_analysis_never_raises_on_a_synthetic_dataset(codec) -> None:
    report = analyse_counter(_dataset(codec))

    assert report.rows == len(KEYWORDS)
