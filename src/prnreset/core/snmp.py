# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Minimal SNMP client.

Why not pysnmp? Two reasons: the dependency tree is heavy for an application
that only needs GET operations, and pysnmp's asyncio API has changed shape
across releases, which would break a small personal project on every upgrade.

This implementation covers exactly what a printer needs:

* ``GET`` of a single OID or a list of OIDs,
* ``GETNEXT`` for walking a table (used for the Printer MIB marker tables),
* decoding of the value types printers actually return
  (Integer, OctetString, Counter32, Gauge32, TimeTicks, Counter64, Opaque).

Both community-based versions are supported: ``v2c`` (``version=2``) and
``v1`` (``version=1``). A few printer firmwares answer only v1 — the Epson
inkjets, for instance — so the version is a parameter and not a constant.
SNMPv3 with authentication is out of scope: it would require a crypto stack
and the target devices rarely offer it.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass

from prnreset.core.transport import ProtocolError, Transport, TransportInfo

__all__ = [
    "SYS_DESCR_OID",
    "SnmpClient",
    "SnmpError",
    "SnmpTransport",
    "SnmpVarBind",
    "bytes_to_oid",
    "oid_to_bytes",
]

#: The description of the device, the one object every SNMP agent has.
SYS_DESCR_OID = "1.3.6.1.2.1.1.1.0"


class SnmpError(Exception):
    """Raised on malformed responses or transport failures."""


# --------------------------------------------------------------------- BER

_OID_TAG = 0x06
_INTEGER_TAG = 0x02
_OCTET_STRING_TAG = 0x04
_NULL_TAG = 0x05
_COUNTER32_TAG = 0x41
_GAUGE32_TAG = 0x42
_TIMETICKS_TAG = 0x43
_OPAQUE_TAG = 0x44
_COUNTER64_TAG = 0x46
_IPADDRESS_TAG = 0x40
_NO_SUCH_OBJECT_TAG = 0x80
_NO_SUCH_INSTANCE_TAG = 0x81
_END_OF_MIB_TAG = 0x82


def _encode_length(length: int) -> bytes:
    if length < 0x80:
        return bytes([length])
    encoded = b""
    while length:
        encoded = bytes([length & 0xFF]) + encoded
        length >>= 8
    return bytes([0x80 | len(encoded)]) + encoded


def _encode_tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _encode_length(len(value)) + value


def _encode_integer(value: int) -> bytes:
    if value == 0:
        return _encode_tlv(_INTEGER_TAG, b"\x00")
    length = (value.bit_length() + 8) // 8
    return _encode_tlv(_INTEGER_TAG, value.to_bytes(length, "big", signed=True))


def _encode_signed_integer(value: int) -> bytes:
    length = 1
    while not (-(1 << (length * 8 - 1)) <= value < (1 << (length * 8 - 1))):
        length += 1
    return _encode_tlv(_INTEGER_TAG, value.to_bytes(length, "big", signed=True))


def _encode_octet_string(value: bytes) -> bytes:
    return _encode_tlv(_OCTET_STRING_TAG, value)


def oid_to_bytes(oid: str) -> bytes:
    """Encode a dotted OID string into BER content bytes."""
    parts = [int(p) for p in oid.strip(".").split(".")]
    if len(parts) < 2:
        raise SnmpError(f"invalid OID: {oid!r}")
    if parts[0] > 2 or (parts[0] < 2 and parts[1] > 39):
        raise SnmpError(f"invalid OID prefix: {oid!r}")
    body = bytearray()
    body.append(parts[0] * 40 + parts[1])
    for part in parts[2:]:
        if part < 0:
            raise SnmpError(f"invalid OID arc: {oid!r}")
        chunk = bytearray()
        chunk.append(part & 0x7F)
        part >>= 7
        while part:
            chunk.append((part & 0x7F) | 0x80)
            part >>= 7
        body.extend(reversed(chunk))
    return bytes(body)


def bytes_to_oid(data: bytes) -> str:
    """Decode BER content bytes into a dotted OID string."""
    if not data:
        raise SnmpError("empty OID")
    first = data[0]
    if first < 40:
        head = [0, first]
    elif first < 80:
        head = [1, first - 40]
    else:
        head = [2, first - 80]
    arcs = head
    value = 0
    for byte in data[1:]:
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            arcs.append(value)
            value = 0
    return ".".join(str(a) for a in arcs)


def _decode_length(data: bytes, offset: int) -> tuple[int, int]:
    if offset >= len(data):
        raise SnmpError("truncated BER length")
    first = data[offset]
    offset += 1
    if first < 0x80:
        return first, offset
    count = first & 0x7F
    if count == 0 or offset + count > len(data):
        raise SnmpError("invalid BER length")
    length = int.from_bytes(data[offset : offset + count], "big")
    return length, offset + count


def _decode_tlv(data: bytes, offset: int) -> tuple[int, bytes, int]:
    if offset >= len(data):
        raise SnmpError("truncated BER element")
    tag = data[offset]
    offset += 1
    length, offset = _decode_length(data, offset)
    if offset + length > len(data):
        raise SnmpError("truncated BER value")
    return tag, data[offset : offset + length], offset + length


