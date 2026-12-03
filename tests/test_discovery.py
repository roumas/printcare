# SPDX-License-Identifier: AGPL-3.0-only
#
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the device discovery: the local networks and the probes."""

from __future__ import annotations

import pytest

from prnreset.core import discovery
from prnreset.core.discovery import _adapter_networks, local_subnets

#: The output of ``ipconfig`` on an English Windows.
ENGLISH_IPCONFIG = """
Windows IP Configuration

Ethernet adapter Ethernet:

   Media State . . . . . . . . . . . . : Media disconnected
   DNS Suffix  . . . . . . . . . . . . :

Wireless LAN adapter Wi-Fi:

   Connection-specific DNS Suffix  . : home
   IPv6 Address. . . . . . . . . . . . : 2a01:e0a:a68:8b70:fe5c:4cc6:5c9b:cbb6
   Link-local IPv6 Address . . . . . . : fe80::5126:426f:5afb:ad0a%6
   IPv4 Address. . . . . . . . . . . . : 192.168.0.25
   Subnet Mask . . . . . . . . . . . . : 255.255.255.0
   Default Gateway . . . . . . . . . . : fe80::72fc:8fff:fe51:c228%6
                                       192.168.0.254

Ethernet adapter Bluetooth Network Connection:

   Media State . . . . . . . . . . . . : Media disconnected

Ethernet adapter vEthernet (WSL (Hyper-V firewall)):

   Link-local IPv6 Address . . . . . . : fe80::54dc:66eb:e9a0:12c4%38
   IPv4 Address. . . . . . . . . . . . : 192.168.48.1
   Subnet Mask . . . . . . . . . . . . : 255.255.255.0
"""

#: The same, on a French Windows: the labels are translated, the
#: numbers are not.
FRENCH_IPCONFIG = """
Configuration IP de Windows

Carte Ethernet Ethernet :

   Statut du m\xe9dia. . . . . . . . . . . . . . : M\xe9dia d\xe9connect\xe9
   Suffixe DNS propre \xe0 la connexion. . . . . . :

Carte r\xe9seau sans fil Wi-Fi :

   Suffixe DNS propre \xe0 la connexion. . . : home
   Adresse IPv6. . . . . . . . . . . . . . : 2a01:e0a:a68:8b70:fe5c:4cc6:5c9b:cbb6
   Adresse IPv6 de liaison locale. . . . . . : fe80::5126:426f:5afb:ad0a%6
   Adresse IPv4. . . . . . . . . . . . . . . : 192.168.0.25
   Masque de sous-r\xe9seau. . . . . . . . . . . . . . : 255.255.255.0
   Passerelle par d\xe9faut. . . . . . . . . . . : fe80::72fc:8fff:fe51:c228%6
\t                               192.168.0.254

Carte Ethernet Connexion r\xe9seau Bluetooth :

   Statut du m\xe9dia. . . . . . . . . . . . . . : M\xe9dia d\xe9connect\xe9

Carte Ethernet vEthernet (WSL (Hyper-V firewall)) :

   Adresse IPv6 de liaison locale. . . . . . : fe80::54dc:66eb:e9a0:12c4%38
   Adresse IPv4. . . . . . . . . . . . . . . : 192.168.48.1
   Masque de sous-r\xe9seau. . . . . . . . . . . . . . : 255.255.255.0
"""

#: A machine whose only address is an automatic private one.
LINK_LOCAL_IPCONFIG = """
Ethernet adapter Ethernet:

   IPv4 Address. . . . . . . . . . . . : 169.254.12.34
   Subnet Mask . . . . . . . . . . . . : 255.255.0.0
"""

#: A machine on a /16: too big to be probed host by host.
HUGE_IPCONFIG = """
Ethernet adapter Ethernet:

   IPv4 Address. . . . . . . . . . . . : 10.0.0.5
   Subnet Mask . . . . . . . . . . . . : 255.255.0.0
