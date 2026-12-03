# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Offline analysis of the Canon counter register codec.

The register ``0x8c`` holds the absorber counter, and its reply is
obfuscated with the per-session keyword. The obfuscation of the
descriptor register ``0x84`` is a plain keyword-XOR stream; the one of
``0x8c`` is not — it is nonlinear in all three keyword bytes, and no
per-byte XOR, addition or multiplication of a keyword byte explains it.

This module is the analysis that turns a captured dataset into an answer,
or into a better question. It works entirely offline: it reads a dataset
of sessions and never touches a printer.

The reasoning
-------------

Suppose the reply is a constant plaintext hidden under a key that depends
on the keyword:

    reply_s[i] = P[i] XOR g_i(keyword_s)

The plaintext ``P`` is unknown, but it **cancels out** when two sessions
are compared:

    reply_a[i] XOR reply_b[i] = g_i(keyword_a) XOR g_i(keyword_b)

So the *relative* key of every position can be computed without knowing
the plaintext at all. That table is the ground truth of the codec, and it
is what this module computes first. A family of candidate key schedules
is then tested against it.

The same cancellation works for a key schedule that permutes the
positions: a candidate that produces a whole 20-byte vector is checked
by recovering the plaintext from the first row and comparing every other
row against it.

If a candidate holds, the codec is cracked and the recovered plaintext is
the counter value. If none holds, the relative table is still published:
it is the raw material a human needs to recognise the schedule.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from prnreset.core.canon_cipher import (
    CanonMethod,
    bind_keyword,
    functor2_keystream,
    lcg16,
    seed_fold,
)
from prnreset.core.canon_codec import COUNTER_REGISTER, DESCRIPTOR_PLAINTEXT
from prnreset.core.canon_dataset import DatasetRow

__all__ = [
    "CrackReport",
    "PositionFinding",
    "analyse_counter",
    "candidate_vector_formulas",
    "candidate_word_formulas",
]

#: A key schedule that produces one byte per position.
WordFormula = tuple[str, Callable[[bytes], int]]

#: A key schedule that produces a whole reply vector.
VectorFormula = tuple[str, Callable[[bytes], bytes]]


# ---------------------------------------------------------------- the words


def _kw_byte(index: int) -> WordFormula:
    """One keyword byte, on its own."""

    def formula(kw: bytes) -> int:
        return kw[index % len(kw)]

    return f"kw[{index}]", formula


def _kw_pair(left: int, right: int, operator: str) -> WordFormula:
    """Two keyword bytes, combined."""

    def formula(kw: bytes) -> int:
        first = kw[left % len(kw)]
        second = kw[right % len(kw)]
        if operator == "^":
            return first ^ second
        if operator == "+":
            return (first + second) & 0xFF
        if operator == "-":
            return (first - second) & 0xFF
        return (first * second) & 0xFF

    return f"kw[{left}]{operator}kw[{right}]", formula


def _kw_all(operator: str) -> WordFormula:
    """The three keyword bytes, combined."""

    def formula(kw: bytes) -> int:
        first = kw[0 % len(kw)]
        second = kw[1 % len(kw)]
        third = kw[2 % len(kw)]
        if operator == "^":
            return first ^ second ^ third
        if operator == "+":
            return (first + second + third) & 0xFF
        return (first * second * third) & 0xFF

    return f"kw[0]{operator}kw[1]{operator}kw[2]", formula


def _kw_complement(index: int) -> WordFormula:
    """The complement of one keyword byte."""

    def formula(kw: bytes) -> int:
        return (~kw[index % len(kw)]) & 0xFF

    return f"~kw[{index}]", formula


def _kw_rotate(index: int, amount: int) -> WordFormula:
    """One keyword byte, rotated."""

    def formula(kw: bytes) -> int:
        byte = kw[index % len(kw)]
        return ((byte << amount) | (byte >> (8 - amount))) & 0xFF

    return f"rotate(kw[{index}],{amount})", formula


def _bound_byte(method: CanonMethod, index: int) -> WordFormula:
    """One byte of the bound keyword."""

    def formula(kw: bytes) -> int:
        bound = bind_keyword(method, kw)
        return bound[index % len(bound)]

    return f"bound[{index}]", formula


def _seed_byte(method: CanonMethod, index: int) -> WordFormula:
    """One byte of the fold the command cipher seeds itself with."""

    def formula(kw: bytes) -> int:
        seed = seed_fold(bind_keyword(method, kw))
        return (seed >> (8 * index)) & 0xFF

    return f"seed[{index}]", formula


