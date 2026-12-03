# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors
#
# The functor-2 / functor-3 obfuscation of the Canon maintenance protocol
# follows the reverse engineering published by Jesssullivan/canon-megatank-reset
# (Zlib for the code, CC-BY-4.0 for the documentation). The cipher tables
# themselves are imported from the CiRIP/ez-reset device catalogue
# (AGPL-3.0), like the rest of the Canon database. See NOTICE.md.

"""The obfuscation of the Canon maintenance protocol.

Canon does not put its maintenance frames on the wire in the clear: each
command is wrapped in a **functor-3 envelope** and then run through a
**functor-2 transform** seeded with the keyword the printer hands out at
every session.

This module is pure computation — no I/O, no device. It turns the cipher
tables of the catalogue into a working encoder, and it is checked against
the byte-exact frames the upstream project published for a real PIXMA G6020.

The vocabulary
--------------

``app frame``
    The frame as the vendor tool builds it: ``[cmd][arg_hi][arg_lo][operand]``.
    ``set_session`` is ``81 00 00 03``; a waste-row selector is
    ``85 00 00 10 07 7c``.

``envelope``
    The deterministic 20-byte functor-3 preamble: ``00 12 01 <cmd id>``,
    the 16 fixed bytes of an MSVC ``rand()`` sequence, then the function
    block of the command id.

``bound keyword``
    The 4-byte word that keys the transform: the catalogue's keyword codes,
    permuted by the keyword index and XORed with the live device keyword.

The two roles were the hard part of the upstream reverse engineering, and
they are easy to get backwards: the **envelope** is the subject of the
transform and the **bound keyword** is its seed. With that pairing, the
encoder reproduces the frames the vendor tool emits, byte for byte.

Only the **functor-3** path (the catalogue's method 3) is implemented here.
The older methods (1 and 2) use a different transform, whose
reverse engineering is not published; :func:`cipher_for` refuses them rather
than guessing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = [
    "CanonCipher",
    "CanonMethod",
    "FunctionBlock",
    "ShiftStep",
    "bind_keyword",
    "cipher_for",
    "envelope3",
    "functor2_keystream",
    "functor2_transform",
    "functor3_encrypt",
    "lcg16",
    "parse_hex_bytes",
]

#: The keyword is always a 4-byte word.
KEYWORD_LEN = 4

#: The functor-3 preamble is 4 header bytes plus 16 fixed bytes.
ENVELOPE_LEN = 20

#: The MSVC ``rand()`` constants the 16 fixed envelope bytes come from.
LCG_MUL = 0x343FD
LCG_ADD = 0x269EC3
LCG_SEED0 = 0x12345678

#: The three header bytes of the functor-3 envelope, before the command id.
ENVELOPE_PREFIX = (0x00, 0x12, 0x01)

#: The functor identifier of the encryption-3 transform.
FUNCTOR_ENCRYPTION_003 = 3

_HEX_TOKEN = re.compile(r"0x[0-9a-fA-F]+|\d+")


def parse_hex_bytes(spec: str) -> bytes:
    """Parse a ``'0x4D 0x49 0x53 0x00'`` byte specification."""
    if not spec:
        return b""
    out = bytearray()
    for token in _HEX_TOKEN.findall(spec):
        out.append(int(token, 0) & 0xFF)
    return bytes(out)


def lcg16(seed: int = LCG_SEED0, count: int = 16) -> bytes:
    """The 16 fixed envelope bytes.

    They are the high bytes of an MSVC ``rand()`` sequence started from a
    hard-coded seed, so the same 16 bytes come out on every platform.
    """
    out: list[int] = []
    state = seed
    for _ in range(count):
        state = (state * LCG_MUL + LCG_ADD) & 0xFFFFFFFF
        out.append((state >> 16) & 0xFF)
    return bytes(out)


@dataclass(frozen=True)
class ShiftStep:
    """One action of the shift program's little operator machine."""

    sign: str
    data: int


@dataclass(frozen=True)
class FunctionBlock:
    """One functor-3 function block, keyed by the command id.

    ``special`` is a flat list of ``(offset, value)`` pairs written over the
    envelope at ``envelope[4 + offset]``. ``indexes`` scatters the operand
    of the frame into the envelope at ``envelope[4 + offset]``.
    """

    code: int
    special: bytes = b""
    indexes: tuple[int, ...] = ()


