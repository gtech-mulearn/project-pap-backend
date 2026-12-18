"""Which address the sign-in limit counts against."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from pap.accounts.throttles import _connection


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
