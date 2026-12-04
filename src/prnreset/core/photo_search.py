# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Find a photo of a printer model on Wikimedia Commons.

Commons only holds freely licensed pictures, each with its author and its
licence, so a picture found here can be kept in the printer folder and
printed on its technical sheet, with its credit. Pictures from
manufacturer sites or image search engines are not fetched: their reuse
is not granted. For those, the interface opens a web search in the browser
and the operator saves the picture by hand.

The network calls go through ``fetch`` (URL -> bytes), injectable so the
tests run offline.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote_plus

import httpx

__all__ = [
    "COMMONS_API",
    "PhotoCandidate",
    "PhotoSearchError",
    "download_photo",
    "search_photos",
    "search_queries",
    "web_search_url",
]

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
#: Wikimedia asks automated clients for a descriptive User-Agent.
USER_AGENT = "PrintCare/0.1 (printer maintenance tool; https://commons.wikimedia.org)"
#: Width of the pictures asked for: enough for the sheet, light to download.
THUMB_WIDTH = 800
#: A downloaded picture larger than this is refused.
MAX_DOWNLOAD_BYTES = 8 * 1024 * 1024
ACCEPTED_MIME = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}

Fetch = Callable[[str], bytes]


class PhotoSearchError(RuntimeError):
    """The search or the download failed (network, answer, size)."""


@dataclass(frozen=True)
class PhotoCandidate:
    title: str
    #: Scaled picture to download (``THUMB_WIDTH`` wide at most).
    image_url: str
    #: The description page on Commons, for the credit.
    page_url: str
    author: str
    license: str
    mime: str

    @property
    def suffix(self) -> str:
        return ACCEPTED_MIME.get(self.mime, ".jpg")

    @property
    def credit(self) -> str:
        """One line for the record and the sheet: author, licence, source."""
        parts = [self.author or "Auteur inconnu", self.license or "licence libre"]
        return f"{' — '.join(parts)} — Wikimedia Commons ({self.page_url})"


def _default_fetch(url: str) -> bytes:
    try:
        with httpx.Client(
            timeout=12.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}
        ) as client:
            response = client.get(url)
            response.raise_for_status()
            if len(response.content) > MAX_DOWNLOAD_BYTES:
                raise PhotoSearchError("the answer is too large")
            return response.content
    except httpx.HTTPError as exc:
        raise PhotoSearchError(str(exc) or exc.__class__.__name__) from exc


def _plain(text: str) -> str:
    """Commons metadata is HTML (links in the author): keep the text."""
    no_tags = re.sub(r"<[^>]+>", "", text or "")
    return re.sub(r"\s+", " ", html.unescape(no_tags)).strip()


def search_queries(brand: str, model: str) -> list[str]:
    """From the most to the least precise; empty parts are skipped.

    The words are searched in the file *titles*: a full-text search also
    matches the camera metadata, and every photo shot with an Epson
    scanner would come up. Then the model's series (``ET`` for
    ``ET-2750``), so a sister model is offered when the exact one is
    missing, and last any printer of the brand.
    """
    brand, model = brand.strip(), model.strip()
    queries = []
    if brand and model:
        queries.append(f'intitle:"{brand}" intitle:"{model}"')
        series = re.match(r"[A-Za-z]+", model)
        if series and series.group(0).lower() != brand.lower():
            queries.append(f'intitle:"{brand} {series.group(0)}" printer')
    elif model:
        queries.append(f'intitle:"{model}"')
    if brand:
        queries.append(f'intitle:"{brand}" intitle:printer')
    return list(dict.fromkeys(queries))


def _api_url(query: str, limit: int) -> str:
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrnamespace": "6",
        "gsrsearch": f"{query} filetype:bitmap",
        "gsrlimit": str(limit),
        "prop": "imageinfo",
        "iiprop": "url|mime|extmetadata",
        "iiurlwidth": str(THUMB_WIDTH),
        "iiextmetadatafilter": "Artist|LicenseShortName",
    }
    return COMMONS_API + "?" + "&".join(f"{k}={quote_plus(v)}" for k, v in params.items())


def _parse(payload: bytes) -> list[PhotoCandidate]:
    try:
        data = json.loads(payload)
    except ValueError as exc:
        raise PhotoSearchError("unreadable answer from Wikimedia Commons") from exc
    pages = (data.get("query") or {}).get("pages") or {}
    ordered = sorted(pages.values(), key=lambda page: page.get("index", 0))
    found = []
    for page in ordered:
        info = (page.get("imageinfo") or [{}])[0]
        mime = info.get("mime", "")
        url = info.get("thumburl") or info.get("url")
        if mime not in ACCEPTED_MIME or not url:
            continue
        meta = info.get("extmetadata") or {}
        found.append(
            PhotoCandidate(
                title=str(page.get("title", "")).removeprefix("File:"),
                image_url=url,
                page_url=info.get("descriptionurl", ""),
                author=_plain((meta.get("Artist") or {}).get("value", "")),
                license=_plain((meta.get("LicenseShortName") or {}).get("value", "")),
                mime=mime,
            )
        )
    return found


def search_photos(
    brand: str,
    model: str,
    *,
    query: str | None = None,
    limit: int = 12,
    fetch: Fetch | None = None,
) -> list[PhotoCandidate]:
    """Freely licensed photos of the model, the most precise query first.

    With ``query``, only that text is searched. Otherwise the queries of
    :func:`search_queries` are tried in turn until one gives results.
    """
    fetch = fetch or _default_fetch
    queries = [query.strip()] if query and query.strip() else search_queries(brand, model)
    for text in queries:
        found = _parse(fetch(_api_url(text, limit)))
        if brand.strip() and not query:
            # "Brother" also matches "Sayce Brothers Printers": keep the
            # titles that name the brand as a word.
            word = re.compile(rf"\b{re.escape(brand.strip())}\b", re.IGNORECASE)
            found = [c for c in found if word.search(c.title)]
        if found:
            return found[:limit]
    return []


def download_photo(candidate: PhotoCandidate, *, fetch: Fetch | None = None) -> bytes:
    """The picture's bytes, checked to be a picture of a sensible size."""
    data = (fetch or _default_fetch)(candidate.image_url)
    if not data or len(data) > MAX_DOWNLOAD_BYTES:
        raise PhotoSearchError("the picture is empty or too large")
    signatures = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF")
    if not data.startswith(signatures):
        raise PhotoSearchError("the answer is not a picture")
    return data


def web_search_url(brand: str, model: str) -> str:
    """An image search in the browser, for when Commons has nothing."""
    terms = " ".join(p for p in (brand.strip(), model.strip(), "imprimante") if p)
    return f"https://duckduckgo.com/?q={quote_plus(terms)}&iax=images&ia=images"
