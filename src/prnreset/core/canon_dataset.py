# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Collect the readback dataset the Canon counter analysis needs.

The absorber counter of a Canon printer lives in the register ``0x8c``,
whose reply is obfuscated with the **per-session keyword**. The obfuscation
has not been cracked: the keyword-XOR scheme of the descriptor register
``0x84`` does not extend to it, and its key schedule is nonlinear in all
three keyword bytes.

Cracking a codec needs **data**, and data needs a printer. This module is
the half that produces the data: it opens a series of read-only sessions
and records, for each one, the keyword the printer handed out and the two
replies that came back.

The sessions are **read-only**. The only frame that goes out is the
session open, which touches the printer's session state and not its
maintenance counters: no ``set_command`` is ever issued.

The format is the one the upstream project uses, so a dataset collected
here can be fed to the upstream analysis script and the other way round.
Each row is self-checking: the ``0x84`` reply is decoded with the known
codec and compared with the constant descriptor it is known to hold. A
row that fails that oracle is flagged, because a half-open session or a
mis-sliced keyword would poison the analysis silently.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from prnreset.core.canon_codec import (
    DESCRIPTOR_PLAINTEXT,
    DESCRIPTOR_REGISTER,
    decode_descriptor,
)
from prnreset.core.canon_db import database
from prnreset.core.canon_session import CanonSession
from prnreset.core.transport import ProtocolError

__all__ = [
    "DatasetRow",
    "collect_dataset",
    "dataset_document",
    "read_dataset",
    "write_dataset",
]

#: The length of the replies read for the keyword and the registers.
DEFAULT_READ_LENGTH = 64

#: The length of the descriptor reply.
DESCRIPTOR_LENGTH = 20

#: The length of the counter reply.
COUNTER_LENGTH = 20

#: The number of sessions a dataset should hold to be useful.
RECOMMENDED_SESSIONS = 40

#: The pause between two sessions, in seconds.
DEFAULT_PAUSE = 0.05


@dataclass(frozen=True)
class DatasetRow:
    """One read-only session.

    ``keyword`` is the live keyword the printer handed out, right-padded
    to three bytes. ``descriptor`` and ``counter`` are the raw replies of
    the registers ``0x84`` and ``0x8c``.
    """

    index: int
    keyword: bytes
    descriptor: bytes
    counter: bytes
    descriptor_ok: bool

    @property
    def decoded_descriptor(self) -> bytes:
        """The descriptor reply, decoded with the known codec."""
        return decode_descriptor(self.descriptor, self.keyword)

    def as_dict(self) -> dict[str, object]:
        """The row, in the format the upstream analysis expects."""
        return {
            "i": self.index,
            "kw": self.keyword.hex(),
            "r84": self.descriptor.hex(),
            "r8c": self.counter.hex(),
            "ok84": self.descriptor_ok,
        }


def collect_dataset(
    session: CanonSession,
    count: int,
    *,
    length: int = DEFAULT_READ_LENGTH,
    pause: float = DEFAULT_PAUSE,
) -> list[DatasetRow]:
    """Run ``count`` read-only sessions and record what they answer.

    The sessions are opened one after the other on the same connection:
    the printer hands out a **fresh keyword** at every session, and that
    freshness is exactly what the analysis needs.
    """
    if count <= 0:
        raise ValueError("a dataset needs at least one session")

    rows: list[DatasetRow] = []
    for index in range(count):
        session.open()
        keyword = session.read_keyword(length=length)
        descriptor = session.read_register(DESCRIPTOR_REGISTER, length=length)
        counter = session.read_register(0x8C, length=length)

        descriptor = descriptor[:DESCRIPTOR_LENGTH]
        counter = counter[:COUNTER_LENGTH]

        ok = False
        if len(descriptor) == DESCRIPTOR_LENGTH:
            try:
                ok = decode_descriptor(descriptor, keyword) == DESCRIPTOR_PLAINTEXT
            except ValueError:
                ok = False

        rows.append(
            DatasetRow(
                index=index,
                keyword=keyword[:3],
                descriptor=descriptor,
                counter=counter,
                descriptor_ok=ok,
            )
        )

        if pause > 0 and index < count - 1:
            time.sleep(pause)

    return rows


def dataset_document(rows: list[DatasetRow]) -> dict[str, object]:
    """The dataset, in the format the upstream analysis expects."""
    return {"rows": [row.as_dict() for row in rows]}


def write_dataset(path: Path, rows: list[DatasetRow]) -> None:
    """Write a dataset to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(dataset_document(rows), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def read_dataset(path: Path) -> list[DatasetRow]:
    """Read a dataset from disk.

    Both the upstream layout (``{"rows": [...]}``) and a bare list of
    rows are accepted.
    """
    document = json.loads(path.read_text(encoding="utf-8"))
    raw_rows = document["rows"] if isinstance(document, dict) else document

    rows: list[DatasetRow] = []
    for index, raw in enumerate(raw_rows):
        keyword = bytes.fromhex(raw["kw"])
        descriptor = bytes.fromhex(raw["r84"])
        counter = bytes.fromhex(raw.get("r8c", ""))
        ok = bool(raw.get("ok84", False))
        if not ok:
            # The oracle is cheap: re-run it rather than trust the flag.
            try:
                ok = (
                    len(descriptor) == DESCRIPTOR_LENGTH
                    and decode_descriptor(descriptor, keyword) == DESCRIPTOR_PLAINTEXT
                )
            except ValueError:
                ok = False
        rows.append(
            DatasetRow(
                index=int(raw.get("i", index)),
                keyword=keyword,
                descriptor=descriptor,
                counter=counter,
                descriptor_ok=ok,
            )
        )
    return rows


def default_dataset_path() -> Path:
    """Where a dataset is written when the caller does not say."""
    return Path("captures") / "canon-codec.json"


def method_for_series(series: str | None) -> tuple[int, str]:
    """The cipher method of a series, and its name.

    Without a series, the method 3 is assumed: it is the one 40 of the
    43 catalogue series use.
    """
    if not series:
        return 3, ""
    found = database().resolve(series)
    if found is None:
        raise ProtocolError(f"no Canon series matches {series!r}")
    if found.method is None:
        raise ProtocolError(f"the catalogue carries no cipher method for {found.name}")
    return found.method, found.name
