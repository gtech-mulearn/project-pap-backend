"""One response shape for every JSON reply: API endpoints, health probes and error pages.

Every body has the same eight keys, whether the request worked or not:

    {
      "schema_version": "1.0.0",
      "as_of": "2026-12-03",          # the day the answer was built (India time)
      "status": 200,                   # the HTTP status code, repeated in the body
      "has_error": false,              # true whenever "error" is set (status 400 or more)
      "data": {...} | [...] | null,    # null on error
      "error": null | {"code": "not_found", "message": "...", "details": {...}},
      "meta": {"lang": "en", "total": 31, "limit": 50, "offset": 0},
      "links": {"self": "/api/v1/places?limit=50", "next": "...", "prev": "..."}
    }

How it is wired (Django REST framework, see config/settings/base.py REST_FRAMEWORK):

- `ApiRenderer` wraps whatever a view returns in the shape above, so a view just does
  `return Response(data)` (or `ok(data, meta=...)` when it has meta or links).
- `api_exception_handler` turns every exception into the same shape. Views raise `ApiError`
  (or a shortcut such as `not_found`) for anything that goes wrong; DRF's own exceptions
  (validation, throttling, wrong method ...) are mapped to the same fixed codes.
- `error.code` is a fixed snake_case word the website can switch on; `message` is plain
  English for people. Error text never includes stack traces, SQL or host names.
- `handle_400/403/404/500` and `handle_csrf_failure` give Django's own error pages (wrong
  address, crash outside a view, refused cross-site POST) the same shape.
"""

from __future__ import annotations

import json
import logging
from decimal import Decimal
from typing import Any

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.utils import timezone
from rest_framework import exceptions as drf_exceptions
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from pap.shared.constants import API_SCHEMA_VERSION, DEFAULT_LANGUAGE, LANGUAGES
from pap.util.constants import NO_STORE

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- errors


class ApiError(drf_exceptions.APIException):
    """Raise anywhere below a view to answer with a standard error body."""

    def __init__(
        self, status: int, code: str, message: str, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(detail=message, code=code)
        self.status_code = status
        self.code = code
        self.message = message
        self.details = details

    @property
    def status(self) -> int:
        return int(self.status_code)


def bad_request(message: str, details: dict[str, Any] | None = None) -> ApiError:
    return ApiError(400, "bad_request", message, details)


def bad_field(field: str, message: str) -> ApiError:
    """400 for one field of a form: `details.field` lets the site show the message beside it."""
    return bad_request(message, {"field": field})


def not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"No {what} with this ID.")


def method_not_allowed(allowed: tuple[str, ...]) -> ApiError:
    return ApiError(
        405,
        "method_not_allowed",
        f"Use {' or '.join(allowed)} for this address.",
        {"allowed": list(allowed)},
    )


def too_many_requests(message: str) -> ApiError:
    return ApiError(429, "too_many_requests", message)


def not_implemented(message: str) -> ApiError:
    return ApiError(501, "not_implemented", message)


def unavailable(message: str, details: dict[str, Any] | None = None) -> ApiError:
    return ApiError(503, "unavailable", message, details)


def server_error() -> ApiError:
    return ApiError(500, "server_error", "Something went wrong on our side. Please try again.")


# ---------------------------------------------------------------- building bodies


class Envelope(dict[str, Any]):
    """What a view returns when it has meta or links besides its data (see `ok`)."""


def ok(
    data: Any,
    *,
    meta: dict[str, Any] | None = None,
    links: dict[str, Any] | None = None,
    status: int = 200,
) -> Response:
    """A success response with optional meta and links."""
    return Response(Envelope(data=data, meta=meta or {}, links=links or {}), status=status)


