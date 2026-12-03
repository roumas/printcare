# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors
#
# The session handshake and the command roles follow the reverse engineering
# published by Jesssullivan/canon-megatank-reset (Zlib for the code,
# CC-BY-4.0 for the documentation). See NOTICE.md.

"""The Canon maintenance session — read-only.

The session is an ordered handshake. Recognising its *shape* is what lets
you talk to a model whose command bytes differ:

1. ``set_session`` — opens the session. The frame is enciphered with the
   template's default keyword, because the live keyword is not known before
   the session is open.
2. ``get_keyword`` — the printer answers with the live session keyword. It
   is fresh for every session, and it keys everything that follows.
3. the commands — enciphered with the live keyword.

Everything this module does is a **read**. The absorber counter cannot be
read back after a write (its register has a codec that is not cracked), and
this project requires a verified read-back after every write — so the write
path is not implemented, and :meth:`CanonSession.set_command` refuses
explicitly rather than leaving a trap for the next contributor.

What *is* implemented is enough to prove the transport works end to end:
open a session, read the live keyword, read the device descriptor register
and check that it decodes to the value it is known to have.
"""

from __future__ import annotations

from dataclasses import dataclass

from prnreset.core.canon_cipher import KEYWORD_LEN, CanonCipher
from prnreset.core.canon_codec import (
    COUNTER_REGISTER,
    DESCRIPTOR_PLAINTEXT,
    DESCRIPTOR_REGISTER,
    decode_descriptor,
    is_decodable,
)
from prnreset.core.canon_db import database
from prnreset.core.canon_usb import CanonicalVendorControl, vendor_get_setup, vendor_set_setup
from prnreset.core.transport import ProtocolError, TransportError

__all__ = [
    "CanonSession",
    "CanonWriteRefused",
    "DescriptorRead",
    "SessionProbe",
]

#: The length of the reply read for a keyword or a register.
DEFAULT_READ_LENGTH = 64

#: The shortest keyword the printer may answer with.
KEYWORD_MIN_LEN = 3


class CanonWriteRefused(TransportError):
    """The Canon write path is not implemented, on purpose.

    The absorber counter register has a codec that is not cracked, so the
    counter cannot be read back after a write. A reset this project cannot
    verify is a reset this project does not perform.
    """


@dataclass(frozen=True)
class DescriptorRead:
    """The answer of the device descriptor register."""

    raw: bytes
    decoded: bytes
    matches_known: bool


@dataclass(frozen=True)
class SessionProbe:
    """What a probe of the session found."""

    keyword: bytes
    bound_keyword: bytes
    descriptor: DescriptorRead | None
    version: bytes
    counter_raw: bytes | None


