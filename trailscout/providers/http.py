"""One shared HTTP client for the live providers.

The User-Agent names the app and its website, as the Overpass and Open-Meteo
usage policies ask (Overpass also rejects curl-style agents). Nothing that
identifies the person planning is ever sent. Tests swap the transport so no
request leaves the machine.

Usage:
    from trailscout.providers import http
    with http.client() as c:
        c.get("https://api.open-meteo.com/v1/forecast", params={...})
    http.set_transport(httpx.MockTransport(handler))   # in tests
"""

from __future__ import annotations

import httpx

USER_AGENT = "TrailScout/0.3 (+https://trailscout.fyi)"
_transport: httpx.BaseTransport | None = None


def set_transport(transport: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = transport


def client(timeout: float | httpx.Timeout = 30.0) -> httpx.Client:
    return httpx.Client(
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        transport=_transport,
        follow_redirects=True,
    )