def candidate_word_formulas(method: CanonMethod | None = None) -> list[WordFormula]:
    """The candidate key schedules that produce a single byte.

    They cover the shapes that were tried upstream — the keyword bytes
    alone, and their pairwise combinations — and add the ones the
    catalogue's own machinery suggests: the bound keyword and the fold
    the command cipher seeds itself with.
    """
    formulas: list[WordFormula] = []

    for index in range(3):
        formulas.append(_kw_byte(index))

    for left in range(3):
        for right in range(3):
            if left == right:
                continue
            for operator in ("^", "+", "-", "*"):
                formulas.append(_kw_pair(left, right, operator))

    for operator in ("^", "+", "*"):
        formulas.append(_kw_all(operator))

    formulas.append(_kw_complement(0))
    formulas.append(_kw_rotate(0, 1))

    if method is not None:
        for index in range(4):
            formulas.append(_bound_byte(method, index))
        for index in range(4):
            formulas.append(_seed_byte(method, index))

    return formulas


# --------------------------------------------------------------- the vectors


def _kw_repeated(index: int) -> VectorFormula:
    """One keyword byte, hidden under every position of the reply."""

    def formula(kw: bytes) -> bytes:
        return bytes([kw[index % len(kw)]]) * 20

    return f"kw[{index}]-repeated", formula


def _functor_keystream(method: CanonMethod) -> VectorFormula:
    """The keystream of the catalogue's own command cipher."""

    def formula(kw: bytes) -> bytes:
        bound = bind_keyword(method, kw)
        return functor2_keystream(method, seed_source=bound)

    return "functor2-keystream", formula


def _bound_repeated(method: CanonMethod) -> VectorFormula:
    """The bound keyword, repeated over the reply."""

    def formula(kw: bytes) -> bytes:
        bound = bind_keyword(method, kw)
        return (bound * 5)[:20]

    return "bound-repeated", formula


def candidate_vector_formulas(method: CanonMethod | None = None) -> list[VectorFormula]:
    """The candidate key schedules that produce a whole reply vector.

    They cover the constant reply, the pseudo-random streams a device
    would use to hide a constant plaintext, and — the interesting one —
    the keystream of the catalogue's own command cipher.
    """
    formulas: list[VectorFormula] = [
        ("constant", lambda kw: bytes(20)),
        (
            "msvc-rand(kw, little)",
            lambda kw: lcg16(seed=int.from_bytes(kw[:4].ljust(4, b"\x00"), "little")),
        ),
        (
            "msvc-rand(kw, big)",
            lambda kw: lcg16(seed=int.from_bytes(kw[:4].ljust(4, b"\x00"), "big")),
        ),
    ]

    # The shape of the descriptor register: one keyword byte hidden under
    # every position of the reply.
    for index in range(3):
        formulas.append(_kw_repeated(index))

    if method is not None:
        formulas.append(_functor_keystream(method))
        formulas.append(_bound_repeated(method))

    return formulas


# --------------------------------------------------------------- the report


@dataclass(frozen=True)
class PositionFinding:
    """What the analysis found at one position of the reply."""

    position: int
    #: Whether the position carries the same byte in every session.
    constant: bool
    #: The relative key of every session, keyed by its keyword.
    relative: dict[str, int] = field(default_factory=dict)
    #: The candidate that explains the position, when one does.
    formula: str | None = None

    @property
    def explained(self) -> bool:
        """Whether the position is fully understood."""
        return self.constant or self.formula is not None


@dataclass(frozen=True)
class CrackReport:
    """The verdict of the analysis."""

    #: How many sessions the dataset holds.
    rows: int
    #: How many of them pass the descriptor oracle.
    good_rows: int
    #: Whether the descriptor codec holds on every good row.
    descriptor_consistent: bool
    #: The findings, position by position.
    positions: tuple[PositionFinding, ...]
    #: The whole-vector candidates that hold.
    vector_formulas: tuple[str, ...]
    #: The recovered plaintext, when the codec was cracked.
    plaintext: bytes | None
    #: The verdict, in a sentence.
    verdict: str

    @property
    def cracked(self) -> bool:
        """Whether the codec was cracked."""
        return self.plaintext is not None

    @property
    def counter_value(self) -> int | None:
        """The counter, read as a big-endian integer."""
        if self.plaintext is None:
            return None
        return int.from_bytes(self.plaintext, "big")


# ----------------------------------------------------------------- the work


def _usable(rows: Iterable[DatasetRow]) -> list[DatasetRow]:
    """The rows that pass the descriptor oracle.

    A row whose ``0x84`` reply does not decode to the known constant
    means the session was not really open, or the keyword was mis-sliced.
    Such a row would poison the analysis, so it is dropped — and counted.
    """
    return [row for row in rows if row.descriptor_ok]


def _relative_table(rows: list[DatasetRow]) -> list[dict[str, int]]:
    """The relative key of every position, for every session.

    ``relative[row][i] = reply_row[i] XOR reply_reference[i]`` — the
    plaintext cancels out. The result is indexed by position first, then
    by the keyword of the session.
    """
    reference = rows[0].counter
    width = len(reference)
    return [
        {row.keyword.hex(): row.counter[i] ^ reference[i] for row in rows} for i in range(width)
    ]


