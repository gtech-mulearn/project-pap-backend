"""Which address the sign-in limit counts against."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from django.core.cache import cache
from django.test import Client

from pap.accounts.throttles import SignInRateThrottle, _connection, client_address


@pytest.mark.parametrize(
    ("meta", "expected"),
    [
        (
            {
                "HTTP_CF_CONNECTING_IP": "203.0.113.7",
                "HTTP_X_FORWARDED_FOR": "1.2.3.4, 203.0.113.7",
                "REMOTE_ADDR": "127.0.0.1",
            },
            "203.0.113.7",
        ),
        (
            {"HTTP_X_FORWARDED_FOR": "198.51.100.2, 10.0.0.1", "REMOTE_ADDR": "10.0.0.1"},
            "198.51.100.2",
        ),
        ({"REMOTE_ADDR": "192.0.2.9"}, "192.0.2.9"),
    ],
)
def test_cloudflare_address_comes_first(meta: dict[str, str], expected: str) -> None:
    assert _connection(SimpleNamespace(META=meta)) == expected


KEY = "k" * 32


def _from(address: str, key: str = KEY) -> dict[str, str]:
    return {"HTTP_X_PAP_CLIENT_ADDRESS": address, "HTTP_X_PAP_PROXY_KEY": key}


def test_the_console_names_its_visitors_with_the_shared_key(settings: Any) -> None:
    settings.READER_PROXY_KEY = KEY
    proxy = {"REMOTE_ADDR": "192.0.2.9"}
    for meta, expected in (
        (_from("203.0.113.7"), "203.0.113.7"),
        (_from("203.0.113.7", "wrong"), "192.0.2.9"),
        ({"HTTP_X_PAP_CLIENT_ADDRESS": "203.0.113.7"}, "192.0.2.9"),
        (_from(""), "192.0.2.9"),
    ):
        assert client_address(SimpleNamespace(META={**proxy, **meta})) == expected
    settings.READER_PROXY_KEY = ""  # not set up: nobody can name an address
    assert (
        client_address(SimpleNamespace(META={**proxy, **_from("203.0.113.7", "")})) == "192.0.2.9"
    )


@pytest.mark.db
@pytest.mark.django_db
def test_wrong_tries_of_one_visitor_do_not_stop_another(settings: Any) -> None:
    settings.READER_PROXY_KEY = KEY
    limit = int(SignInRateThrottle().get_rate().split("/")[0])  # type: ignore[union-attr]
    cache.clear()

    def sign_in(number: int, **meta: str) -> int:
        body = {"login": f"nobody{number}", "password": "wrong password"}
        path = "/staff/v1/auth/login"
        headers: dict[str, Any] = {"HTTP_ORIGIN": "https://console.example.org", **meta}
        return Client().post(path, body, "application/json", **headers).status_code

    first = [sign_in(n, **_from("203.0.113.7")) for n in range(limit + 1)]
    assert first[:-1] == [401] * limit and first[-1] == 429
    assert sign_in(90, **_from("203.0.113.8")) == 401
    # Without the key a made-up address changes nothing: these all count as one connection.
    faked = [sign_in(100 + n, **_from(f"198.51.100.{n}", "wrong")) for n in range(limit + 1)]
    assert faked[-1] == 429
    # Renewing a session has its own limit.
    refresh = Client().post(
        "/staff/v1/auth/refresh",
        HTTP_ORIGIN="https://console.example.org",
        **_from("203.0.113.7"),  # type: ignore[arg-type]
    )
    assert refresh.status_code == 401
    cache.clear()
