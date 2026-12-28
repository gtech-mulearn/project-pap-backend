"""The OpenAPI file (issue #83). pap/conftest.py holds every answer in the tests against it."""

from __future__ import annotations

from django.test import Client
from openapi_spec_validator import validate

from pap.api.schema.openapi import document, learned, routes
from pap.api.schema.shapes import merge, misfits, shape_of


def test_the_file_is_valid_openapi_and_lists_every_address() -> None:
    validate(document())
    paths = document()["paths"]
    assert set(paths) == {path for path, _ in routes()}
    assert "/api/v1/works/{work_id}" in paths and len(paths) > 25
    assert not [p for p in paths if "/staff/" in p or "/reader/" in p or "\\" in p or "?" in p]
    names = {p["name"] for p in paths["/api/v1/works"]["get"]["parameters"]}
    assert {"department", "status", "limit", "lang"} <= names


def test_every_answer_has_a_shape_and_no_shape_is_left_over() -> None:
    known = {f"{m} {path}" for path, item in document()["paths"].items() for m in item}
    assert set(learned()) == known - {"get /api/v1/schema"}


def test_it_is_served_without_the_envelope(client: Client) -> None:
    response = client.get("/api/v1/schema")
    assert response.status_code == 200 and response.json()["openapi"] == "3.1.0"


def test_a_changed_answer_does_not_fit() -> None:
    shape = merge(shape_of({"a": 1, "b": None}), shape_of({"a": 2, "b": "x", "c": [1]}))
    assert shape["required"] == ["a", "b"]
    assert misfits(shape, {"a": 5, "b": None}) == []
    assert misfits(shape, {"a": "5", "b": None}) == ["answer.a is string, expected integer"]
    assert misfits(shape, {"a": 5}) == ["answer.b is missing"]
    assert misfits(shape, {"a": 5, "b": None, "d": 1}) == ["answer.d is new"]
    assert misfits(shape_of({"q0": 1}), {"q7": 2, "q8": 3}) == []