def _formula_explains(
    formula: Callable[[bytes], int],
    rows: list[DatasetRow],
    column: dict[str, int],
) -> bool:
    """Whether a candidate explains one position."""
    reference = rows[0]
    expected = formula(reference.keyword)
    return all(
        ((formula(row.keyword) ^ expected) & 0xFF) == column[row.keyword.hex()] for row in rows
    )


def _vector_explains(
    formula: Callable[[bytes], bytes],
    rows: list[DatasetRow],
) -> bytes | None:
    """Whether a candidate explains the whole reply, and the plaintext.

    The plaintext is recovered from the first row and every other row is
    compared against it.
    """
    reference = rows[0]
    key = formula(reference.keyword)
    if len(key) < len(reference.counter):
        return None
    plaintext = bytes(reference.counter[i] ^ key[i] for i in range(len(reference.counter)))
    for row in rows[1:]:
        other = formula(row.keyword)
        if len(other) < len(row.counter):
            return None
        predicted = bytes(row.counter[i] ^ plaintext[i] for i in range(len(row.counter)))
        if predicted != other[: len(row.counter)]:
            return None
    return plaintext


def analyse_counter(
    rows: list[DatasetRow],
    method: CanonMethod | None = None,
) -> CrackReport:
    """Analyse the replies of the counter register.

    The analysis is offline: it reads a dataset of sessions and returns
    a verdict.
    """
    if not rows:
        return CrackReport(
            rows=0,
            good_rows=0,
            descriptor_consistent=False,
            positions=(),
            vector_formulas=(),
            plaintext=None,
            verdict="the dataset is empty",
        )

    usable = _usable(rows)
    descriptor_consistent = len(usable) == len(rows)

    if len(usable) < 2:
        return CrackReport(
            rows=len(rows),
            good_rows=len(usable),
            descriptor_consistent=descriptor_consistent,
            positions=(),
            vector_formulas=(),
            plaintext=None,
            verdict=(
                "not enough usable sessions: the counter codec needs at least "
                "two sessions whose descriptor reply decodes to the known value"
            ),
        )

    width = len(usable[0].counter)
    relative = _relative_table(usable)

    words = candidate_word_formulas(method)
    vectors = candidate_vector_formulas(method)

    findings: list[PositionFinding] = []
    for position in range(width):
        column = relative[position]
        constant = len(set(column.values())) == 1
        matched: str | None = None
        if not constant:
            for name, formula in words:
                if _formula_explains(formula, usable, column):
                    matched = name
                    break
        findings.append(
            PositionFinding(
                position=position,
                constant=constant,
                relative=column,
                formula=matched,
            )
        )

    vector_hits: list[str] = []
    plaintext: bytes | None = None
    for name, vector_formula in vectors:
        recovered = _vector_explains(vector_formula, usable)
        if recovered is not None:
            vector_hits.append(name)
            if plaintext is None:
                plaintext = recovered

    if plaintext is None and all(finding.explained for finding in findings):
        # Every position is understood on its own: the plaintext is
        # recovered from the reference row by cancelling the key out.
        table = dict(words)
        reference = usable[0]
        recovered_bytes = bytearray()
        for finding in findings:
            byte = reference.counter[finding.position]
            if finding.formula is not None:
                byte ^= table[finding.formula](reference.keyword) & 0xFF
            recovered_bytes.append(byte & 0xFF)
        plaintext = bytes(recovered_bytes)

    if plaintext is not None:
        verdict = (
            f"the codec is cracked: {len(vector_hits)} whole-vector candidate(s) "
            f"hold ({', '.join(vector_hits) or 'position-wise'}), and the counter "
            f"reads {int.from_bytes(plaintext, 'big')}"
        )
    else:
        explained = sum(1 for finding in findings if finding.explained)
        verdict = (
            f"the codec is not cracked: {explained}/{len(findings)} positions are "
            "understood by the tested candidates. The relative key table is the "
            "raw material to continue with."
        )

    return CrackReport(
        rows=len(rows),
        good_rows=len(usable),
        descriptor_consistent=descriptor_consistent,
        positions=tuple(findings),
        vector_formulas=tuple(vector_hits),
        plaintext=plaintext,
        verdict=verdict,
    )


def oracle_summary(rows: list[DatasetRow]) -> dict[str, int]:
    """How the dataset fares against the known descriptor codec."""
    good = sum(1 for row in rows if row.descriptor_ok)
    return {
        "rows": len(rows),
        "good": good,
        "bad": len(rows) - good,
        "descriptor_length": len(DESCRIPTOR_PLAINTEXT),
        "counter_register": COUNTER_REGISTER,
    }
