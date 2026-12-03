# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors
#
# The readback codec was recovered by Jesssullivan/canon-megatank-reset
# (Zlib for the code, CC-BY-4.0 for the documentation) from a dataset of 40
# service-mode sessions on a real PIXMA G6020. See NOTICE.md.

"""The obfuscation of the Canon readback registers.

The service-mode status registers do not come back in the clear: each byte
is obfuscated with the **live session keyword**, which the printer hands
out at every session.

Two registers were observed on a PIXMA G6020:

``0x84``
    A **constant device/status descriptor**. Its decoded plaintext is
    byte-identical before and after a clear — it is not the counter. Its
    codec is a plain keyword-XOR stream, and it is **cracked**: the
    selection table and the constant plaintext below reproduce every
    captured reply byte for byte.

``0x8c``
    The **more likely counter register** — it varies independently — but
    its key schedule is nonlinear in all three keyword bytes and is
    **not cracked**. Its replies can be captured, not interpreted.

This module therefore decodes what can be decoded and says plainly what
cannot.
"""

from __future__ import annotations

__all__ = [
    "COUNTER_REGISTER",
    "DESCRIPTOR_KEYSEL",
    "DESCRIPTOR_PLAINTEXT",
    "DESCRIPTOR_REGISTER",
    "decode_descriptor",
    "encode_descriptor",
    "is_decodable",
]

#: The register that holds the constant device/status descriptor.
DESCRIPTOR_REGISTER = 0x84

#: The register that probably holds the absorber counter.
COUNTER_REGISTER = 0x8C

#: Which keyword byte XORs each position of the ``0x84`` reply.
#:
#: ``None`` marks a position that carries the plaintext byte unchanged.
DESCRIPTOR_KEYSEL: tuple[int | None, ...] = (
    1,
    None,
    2,
    0,
    2,
    1,
    0,
    None,
    1,
    None,
    2,
    2,
    0,
    0,
    1,
    None,
    2,
    1,
    0,
    None,
)

#: The constant 20-byte plaintext behind every ``0x84`` reply.
DESCRIPTOR_PLAINTEXT = bytes(
    [
        0x06,
        0x47,
        0x1A,
        0x0E,
        0x1B,
        0x01,
        0x02,
        0x54,
        0x07,
        0x59,
        0x12,
        0x07,
        0x1F,
        0x0B,
        0x08,
        0x52,
        0x12,
        0x01,
        0x01,
        0x4E,
    ]
)


def is_decodable(register: int) -> bool:
    """Whether the codec of a register is known."""
    return register == DESCRIPTOR_REGISTER


def encode_descriptor(plaintext: bytes, keyword: bytes) -> bytes:
    """Obfuscate a descriptor plaintext under the session keyword.

    XOR is its own inverse, so this is also the decoder.
    """
    if len(keyword) < 3:
        raise ValueError("the session keyword must hold at least 3 bytes")
    out = bytearray(len(plaintext))
    for position, byte in enumerate(plaintext):
        selection = DESCRIPTOR_KEYSEL[position % len(DESCRIPTOR_KEYSEL)]
        keystream = 0 if selection is None else keyword[selection]
        out[position] = byte ^ keystream
    return bytes(out)


def decode_descriptor(reply: bytes, keyword: bytes) -> bytes:
    """Deobfuscate a ``0x84`` reply with the session keyword."""
    return encode_descriptor(reply, keyword)