def _decode_value(tag: int, value: bytes) -> object:
    if tag == _INTEGER_TAG:
        return int.from_bytes(value, "big", signed=True) if value else 0
    if tag == _OCTET_STRING_TAG:
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value
    if tag == _NULL_TAG:
        return None
    if tag in (_COUNTER32_TAG, _GAUGE32_TAG, _TIMETICKS_TAG, _COUNTER64_TAG):
        return int.from_bytes(value, "big")
    if tag == _IPADDRESS_TAG:
        return socket.inet_ntoa(value) if len(value) == 4 else value.hex()
    if tag == _OPAQUE_TAG:
        return value
    if tag in (_NO_SUCH_OBJECT_TAG, _NO_SUCH_INSTANCE_TAG, _END_OF_MIB_TAG):
        return None
    return value


@dataclass(frozen=True)
class SnmpVarBind:
    oid: str
    value: object
    #: Undecoded content of an OctetString, kept verbatim.
    #:
    #: ``value`` tries to decode octet strings as UTF-8 because most MIB
    #: objects are human-readable text. The Epson ``EPSON-CTRL`` channel is
    #: the opposite: its answers are binary frames that happen to be mostly
    #: printable, so decoding them as text would corrupt them. ``raw`` keeps
    #: the bytes exactly as they came off the wire.
    raw: bytes = b""

    @property
    def is_none(self) -> bool:
        return self.value is None


class SnmpClient:
    """Blocking SNMPv2c client.

    ``version`` selects the protocol version sent on the wire: ``2`` for
    SNMPv2c (the default) and ``1`` for SNMPv1. A few printer firmwares
    only answer v1, so the Epson channel retries with v1 when v2c fails.
    """

    def __init__(
        self,
        host: str,
        community: str = "public",
        port: int = 161,
        timeout: float = 3.0,
        version: int = 2,
    ):
        self.host = host
        self.community = community
        self.port = port
        self.timeout = timeout
        self.version = version
        self._request_id = 0x100000 & 0x7FFFFFFF

    def _next_request_id(self) -> int:
        self._request_id = (self._request_id + 1) & 0x7FFFFFFF
        return self._request_id

    def _build_request(self, oids: list[str], request_type: int) -> bytes:
        request_id = self._next_request_id()
        varbinds = b"".join(
            _encode_tlv(
                0x30,
                _encode_tlv(_OID_TAG, oid_to_bytes(oid)) + _encode_tlv(_NULL_TAG, b""),
            )
            for oid in oids
        )
        pdu = (
            _encode_signed_integer(request_id)
            + _encode_signed_integer(0)
            + _encode_signed_integer(0)
            + _encode_tlv(0x30, varbinds)
        )
        body = (
            # The version field of the message is *not* the same number as
            # the ``version`` argument: SNMPv1 is 0 and SNMPv2c is 1.
            _encode_signed_integer(self.version - 1)
            + _encode_octet_string(self.community.encode("utf-8"))
            + _encode_tlv(request_type, pdu)
        )
        return _encode_tlv(0x30, body)

    def _parse_response(self, data: bytes) -> list[SnmpVarBind]:
        tag, body, _ = _decode_tlv(data, 0)
        if tag != 0x30:
            raise SnmpError(f"unexpected SNMP message tag 0x{tag:02X}")
        offset = 0
        vtag, version_raw, offset = _decode_tlv(body, offset)
        if vtag != _INTEGER_TAG:
            raise SnmpError("missing SNMP version")
        version = int.from_bytes(version_raw, "big") if version_raw else 0
        if version not in (0, 1):
            raise SnmpError(f"unexpected SNMP version {version} (only v1 and v2c are supported)")
        _, _community, offset = _decode_tlv(body, offset)
        pdu_tag, pdu, offset = _decode_tlv(body, offset)
        if pdu_tag not in (0xA2, 0xA0):  # Response or GetRequest echo
            raise SnmpError(f"unexpected SNMP PDU tag 0x{pdu_tag:02X}")
        poff = 0
        # PDU layout: request-id, error-status, error-index, varbind-list.
        _, _request_id, poff = _decode_tlv(pdu, poff)
        if pdu_tag == 0xA2:
            _, error_status_raw, poff = _decode_tlv(pdu, poff)
            _, error_index_raw, poff = _decode_tlv(pdu, poff)
            status = int.from_bytes(error_status_raw, "big") if error_status_raw else 0
            index = int.from_bytes(error_index_raw, "big") if error_index_raw else 0
            if status != 0:
                raise SnmpError(f"SNMP error status {status} at index {index}")
        _, varbind_list, _ = _decode_tlv(pdu, poff)
        results: list[SnmpVarBind] = []
        voff = 0
        while voff < len(varbind_list):
            _, vb, voff = _decode_tlv(varbind_list, voff)
            boff = 0
            _, oid_bytes, boff = _decode_tlv(vb, boff)
            value_tag, value_content, _ = _decode_tlv(vb, boff)
            results.append(
                SnmpVarBind(
                    oid=bytes_to_oid(oid_bytes),
                    value=_decode_value(value_tag, value_content),
                    raw=value_content if value_tag == _OCTET_STRING_TAG else b"",
                )
            )
        return results

    def _request(self, oids: list[str], request_type: int) -> list[SnmpVarBind]:
        packet = self._build_request(oids, request_type)
        # SNMP runs over UDP, not TCP.
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(self.timeout)
            sock.sendto(packet, (self.host, self.port))
            try:
                data, _addr = sock.recvfrom(65535)
            except TimeoutError as exc:
                raise SnmpError(f"timeout waiting for SNMP response from {self.host}") from exc
        except OSError as exc:
            raise SnmpError(f"SNMP transport error for {self.host}:{self.port}: {exc}") from exc
        finally:
            sock.close()
        if not data:
            raise SnmpError("empty SNMP response")
        return self._parse_response(data)

    def get(self, oid: str) -> SnmpVarBind | None:
        """GET a single OID. Returns ``None`` when the OID does not exist."""
        bindings = self._request([oid], 0xA0)
        if not bindings:
            return None
        return bindings[0]

    def get_octets(self, oid: str) -> bytes | None:
        """GET a single OID and return its value as raw bytes.

        This is the accessor to use for binary payloads: the EPSON-CTRL
        answers carried over SNMP are byte strings that must not be decoded
        as text. ``None`` is returned when the OID is absent.
        """
        binding = self.get(oid)
        if binding is None or binding.is_none:
            return None
        if binding.raw:
            return binding.raw
        if isinstance(binding.value, bytes):
            return binding.value
        if isinstance(binding.value, str):
            return binding.value.encode("utf-8", errors="surrogateescape")
        return None

    def get_many(self, oids: list[str]) -> list[SnmpVarBind]:
        """GET several OIDs in one round trip."""
        if not oids:
            return []
        return self._request(oids, 0xA0)

    def get_next(self, oid: str) -> SnmpVarBind | None:
        """GETNEXT, used to walk a table."""
        bindings = self._request([oid], 0xA1)
        if not bindings:
            return None
        return bindings[0]

    def walk(self, root: str, limit: int = 64) -> list[SnmpVarBind]:
        """Walk a subtree using successive GETNEXT calls."""
        results: list[SnmpVarBind] = []
        current = root
        for _ in range(limit):
            binding = self.get_next(current)
            if binding is None or binding.is_none:
                break
            if not binding.oid.startswith(root):
                break
            results.append(binding)
            current = binding.oid
        return results