@dataclass(frozen=True)
class CanonMethod:
    """The cipher tables of one catalogue method.

    A method is what the catalogue's ``<printers>`` rows call a *method*:
    a family of printers may have several, each covering a firmware range.
    """

    handler: int
    functor: int
    keyword_codes: bytes
    keyword_index: bytes
    keyword_value: bytes
    command_index: tuple[tuple[int, ...], ...] = ()
    command_codes: tuple[tuple[int, ...], ...] = ()
    command_shift: tuple[tuple[tuple[ShiftStep, ...], ...], ...] = ()
    functions: dict[int, FunctionBlock] = field(default_factory=dict)

    @property
    def is_encryption_3(self) -> bool:
        """Whether this method uses the functor-3 transform."""
        return self.functor == FUNCTOR_ENCRYPTION_003


def apply_shift_program(seed: int, steps: tuple[ShiftStep, ...]) -> int:
    """Evaluate one shift sub-program.

    The accumulator starts at the message seed and each action folds it:
    ``=`` sets, ``+ - * / % & | ^`` combine. Every operation is 32-bit.
    """
    acc = seed & 0xFFFFFFFF
    for step in steps:
        data = step.data & 0xFFFFFFFF
        if step.sign == "=":
            acc = data
        elif step.sign == "+":
            acc = (acc + data) & 0xFFFFFFFF
        elif step.sign == "-":
            acc = (acc - data) & 0xFFFFFFFF
        elif step.sign == "*":
            acc = (acc * data) & 0xFFFFFFFF
        elif step.sign == "/":
            acc = (acc // data) if data else 0
        elif step.sign == "%":
            acc = (acc % data) if data else 0
        elif step.sign == "&":
            acc &= data
        elif step.sign == "|":
            acc |= data
        elif step.sign == "^":
            acc ^= data
        else:
            raise ValueError(f"unknown operator sign {step.sign!r}")
    return acc & 0xFFFFFFFF


def build_shift_table(
    seed: int,
    shift_array: tuple[tuple[ShiftStep, ...], ...],
) -> tuple[int, ...]:
    """Build the per-position shift table of one ``command.shift`` array."""
    return tuple(apply_shift_program(seed, program) for program in shift_array)


def bind_keyword(method: CanonMethod, device_keyword: bytes) -> bytes:
    """Bind the live device keyword to the cipher.

    ``bound[i] = keyword_codes[keyword_index[i]] ^ device_keyword[keyword_index[i]]``

    Every session the printer hands out a different keyword, so every
    session produces a different keystream: a frame captured on one session
    is worthless on the next.
    """
    if len(device_keyword) != KEYWORD_LEN:
        raise ValueError(f"the device keyword must be {KEYWORD_LEN} bytes")
    if len(method.keyword_codes) != KEYWORD_LEN:
        raise ValueError("the keyword codes table must hold 4 bytes")
    if len(method.keyword_index) != KEYWORD_LEN:
        raise ValueError("the keyword index table must hold 4 bytes")

    out = bytearray(KEYWORD_LEN)
    for position in range(KEYWORD_LEN):
        source = method.keyword_index[position]
        out[position] = (method.keyword_codes[source] ^ device_keyword[source]) & 0xFF
    return bytes(out)


def seed_fold(buffer: bytes) -> int:
    """The big-endian fold of the buffer that seeds the transform.

    Only the keyword enters the seed: the envelope is the subject of the
    transform, not its seed.
    """
    seed = 0
    for byte in buffer:
        seed = (seed * 0x100 + byte) & 0xFFFFFFFF
    return seed


def _derive(
    method: CanonMethod,
    seed: int,
) -> tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...]]:
    """Select the tables of the seed and build its shift table."""
    if not method.command_index or not method.command_codes or not method.command_shift:
        raise ValueError("the method carries no cipher tables")

    index_array = method.command_index[seed % len(method.command_index)]
    codes_array = method.command_codes[seed % len(method.command_codes)]
    shift_array = method.command_shift[seed % len(method.command_shift)]
    shift_table = build_shift_table(seed, shift_array)
    return index_array, codes_array, shift_table


def functor2_transform(
    method: CanonMethod,
    subject: bytes,
    *,
    seed_source: bytes,
    send: bool = True,
) -> bytes:
    """The functor-2 transform.

    For every output position the transform picks a source position with
    the index table, a keystream byte with the codes table and a shift with
    the shift table, then combines the three.

    ``send=True`` enciphers the **envelope**; ``send=False`` deciphers a
    payload, and the payload is then the argument. The two are inverses of
    each other: what the sender wrote at position ``j`` comes back at
    position ``j``.
    """
    seed = seed_fold(seed_source)
    index_array, codes_array, shift_table = _derive(method, seed)
    size = len(subject)
    out = bytearray(size)
    for position in range(size):
        source = index_array[position % len(index_array)] % size
        code = codes_array[source % len(codes_array)]
        shift = shift_table[source % len(shift_table)]
        keystream = ((seed >> (shift & 0x1F)) ^ code) & 0xFF
        if send:
            out[position] = (subject[source] ^ keystream) & 0xFF
        else:
            out[source] = (subject[position] ^ keystream) & 0xFF
    return bytes(out)