class CanonSession:
    """The maintenance session of one Canon printer.

    The transport is anything that can carry a vendor control transfer:
    :class:`prnreset.core.usbprint.UsbPrintTransport` on Windows, or a
    fake in the tests.
    """

    def __init__(
        self,
        control: CanonicalVendorControl,
        cipher: CanonCipher | None = None,
        *,
        commands: dict[str, bytes] | None = None,
    ) -> None:
        self._control = control
        self._cipher = cipher
        self._commands = commands if commands is not None else database().commands
        self._keyword = b""

    # ------------------------------------------------------------- internals

    def _command(self, name: str) -> bytes:
        frame = self._commands.get(name)
        if not frame:
            raise ProtocolError(f"the catalogue carries no {name!r} command")
        return frame

    @property
    def cipher(self) -> CanonCipher | None:
        """The encoder bound to the live keyword, once the session is open."""
        return self._cipher

    @property
    def keyword(self) -> bytes:
        """The live session keyword, once it has been read."""
        return self._keyword

    # ------------------------------------------------------------- the steps

    def open(self) -> None:
        """Open the session.

        This sends one enciphered ``set_session`` frame. It changes the
        state of the printer's session, **not** its maintenance counters:
        no EEPROM byte is written.

        The frame is enciphered with the catalogue's default keyword, so
        a cipher that was bound to the keyword of a previous session is
        put back on the default first: the live keyword is not known
        before the session is open.
        """
        frame = self._command("set_session")
        if self._cipher is not None:
            self._cipher.bind_template()
            frame = self._cipher.frame(frame)
        vendor_set_setup(frame)  # validates the length before touching the wire
        self._control.vendor_set(frame)

    def read_keyword(self, *, length: int = DEFAULT_READ_LENGTH) -> bytes:
        """Read the live session keyword and bind the cipher to it.

        The reply is right-padded with zeroes to the width of the cipher
        seed: the printer answers with three bytes on the models that were
        observed, and the transform takes a four-byte word.
        """
        header = self._command("get_keyword")
        vendor_get_setup(header, length=length)
        reply = self._control.vendor_get(header, length)
        if len(reply) < KEYWORD_MIN_LEN:
            raise ProtocolError(
                f"the printer answered {len(reply)} byte(s) to the keyword request: "
                "the session was never opened. Check the service-mode procedure."
            )
        self._keyword = bytes(reply[:KEYWORD_LEN]).ljust(KEYWORD_LEN, b"\x00")
        if self._cipher is not None:
            self._cipher.bind(self._keyword)
        return self._keyword

    def read_version(self, *, length: int = DEFAULT_READ_LENGTH) -> bytes:
        """Read the firmware version of the printer."""
        header = self._command("get_version")
        vendor_get_setup(header, length=length)
        return self._control.vendor_get(header, length)

    def read_register(self, code: int, *, length: int = DEFAULT_READ_LENGTH) -> bytes:
        """Read a status register, raw.

        The reply is obfuscated with the session keyword. Use
        :meth:`decode_register` to interpret it.
        """
        header = bytes([code, 0x00, 0x00])
        vendor_get_setup(header, length=length)
        return self._control.vendor_get(header, length)

    def decode_register(self, code: int, raw: bytes) -> bytes:
        """Interpret the reply of a register.

        Only the descriptor register has a known codec; the counter
        register does not, and saying so is better than returning noise.
        """
        if not is_decodable(code):
            raise ProtocolError(
                f"the codec of the register 0x{code:02x} is not known: the reply "
                "can be captured but not interpreted."
            )
        if not self._keyword:
            raise ProtocolError("the session keyword has not been read yet")
        return decode_descriptor(raw, self._keyword)

    def read_descriptor(self, *, length: int = DEFAULT_READ_LENGTH) -> DescriptorRead:
        """Read and decode the device descriptor register.

        The descriptor is a constant: its decoded value is known, so a
        mismatch tells the operator that the model is not the one the
        codec was recovered on.
        """
        raw = self.read_register(DESCRIPTOR_REGISTER, length=length)
        decoded = self.decode_register(DESCRIPTOR_REGISTER, raw)
        return DescriptorRead(
            raw=raw,
            decoded=decoded,
            matches_known=decoded == DESCRIPTOR_PLAINTEXT,
        )

    def read_counter_raw(self, *, length: int = DEFAULT_READ_LENGTH) -> bytes:
        """Capture the raw reply of the counter register.

        The codec is not cracked: the bytes can be collected for a later
        analysis, but they cannot be turned into a number.
        """
        return self.read_register(COUNTER_REGISTER, length=length)

    # ------------------------------------------------------------- the probe

    def probe(self, *, length: int = DEFAULT_READ_LENGTH) -> SessionProbe:
        """Open the session and read everything that can be read.

        The probe is what proves the transport works: it opens a session,
        reads the live keyword, reads the descriptor and checks it against
        the value it is known to have.
        """
        self.open()
        keyword = self.read_keyword(length=length)
        descriptor = self.read_descriptor(length=length)
        version = self.read_version(length=length)
        counter = self.read_counter_raw(length=length)
        return SessionProbe(
            keyword=keyword,
            bound_keyword=self._cipher.bound_keyword if self._cipher else b"",
            descriptor=descriptor,
            version=version,
            counter_raw=counter,
        )

    # ---------------------------------------------------------- the refusal

    def set_command(self, operand: bytes) -> None:
        """Refuse to write a maintenance command.

        This method exists to make the refusal explicit. The Canon write
        path is **not** implemented, on purpose: see
        :class:`CanonWriteRefused`.
        """
        raise CanonWriteRefused(
            "the Canon write path is not implemented. The absorber counter "
            "register has a codec that is not cracked, so the counter cannot "
            "be read back after a write, and this project requires a verified "
            "read-back before it considers a reset done. The session and the "
            "readback registers are implemented; the reset is not."
        )
