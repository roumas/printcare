# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors
#
# The EPSON-CTRL over SNMP channel follows the protocol description
# published by the "epson-waste-reset" project
# (https://github.com/MAkcanca/epson-waste-reset), licensed under the
# European Union Public Licence 1.2. The frame encoding itself is
# implemented in ``prnreset/core/epson_ctrl.py``.

"""EPSON-CTRL over SNMP.

Epson exposes its vendor protocol on the network by encoding the command
frame into a dotted OID: each byte of the frame becomes one arc of the OID,
appended to the vendor base ``1.3.6.1.4.1.1248.1.2.2.44.1.1.2.1``. A plain
SNMP GET then performs the request and returns the answer as an
OctetString.

This is the channel that works without any service mode, without any
driver change and without any physical button: the printer only has to be
reachable on the network with SNMP enabled.

Two quirks are worth knowing:

* the answer is a **binary** frame that happens to be mostly printable, so
  it must never be decoded as text — this is why
  :meth:`prnreset.core.snmp.SnmpClient.get_octets` exists;
* some Epson firmwares only answer SNMPv1, so the transport falls back to
  v1 when v2c gets no answer.
"""

from __future__ import annotations

from prnreset.core.epson_ctrl import MODEL_NAME_OID, frame_to_oid
from prnreset.core.snmp import SnmpClient, SnmpError
from prnreset.core.transport import (
    DeviceNotFound,
    ProtocolError,
    Transport,
    TransportInfo,
)

__all__ = ["EpsonCtrlSnmpTransport"]


class EpsonCtrlSnmpTransport(Transport):
    """The ``EPSON-CTRL`` channel, over SNMP."""

    #: The channel carries the Epson vendor protocol, not PJL.
    supports_pjl = False

    def __init__(
        self,
        host: str,
        community: str = "public",
        port: int = 161,
        *,
        timeout: float = 3.0,
        info: TransportInfo | None = None,
    ) -> None:
        self.host = host
        self.community = community
        self.port = port
        self.timeout = timeout
        self._version = 2
        self.info = info or TransportInfo(
            kind="epson-snmp",
            identifier=f"{host}:{port}",
            description=f"EPSON-CTRL over SNMP ({host})",
        )

    # ------------------------------------------------------------ lifecycle

    def open(self) -> None:
        # SNMP is connectionless: there is nothing to open.
        return

    def close(self) -> None:
        return

    # -------------------------------------------------------------- traffic

    def write(self, data: bytes) -> int:
        raise ProtocolError(
            "the SNMP channel is request/response only: use exchange() to send an EPSON-CTRL frame"
        )

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        raise ProtocolError(
            "the SNMP channel is request/response only: use exchange() to send an EPSON-CTRL frame"
        )

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        """Send one EPSON-CTRL frame and return the printer's answer."""
        oid = frame_to_oid(data)
        answer = self._get_octets(oid)
        if answer is None:
            raise ProtocolError(
                "the printer did not answer the EPSON-CTRL request. Check that "
                "SNMP is enabled and that the community string is correct."
            )
        return answer

    # --------------------------------------------------------------- helpers

    def model_name(self) -> str:
        """Return the model name the printer reports over SNMP."""
        raw = self._get_octets(MODEL_NAME_OID)
        if raw is None:
            return ""
        return raw.decode("latin-1", errors="replace").strip()

    def _get_octets(self, oid: str) -> bytes | None:
        """GET an OID, retrying with SNMPv1 when v2c gets no answer."""
        last_error: SnmpError | None = None
        for version in (self._version, 1):
            client = SnmpClient(
                self.host,
                community=self.community,
                port=self.port,
                timeout=self.timeout,
                version=version,
            )
            try:
                value = client.get_octets(oid)
            except SnmpError as exc:
                last_error = exc
                continue
            if value is not None:
                self._version = version
                return value
            if version == 1:
                break
        if last_error is not None:
            raise last_error
        return None

    def probe(self) -> bool:
        """Return ``True`` when the printer answers on this host."""
        try:
            return self.model_name() != ""
        except (SnmpError, DeviceNotFound):
            return False
