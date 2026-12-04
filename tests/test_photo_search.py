# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Tests for the Wikimedia Commons photo search (offline)."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import pytest

from prnreset.core.fleet import Fleet
from prnreset.core.photo_search import (
    PhotoCandidate,
    PhotoSearchError,
    download_photo,
    search_photos,
    search_queries,
    web_search_url,
)

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


def _page(index: int, title: str, *, mime: str = "image/jpeg") -> dict:
    return {
        "index": index,
        "title": f"File:{title}",
        "imageinfo": [
            {
                "mime": mime,
                "thumburl": f"https://upload.example/{index}.jpg",
                "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{index}",
                "extmetadata": {
                    "Artist": {"value": "<a href='//x'>Jane &amp; Co</a>"},
                    "LicenseShortName": {"value": "CC BY-SA 4.0"},
                },
            }
        ],
    }


def _answer(*pages: dict) -> bytes:
    return json.dumps({"query": {"pages": {str(i): p for i, p in enumerate(pages)}}}).encode()


def test_queries_go_from_exact_model_to_brand() -> None:
    queries = search_queries("Epson", "ET-2750")
    assert queries[0] == 'intitle:"Epson" intitle:"ET-2750"'
    assert queries[1].startswith('intitle:"Epson ET"')
    assert queries[-1] == 'intitle:"Epson" intitle:printer'
    assert search_queries("", "") == []


def test_search_falls_back_and_keeps_the_brand_as_a_word() -> None:
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        query = parse_qs(urlparse(url).query)["gsrsearch"][0]
        asked.append(query)
        if "printer" not in query:
            return _answer()  # nothing for the exact model
        return _answer(
            _page(2, "Sayce Brothers Printers.jpg"),
            _page(1, "Brother MFC-J410 Printer.jpg"),
            _page(3, "Brother logo.svg", mime="image/svg+xml"),
        )

    found = search_photos("Brother", "MFC-J5330DW", fetch=fetch)

    assert len(asked) == 2
    assert [c.title for c in found] == ["Brother MFC-J410 Printer.jpg"]
    candidate = found[0]
    assert candidate.author == "Jane & Co"  # HTML removed
    assert "CC BY-SA 4.0" in candidate.credit
    assert "commons.wikimedia.org" in candidate.credit


def test_download_checks_it_is_a_picture() -> None:
    candidate = PhotoCandidate("x", "https://u/x.jpg", "https://p", "a", "l", "image/jpeg")
    assert download_photo(candidate, fetch=lambda _url: JPEG) == JPEG
    with pytest.raises(PhotoSearchError):
        download_photo(candidate, fetch=lambda _url: b"<html>error</html>")


def test_a_bad_answer_is_an_error() -> None:
    with pytest.raises(PhotoSearchError):
        search_photos("Epson", "ET-2750", fetch=lambda _url: b"not json")


def test_web_search_url_is_encoded() -> None:
    url = web_search_url("Epson", "ET 2750")
    assert url.startswith("https://duckduckgo.com/?q=Epson+ET+2750+imprimante")


def test_the_credit_is_kept_with_the_photo(tmp_path) -> None:
    fleet = Fleet(tmp_path)
    printer = fleet.register("Atelier", brand="epson", model="ET-2750")
    source = tmp_path / "found.jpg"
    source.write_bytes(JPEG)

    fleet.set_photo(printer, source, credit="Jane — CC BY-SA 4.0")
    assert fleet.get(printer.slug).photo_credit == "Jane — CC BY-SA 4.0"

    fleet.set_photo(printer, source)  # a picture of one's own: no credit
    assert fleet.get(printer.slug).photo_credit == ""
