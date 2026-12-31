"""Every address refuses a filter it does not know, and a zero character in any filter."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from django.test import Client
from django.urls import get_resolver

from pap.api.common.mixins import ApiViewMixin

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def _views(patterns: Any = None) -> Iterator[Any]:
    for item in get_resolver().url_patterns if patterns is None else patterns:
        if hasattr(item, "url_patterns"):
            yield from _views(item.url_patterns)
        else:
            view = getattr(item.callback, "view_class", object)
            if issubclass(view, ApiViewMixin):
                yield view


LISTS = {
    "places": ("type", "parent", "within", "slug", "q", "lgd_code", "eci_number"),
    "people": ("level", "party", "place", "year", "tenure", "election_type"),
    "elections": ("place", "year", "tenure", "election_type"),
    "contests": ("election", "place", "year", "tenure", "election_type"),
    "affidavits": ("person",),
    "manifestos": ("issuer", "election", "person", "place"),
    "promises": ("place", "manifesto", "issuer", "election", "person", "topic", "status"),
    "works": (
        "place",
        "local_body",
        "department",
        "status",
        "fund",
        "fy",
        "category",
        "proposed_by",
    ),
    "works/departments": ("place", "local_body", "proposed_by"),
    "observations": ("kind", "place", "work"),
    "funds": ("place", "fy"),
    "loans": ("place",),
    "parties": ("place", "year", "tenure", "election_type"),
    "overview": ("place",),
    "search": ("q", "type"),
    "changes": ("since", "after", "id", "type", "corrections", "order"),
    "contributions": ("action", "since", "order", "after"),
    "reconcile": ("queries",),
    "map/shapes": ("state", "level", "within", "v"),
}


def _error(client: Client, path: str, params: dict[str, str] | str, status: int = 400) -> Any:
    if isinstance(params, str):
        response = client.get(f"/api/v1/{path}?{params}")
    else:
        response = client.get(f"/api/v1/{path}", params)
    assert response.status_code == status, (path, params, response.content)
    body = response.json()
    return body.get("error", body)  # /reconcile answers without the envelope


def test_the_list_above_covers_every_filter() -> None:
    known = {name for names in LISTS.values() for name in names}
    views = list(_views())
    assert len(views) > 25
    assert {name for view in views for name in view.query_names} == known


@pytest.mark.parametrize("path", LISTS)
def test_an_unknown_filter_is_named(client: Client, path: str) -> None:
    error = _error(client, path, {"levle": "mla"})
    assert error["code"] == "bad_request" and "levle" in error["message"]
    assert error["details"]["fields"] == ["levle"]
    assert {*LISTS[path], "lang", "limit", "offset"} == set(error["details"]["allowed"])


@pytest.mark.parametrize("path", LISTS)
def test_history_is_still_not_built(client: Client, path: str) -> None:
    assert _error(client, path, {"on": "2026-01-01"}, 501)["code"] == "not_implemented"


@pytest.mark.parametrize("path", LISTS)
def test_a_zero_character_is_refused(client: Client, path: str) -> None:
    for name in LISTS[path]:
        assert "zero character" in _error(client, path, f"{name}=%00")["message"]
        assert "zero character" in _error(client, path, f"{name}=a%00b")["message"]


def test_a_zero_character_in_the_path_is_refused(client: Client) -> None:
    assert _error(client, "people/pap-person:%00", "")["code"] == "bad_request"
    # "%2500" is the text "%00", not a zero character.
    assert client.get("/api/v1/places?q=%2500").status_code == 200


def test_a_wrong_value_is_refused(client: Client) -> None:
    assert "mla" in _error(client, "people", {"level": "mlaa"})["message"]
    assert "ward" in _error(client, "places", {"type": "wrad"})["message"]
    for kind in ("state", "district", "ward", "local_body"):
        assert client.get("/api/v1/places", {"type": kind}).status_code == 200
