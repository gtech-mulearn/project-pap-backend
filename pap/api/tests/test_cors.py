"""The public API can be read by any website; the staff API is not opened by it."""

from __future__ import annotations

import pytest
from django.test import Client

pytestmark = [pytest.mark.db, pytest.mark.django_db]

ELSEWHERE = {"HTTP_ORIGIN": "https://example.org"}


@pytest.mark.parametrize("path", ["people", "places/unknown", "nothing-here"])
def test_every_public_answer_is_open_errors_included(client: Client, path: str) -> None:
    response = client.get(f"/api/v1/{path}", **ELSEWHERE)  # type: ignore[arg-type]
    assert response["Access-Control-Allow-Origin"] == "*"
    assert response["Access-Control-Expose-Headers"] == "ETag"
    assert "Access-Control-Allow-Credentials" not in response


def test_preflight_allows_reading_only(client: Client) -> None:
    response = client.options("/api/v1/people", **ELSEWHERE)  # type: ignore[arg-type]
    assert response.status_code == 200
    assert response["Access-Control-Allow-Origin"] == "*"
    assert response["Access-Control-Allow-Methods"] == "GET, HEAD, OPTIONS"


def test_staff_and_health_addresses_are_not_opened(client: Client) -> None:
    for path in ("/staff/v1/kinds", "/health/"):
        # The staff API sets its own allowed origins; this header is only the public API's.
        assert "Access-Control-Expose-Headers" not in client.get(path, **ELSEWHERE)  # type: ignore[arg-type]
