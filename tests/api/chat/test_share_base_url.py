"""A share link is handed to someone outside, so it is minted as an https address.

Behind a proxy that terminates TLS the request arrives over plain http, and request.base_url
believed it - so every link the app minted was http://. An assistant asked to read one refuses
it, and a messaging app will not build a preview card for it either.
"""

from __future__ import annotations

import os

from starlette.requests import Request

from app.user.chat.conversations import _share_base_url


def _request(headers: dict[str, str] | None = None, scheme: str = "http", host: str = "api.test") -> Request:
    raw_headers = [
        (name.lower().encode(), value.encode())
        for name, value in (headers or {}).items()
    ]

    if not any(name == b"host" for name, _ in raw_headers):
        raw_headers.append((b"host", host.encode()))

    return Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": scheme,
            "path": "/chat/threads/x/share",
            "query_string": b"",
            "headers": raw_headers,
            "server": (host, 80),
        }
    )


def test_a_plain_http_request_still_mints_an_https_link(monkeypatch):
    monkeypatch.delenv("INDOONE_SHARE_BASE_URL", raising=False)

    url = _share_base_url(_request(scheme="http"))

    assert url.startswith("https://"), url
    assert url.endswith("/share")


def test_a_forwarded_proto_is_believed(monkeypatch):
    monkeypatch.delenv("INDOONE_SHARE_BASE_URL", raising=False)

    url = _share_base_url(_request(headers={"x-forwarded-proto": "https"}, scheme="http"))

    assert url.startswith("https://")


def test_a_forwarded_host_is_used(monkeypatch):
    monkeypatch.delenv("INDOONE_SHARE_BASE_URL", raising=False)

    url = _share_base_url(
        _request(headers={"x-forwarded-proto": "https", "x-forwarded-host": "sankalp.example"})
    )

    assert url == "https://sankalp.example/share"


def test_the_configured_base_wins(monkeypatch):
    monkeypatch.setenv("INDOONE_SHARE_BASE_URL", "https://fixed.example/share/")

    url = _share_base_url(_request(scheme="http"))

    # trailing slash trimmed, and the request ignored entirely
    assert url == "https://fixed.example/share"