"""


# ---------------------------------------------------------------- ipconfig


def test_the_english_labels_are_understood() -> None:
    pairs = _adapter_networks(ENGLISH_IPCONFIG)
    assert pairs == [("192.168.0.25", "255.255.255.0")]


def test_the_french_labels_are_understood() -> None:
    pairs = _adapter_networks(FRENCH_IPCONFIG)
    assert pairs == [("192.168.0.25", "255.255.255.0")]


def test_the_virtual_adapters_are_left_out() -> None:
    # The WSL adapter is a virtual network: there is no printer behind
    # it, and probing it would only waste time.
    names = " ".join(name for name, _ in _adapter_networks(ENGLISH_IPCONFIG))
    assert "WSL" not in names


def test_an_address_without_a_mask_is_ignored() -> None:
    pairs = _adapter_networks("Ethernet adapter Ethernet:\n   IPv4 Address. . . : 10.1.2.3\n")
    assert pairs == []


# ------------------------------------------------------------ local_subnets


def test_local_subnets_returns_the_local_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(discovery, "_read_ipconfig", lambda: ENGLISH_IPCONFIG)
    assert local_subnets() == ["192.168.0.0/24"]


def test_local_subnets_works_on_a_french_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(discovery, "_read_ipconfig", lambda: FRENCH_IPCONFIG)
    assert local_subnets() == ["192.168.0.0/24"]


def test_local_subnets_skips_the_link_local_addresses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(discovery, "_read_ipconfig", lambda: LINK_LOCAL_IPCONFIG)
    assert local_subnets() == []


def test_local_subnets_skips_the_networks_that_are_too_big(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(discovery, "_read_ipconfig", lambda: HUGE_IPCONFIG)
    assert local_subnets() == []


def test_local_subnets_is_empty_without_ipconfig(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(discovery, "_read_ipconfig", lambda: "")
    assert local_subnets() == []


# ------------------------------------------------------------------ probes


def test_the_scan_can_be_cancelled() -> None:
    # A cancelled scan stops probing: the hosts are not contacted.
    calls: list[str] = []

    def fake_probe(host: str, port: int = 9100, timeout: float = 1.5):
        calls.append(host)
        return None

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(discovery, "probe_host", fake_probe)
    try:
        found = discovery.discover_network(
            ["192.168.0.1", "192.168.0.2", "192.168.0.3"],
            cancel=lambda: True,
        )
    finally:
        monkeypatch.undo()

    assert found == []
    assert calls == []


# ------------------------------------------------------------ PJL safety


class _FakeSocket:
    """A socket that records what was sent and replays canned answers."""

    def __init__(self, answers: list[bytes]) -> None:
        self.answers = list(answers)
        self.sent: list[bytes] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc_info) -> bool:
        return False

    def settimeout(self, timeout: float) -> None:
        pass

    def sendall(self, data: bytes) -> None:
        self.sent.append(data)

    def recv(self, size: int) -> bytes:
        return self.answers.pop(0) if self.answers else b""


def test_an_epson_is_never_sent_a_pjl_request(monkeypatch: pytest.MonkeyPatch) -> None:
    # The Epson firmware has no PJL interpreter: port 9100 is print data,
    # so the identity request would come out of the printer on paper.
    opened: list[tuple] = []

    monkeypatch.setattr(
        discovery,
        "_snmp_description",
        lambda host, **kwargs: "EPSON Built-in 11b/g/n & 10/100 Print Server",
    )
    monkeypatch.setattr(
        discovery.socket,
        "create_connection",
        lambda *args, **kwargs: opened.append(args),
    )

    assert discovery.probe_host("192.168.0.40") is None
    assert opened == []


def test_an_unidentified_host_is_not_sent_a_pjl_request(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[tuple] = []

    monkeypatch.setattr(discovery, "_snmp_description", lambda host, **kwargs: "")
    monkeypatch.setattr(
        discovery.socket,
        "create_connection",
        lambda *args, **kwargs: opened.append(args),
    )

    assert discovery.probe_host("192.168.0.99") is None
    assert opened == []


def test_an_inkjet_family_is_refused_even_when_canon_is_in_the_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A Canon PIXMA would match the "canon" family: the inkjet marker
    # must win.
    opened: list[tuple] = []

    monkeypatch.setattr(
        discovery,
        "_snmp_description",
        lambda host, **kwargs: "Canon PIXMA G3411",
    )
    monkeypatch.setattr(
        discovery.socket,
        "create_connection",
        lambda *args, **kwargs: opened.append(args),
    )

    assert discovery.probe_host("192.168.0.50") is None
    assert opened == []


def test_a_known_laser_is_probed_and_identified(monkeypatch: pytest.MonkeyPatch) -> None:
    socket = _FakeSocket([b'@PJL INFO ID\r\n"Lexmark CX510de"\r\n', b""])
    monkeypatch.setattr(
        discovery,
        "_snmp_description",
        lambda host, **kwargs: "Lexmark CX510de version NH63.GM.N639 kernel 3.0.0 All-N-1",
    )
    monkeypatch.setattr(discovery.socket, "create_connection", lambda *a, **k: socket)

    device = discovery.probe_host("192.168.0.48")

    assert device is not None
    assert device.kind == "tcp"
    assert device.product == "Lexmark CX510de"
    assert socket.sent == [discovery.pjl.info_id()]


def test_an_explicit_probe_may_reach_an_unidentified_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    socket = _FakeSocket([b'@PJL INFO ID\r\n"Lexmark CX510de"\r\n', b""])
    monkeypatch.setattr(discovery, "_snmp_description", lambda host, **kwargs: "")
    monkeypatch.setattr(discovery.socket, "create_connection", lambda *a, **k: socket)

    assert discovery.probe_host("192.168.0.48") is None
    assert socket.sent == []

    device = discovery.probe_host("192.168.0.48", allow_unknown=True)

    assert device is not None
    assert socket.sent == [discovery.pjl.info_id()]