def functor2_keystream(
    method: CanonMethod,
    *,
    seed_source: bytes,
) -> bytes:
    """The keystream the functor-2 transform uses, position by position.

    It is the part of the transform that does not depend on the subject:
    extracting it is what lets an analyst compare two replies without
    knowing what they decode to.
    """
    seed = seed_fold(seed_source)
    index_array, codes_array, shift_table = _derive(method, seed)
    size = len(index_array)
    out = bytearray(size)
    for position in range(size):
        source = index_array[position % len(index_array)] % size
        code = codes_array[source % len(codes_array)]
        shift = shift_table[source % len(shift_table)]
        out[position] = ((seed >> (shift & 0x1F)) ^ code) & 0xFF
    return bytes(out)


def envelope3(method: CanonMethod, app_frame: bytes) -> bytes:
    """The deterministic 20-byte functor-3 envelope of a frame."""
    if len(app_frame) < KEYWORD_LEN:
        raise ValueError("the command buffer is too small")

    command_id = app_frame[3]
    envelope = bytearray(ENVELOPE_PREFIX) + bytearray([command_id]) + bytearray(lcg16())

    block = method.functions.get(command_id)
    if block is not None:
        special = block.special
        for position in range(0, len(special) - 1, 2):
            offset = special[position]
            if 4 + offset < len(envelope):
                envelope[4 + offset] = special[position + 1] & 0xFF
        payload = app_frame[4:]
        for position, offset in enumerate(block.indexes):
            if position < len(payload) and 4 + offset < len(envelope):
                envelope[4 + offset] = payload[position]
    return bytes(envelope)


def functor3_encrypt(
    method: CanonMethod,
    app_frame: bytes,
    bound_keyword: bytes,
) -> bytes:
    """The enciphered functor-3 payload of an application frame.

    The envelope is the **subject** of the transform and the bound keyword
    is its **seed**. The result is 20 bytes, framed as
    ``85 00 00 || payload`` by the caller.
    """
    envelope = envelope3(method, app_frame)
    return functor2_transform(method, envelope, seed_source=bound_keyword, send=True)


class CanonCipher:
    """The encoder of one catalogue method.

    The cipher starts bound to the template's default keyword — the one the
    catalogue carries — which is what the session-open frame needs, since
    the live keyword is not known before the session is open. Reading the
    live keyword rebinds it.
    """

    def __init__(self, method: CanonMethod, device_keyword: bytes | None = None) -> None:
        if not method.is_encryption_3:
            raise ValueError(
                f"method {method.handler} uses the functor-{method.functor} transform, "
                "which is not reverse engineered. Only the functor-3 transform is "
                "implemented."
            )
        self.method = method
        self._bound = bind_keyword(method, device_keyword or method.keyword_value)

    @property
    def bound_keyword(self) -> bytes:
        """The 4-byte word that currently seeds the transform."""
        return self._bound

    def bind(self, device_keyword: bytes) -> bytes:
        """Rebind the cipher to a live device keyword."""
        self._bound = bind_keyword(self.method, device_keyword)
        return self._bound

    def bind_template(self) -> bytes:
        """Rebind the cipher to the catalogue's default keyword.

        The session-open frame is enciphered with the template default —
        the live keyword is not known before the session is open. So a
        cipher that was bound to a live keyword has to be put back on
        the template before the *next* session is opened.
        """
        self._bound = bind_keyword(self.method, self.method.keyword_value)
        return self._bound

    def encipher(self, app_frame: bytes) -> bytes:
        """Encipher an application frame into its 20-byte payload."""
        return functor3_encrypt(self.method, app_frame, self._bound)

    def frame(self, app_frame: bytes) -> bytes:
        """Encipher an application frame and frame it for the wire.

        The wire frame is the three-byte header of the application frame
        followed by the enciphered payload.
        """
        return bytes(app_frame[:3]) + self.encipher(app_frame)

    def decipher(self, payload: bytes) -> bytes:
        """Decipher a payload with the current bound keyword.

        The transform is its own inverse: the payload comes back as the
        envelope it was built from.
        """
        return functor2_transform(self.method, payload, seed_source=self._bound, send=False)


def cipher_for(method: CanonMethod, device_keyword: bytes | None = None) -> CanonCipher:
    """Build the encoder of a method, or refuse the ones not implemented."""
    return CanonCipher(method, device_keyword)
