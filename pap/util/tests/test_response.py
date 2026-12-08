"""Every reply, good or bad, has the same keys (pap/util/response.py)."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import pytest
from django.test import Client, RequestFactory
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.util import response as r

KEYS = {"schema_version", "as_of", "status", "has_error", "data", "error", "meta", "links"}


def _body(response: Any) -> dict[str, Any]:
    assert response["Content-Type"].startswith("application/json")
    body: dict[str, Any] = json.loads(response.content)
    assert set(body) == KEYS
    assert body["status"] == response.status_code
    assert body["has_error"] is (response.status_code >= 400)
    return body


class OkView(APIView):
    def get(self, request: Request) -> Response:
        return Response({"fine": True})


class ListView(APIView):
    def get(self, request: Request) -> Response:
        return Response([1, 2, 3])


class MoneyView(APIView):
    def get(self, request: Request) -> Response:
        return Response({"a": Decimal("12"), "b": Decimal("8.5")})


class PagedView(APIView):
    def get(self, request: Request) -> Response:
        return r.ok(
            ["c", "d"],
            meta={"total": 5, "limit": 2, "offset": 2},
            links=r.page_links(request, 5, 2, 2),
        )


class BadView(APIView):
    def get(self, request: Request) -> Response:
        raise r.bad_request("limit must be 1-100", {"field": "limit"})


class CrashView(APIView):
    def get(self, request: Request) -> Response:
        raise RuntimeError("secret SQL text")


def _call(view: type[APIView], method: str = "get", **params: Any) -> Any:
    request = getattr(RequestFactory(), method)("/x", params)
    response = view.as_view()(request)
    response.render()
    return response


def test_success_shape_and_list_total() -> None:
    body = _body(_call(ListView, lang="ml"))
    assert body["has_error"] is False and body["error"] is None
    assert body["data"] == [1, 2, 3]
    assert body["meta"] == {"lang": "ml", "total": 3}
    assert body["links"] == {"self": "/x?lang=ml"}


def test_single_object_has_no_total() -> None:
    body = _body(_call(OkView))
    assert body["data"] == {"fine": True}
    assert body["meta"] == {"lang": "en"}


def test_paginated_links() -> None:
    body = _body(_call(PagedView, limit=2, offset=2))
    assert body["meta"] == {"lang": "en", "total": 5, "limit": 2, "offset": 2}
    assert "offset=4" in body["links"]["next"] and "offset=0" in body["links"]["prev"]


def test_decimals_are_numbers() -> None:
    assert _body(_call(MoneyView))["data"] == {"a": 12, "b": 8.5}


def test_error_shape() -> None:
    response = _call(BadView)
    assert response.status_code == 400
    body = _body(response)
    assert body["has_error"] is True and body["data"] is None
    assert body["error"] == {
        "code": "bad_request",
        "message": "limit must be 1-100",
        "details": {"field": "limit"},
    }


def test_unexpected_error_hides_the_cause() -> None:
    response = _call(CrashView)
    body = _body(response)
    assert response.status_code == 500 and body["error"]["code"] == "server_error"
    assert "secret" not in response.content.decode()


def test_wrong_method_is_405() -> None:
    response = _call(OkView, "post")
    assert response.status_code == 405
    assert _body(response)["error"]["code"] == "method_not_allowed"


@pytest.mark.parametrize(
    ("handler", "status", "code"),
    [
        (r.handle_400, 400, "bad_request"),
        (r.handle_403, 403, "forbidden"),
        (r.handle_404, 404, "not_found"),
        (r.handle_500, 500, "server_error"),
    ],
)
def test_django_level_handlers_use_the_same_shape(handler: Any, status: int, code: str) -> None:
    response = handler(RequestFactory().get("/x"))
    assert response.status_code == status
    assert _body(response)["error"]["code"] == code


def test_csrf_refusal_is_json() -> None:
    response = r.handle_csrf_failure(RequestFactory().post("/x"), "token missing")
    assert response.status_code == 403
    body = _body(response)
    assert body["error"]["code"] == "forbidden"
    assert "token missing" not in response.content.decode()


def test_unknown_address_is_json(client: Client) -> None:
    response = client.get("/nothing-here/")
    assert response.status_code == 404
    assert _body(response)["error"]["code"] == "not_found"