def json_default(value: Any) -> Any:
    """Money and percentages come from PostgreSQL as Decimal: send them as numbers."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return str(value)


def _lang(request: Any) -> str:
    lang = request.GET.get("lang", DEFAULT_LANGUAGE)
    return str(lang) if lang in LANGUAGES else DEFAULT_LANGUAGE


def build_body(
    request: Any,
    *,
    status: int,
    data: Any = None,
    error: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
    links: dict[str, Any] | None = None,
) -> str:
    meta = {"lang": _lang(request), **(meta or {})}
    if isinstance(data, list):
        meta.setdefault("total", len(data))
    body = {
        "schema_version": API_SCHEMA_VERSION,
        "as_of": timezone.localdate().isoformat(),
        "status": status,
        "has_error": error is not None,
        "data": None if error is not None else data,
        "error": error,
        "meta": meta,
        "links": {"self": request.get_full_path(), **(links or {})},
    }
    return json.dumps(body, ensure_ascii=False, default=json_default, sort_keys=True)


def error_dict(error: ApiError) -> dict[str, Any]:
    return {"code": error.code, "message": error.message, "details": error.details}


def page_links(request: Any, total: int, limit: int, offset: int) -> dict[str, Any]:
    def at(new_offset: int) -> str:
        query = request.GET.copy()
        query["offset"] = str(new_offset)
        query["limit"] = str(limit)
        return f"{request.path}?{query.urlencode()}"

    links: dict[str, Any] = {}
    if offset + limit < total:
        links["next"] = at(offset + limit)
    if offset > 0:
        links["prev"] = at(max(0, offset - limit))
    return links


# ---------------------------------------------------------------- DRF renderer


class ApiRenderer(JSONRenderer):
    """Wraps every DRF response in the standard shape (default renderer in settings)."""

    media_type = "application/json"
    charset = "utf-8"

    def render(
        self,
        data: Any,
        accepted_media_type: str | None = None,
        renderer_context: Any = None,
    ) -> bytes:
        context = renderer_context or {}
        response = context.get("response")
        request = context.get("request")
        if response is None or request is None:
            return bytes(super().render(data, accepted_media_type, renderer_context))
        status = int(response.status_code)
        if status in (204, 304):
            return b""
        if getattr(response, "exception", False) and isinstance(data, dict):
            body = build_body(
                request,
                status=status,
                error={
                    "code": data.get("code", "error"),
                    "message": data.get("message", ""),
                    "details": data.get("details"),
                },
            )
        elif isinstance(data, Envelope):
            body = build_body(
                request, status=status, data=data["data"], meta=data["meta"], links=data["links"]
            )
        else:
            body = build_body(request, status=status, data=data)
        return body.encode("utf-8")


# ---------------------------------------------------------------- DRF exception handler


_CODES = {
    400: "bad_request",
    401: "unauthorised",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    406: "not_acceptable",
    415: "unsupported_media_type",
    429: "too_many_requests",
}


def _flatten(detail: Any) -> str:
    """Plain-English text from DRF's nested validation errors."""
    if isinstance(detail, dict):
        return "; ".join(f"{key}: {_flatten(value)}" for key, value in detail.items())
    if isinstance(detail, list):
        return " ".join(_flatten(item) for item in detail)
    return str(detail)


def _to_api_error(exc: Exception, context: dict[str, Any]) -> ApiError:
    if isinstance(exc, ApiError):
        return exc
    if isinstance(exc, Http404):
        return ApiError(404, "not_found", "Nothing at this address.")
    if isinstance(exc, PermissionDenied):
        return ApiError(403, "forbidden", "This address is not open to you.")
    if isinstance(exc, drf_exceptions.MethodNotAllowed):
        view = context.get("view")
        allowed = [m for m in getattr(view, "allowed_methods", []) if m not in ("OPTIONS", "HEAD")]
        return method_not_allowed(tuple(allowed) or ("GET",))
    if isinstance(exc, drf_exceptions.Throttled):
        wait = int(exc.wait) if exc.wait else None
        return ApiError(
            429,
            "too_many_requests",
            "Too many requests from this connection. Please try again later.",
            {"retry_after_seconds": wait} if wait else None,
        )
    if isinstance(exc, drf_exceptions.ValidationError):
        return ApiError(400, "bad_request", _flatten(exc.detail) or "The request is not valid.")
    if isinstance(exc, drf_exceptions.ParseError):
        return ApiError(400, "bad_request", "send a JSON object")
    if isinstance(exc, drf_exceptions.APIException):
        status = int(exc.status_code)
        return ApiError(status, _CODES.get(status, "error"), _flatten(exc.detail))
    logger.exception("unhandled error in %s", type(context.get("view")).__name__)
    return server_error()


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response:
    """EXCEPTION_HANDLER in settings: every failure gets the standard error body."""
    error = _to_api_error(exc, context)
    headers: dict[str, str] = {"Cache-Control": NO_STORE}
    if error.status == 405 and error.details:
        headers["Allow"] = ", ".join(error.details["allowed"])
    if isinstance(exc, drf_exceptions.Throttled) and exc.wait:
        headers["Retry-After"] = str(int(exc.wait))
    return Response(
        {"code": error.code, "message": error.message, "details": error.details},
        status=error.status,
        headers=headers,
    )


# ---------------------------------------------------------------- Django-level handlers
# Wired in config/urls.py (handler400/403/404/500) and settings (CSRF_FAILURE_VIEW) so that
# unknown addresses, crashes outside a view and refused cross-site POSTs also answer in the
# standard shape (this service has no HTML pages).


def failure(request: HttpRequest, error: ApiError) -> HttpResponse:
    response = HttpResponse(
        build_body(request, status=error.status, error=error_dict(error)),
        status=error.status,
        content_type="application/json; charset=utf-8",
    )
    response["Cache-Control"] = NO_STORE
    if error.status == 405 and error.details:
        response["Allow"] = ", ".join(error.details["allowed"])
    return response


def handle_400(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    return failure(request, bad_request("The request could not be understood."))


def handle_403(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    return failure(request, ApiError(403, "forbidden", "This address is not open to you."))


def handle_404(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    return failure(request, ApiError(404, "not_found", "Nothing at this address."))


def handle_500(request: HttpRequest) -> HttpResponse:
    return failure(request, server_error())


def handle_csrf_failure(request: HttpRequest, reason: str = "") -> HttpResponse:
    """CSRF_FAILURE_VIEW in settings: a refused cross-site POST."""
    return failure(
        request, ApiError(403, "forbidden", "This request was refused (cross-site check).")
    )