class SnmpTransport(Transport):
    """The standard SNMP channel, for the printers that speak the MIB.

    This is the transport of the laser printers whose consumables are
    described by the **Printer MIB** (RFC 2790 / RFC 3805). It is a
    request/response channel: the counters are read with SNMP GETs, not
    with a byte stream, so the stream interface of :class:`Transport` is
    refused.
    """

    #: SNMP carries OIDs, not PJL.
    supports_pjl = False

    def __init__(
        self,
        host: str,
        community: str = "public",
        port: int = 161,
        *,
        timeout: float = 3.0,
        version: int = 2,
        info: TransportInfo | None = None,
    ) -> None:
        self.host = host
        self.community = community
        self.port = port
        self.timeout = timeout
        self.version = version
        self.info = info or TransportInfo(
            kind="snmp",
            identifier=f"{host}:{port}",
            description=f"SNMP ({host})",
        )

    # ------------------------------------------------------------ lifecycle

    def open(self) -> None:
        # SNMP is connectionless: there is nothing to open.
        return

    def close(self) -> None:
        return

    # --------------------------------------------------------------- traffic

    def write(self, data: bytes) -> int:
        raise ProtocolError("the SNMP channel is request/response only: use GET on an OID")

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        raise ProtocolError("the SNMP channel is request/response only: use GET on an OID")

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        raise ProtocolError("the SNMP channel is request/response only: use GET on an OID")

    # --------------------------------------------------------------- helpers

    @property
    def client(self) -> SnmpClient:
        return SnmpClient(
            self.host,
            community=self.community,
            port=self.port,
            timeout=self.timeout,
            version=self.version,
        )

    def model_name(self) -> str:
        """The description the printer reports about itself.

        ``sysDescr`` is the only object every SNMP agent implements, and
        the manufacturers put the model name in it.
        """
        value = self._get_octets(SYS_DESCR_OID)
        if not value:
            return ""
        return value.decode("latin-1", errors="replace").strip()

    def _get_octets(self, oid: str) -> bytes | None:
        """GET an OID, retrying in SNMPv1 when v2c gets no answer.

        A few printer firmwares answer only v1 — the Epson inkjets, for
        instance — and a silent v2c GET looks exactly like a printer that
        is switched off.
        """
        last_error: SnmpError | None = None
        for version in (self.version, 1):
            client = SnmpClient(
                self.host,
                community=self.community,
                port=self.port,
                timeout=self.timeout,
                version=version,
            )
            try:
                return client.get_octets(oid)
            except SnmpError as exc:
                last_error = exc
        if last_error is not None:
            raise last_error
        return None
