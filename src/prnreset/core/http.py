# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""HTTP transport for printers with an embedded web interface.

Covers Brother, Canon, Epson, Kyocera, Konica Minolta, Ricoh, Xerox and most
networked laser printers. The embedded interfaces are slow and often use
non-standard authentication, hence the generous timeout and the optional
self-signed certificate tolerance.
"""

from __future__ import annotations

import contextlib
import time
from typing import Any
from urllib.parse import urljoin

import httpx

from prnreset.core.transport import (
    AccessDenied,
    DeviceNotFound,
    ProtocolError,
    Transport,
    TransportInfo,
)

__all__ = ["HttpSession", "HttpTransport"]


class HttpSession:
    """Thin wrapper around ``httpx.Client`` with printer-friendly defaults."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 8.0,
        verify: bool = False,
        auth: tuple[str, str] | None = None,
        cookies: dict[str, str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.timeout = timeout
        self.verify = verify
        self.auth = auth
        self.cookies = cookies or {}
        self._client: httpx.Client | None = None

    def open(self) -> None:
        if self._client is not None:
            return
        try:
            self._client = httpx.Client(
                base_url=self.base_url,
                timeout=self.timeout,
                verify=self.verify,
                auth=self.auth,
                cookies=self.cookies,
                follow_redirects=True,
                headers={"User-Agent": "prnreset/0.1 (+right-to-repair)"},
            )
        except Exception as exc:
            raise DeviceNotFound(f"cannot create HTTP client for {self.base_url}: {exc}") from exc

    def close(self) -> None:
        if self._client is not None:
            with contextlib.suppress(Exception):
                self._client.close()
        self._client = None

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self.open()
        assert self._client is not None
        return self._client

    def get(self, path: str) -> httpx.Response:
        url = urljoin(self.base_url, path.lstrip("/"))
        try:
            response = self.client.get(url)
        except httpx.ConnectError as exc:
            raise DeviceNotFound(f"cannot reach {url}: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise ProtocolError(f"timeout requesting {url}") from exc
        except httpx.HTTPError as exc:
            raise ProtocolError(f"HTTP error on {url}: {exc}") from exc
        if response.status_code in (401, 403):
            raise AccessDenied(f"access denied on {url} (HTTP {response.status_code})")
        if response.status_code >= 400:
            raise ProtocolError(f"HTTP {response.status_code} on {url}")
        return response

    def post(self, path: str, data: dict[str, Any] | None = None) -> httpx.Response:
        url = urljoin(self.base_url, path.lstrip("/"))
        try:
            response = self.client.post(url, data=data)
        except httpx.ConnectError as exc:
            raise DeviceNotFound(f"cannot reach {url}: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ProtocolError(f"HTTP error on {url}: {exc}") from exc
        if response.status_code in (401, 403):
            raise AccessDenied(f"access denied on {url} (HTTP {response.status_code})")
        return response

    def text(self, path: str) -> str:
        return self.get(path).text


class HttpTransport(Transport):
    """Adapter exposing the embedded web interface as a byte channel.

    Reads are performed by fetching a path and returning the body. Writes are
    performed by POSTing raw bytes. This lets a driver reuse the generic
    request/response helpers even on HTTP-only printers.
    """

    def __init__(
        self,
        base_url: str,
        *,
        read_path: str = "/",
        write_path: str | None = None,
        timeout: float = 8.0,
        verify: bool = False,
        auth: tuple[str, str] | None = None,
        info: TransportInfo | None = None,
    ) -> None:
        self.session = HttpSession(base_url, timeout=timeout, verify=verify, auth=auth)
        self.read_path = read_path
        self.write_path = write_path
        self.info = info or TransportInfo(
            kind="http",
            identifier=base_url,
            description=f"HTTP {base_url}",
        )
        self._pending = b""

    #: A web server does not speak PJL.
    supports_pjl = False

    def open(self) -> None:
        self.session.open()

    def close(self) -> None:
        self.session.close()

    def write(self, data: bytes) -> int:
        if self.write_path is None:
            raise ProtocolError("this HTTP transport is read-only")
        response = self.session.post(self.write_path, data={"payload": data.decode("latin-1")})
        return len(data) if response.status_code < 400 else 0

    def read(self, size: int = 4096, timeout: float = 1.0) -> bytes:
        if not self._pending:
            self._pending = self.session.get(self.read_path).content
        if not self._pending:
            return b""
        chunk, self._pending = self._pending[:size], self._pending[size:]
        return chunk

    def exchange(self, data: bytes, *, timeout: float = 2.0, settle: float = 0.15) -> bytes:
        if self.write_path is not None and data:
            self.write(data)
            time.sleep(settle)
        return self.read(timeout=timeout)
