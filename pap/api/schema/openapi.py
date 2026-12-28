"""The OpenAPI file of the public API: its addresses and filters from the code, and the shape
of each answer from answers.json (see shapes.py). `/api/v1/reader/` is left out: it needs a
reader's session and only our own site may use it."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Any

from django.urls import URLPattern, URLResolver, get_resolver

from pap.api.common.mixins import ALWAYS_ALLOWED, ApiViewMixin
from pap.shared.constants import API_SCHEMA_VERSION, LANGUAGES

ANSWERS = Path(__file__).with_name("answers.json")
PREFIX = "api/v1/"
LEFT_OUT = ("api/v1/reader/", "api/v1/reports")
FORM_FIELDS = {"reconcile": "queries"}

_GROUP = re.compile(r"\(\?P<(\w+)>(?:[^()]|\([^()]*\))*\)")
_CONVERTER = re.compile(r"<(?:\w+:)?(\w+)>")


def template(route: str) -> str:
    """`api/v1/^works/(?P<work_id>.+)$` as `/api/v1/works/{work_id}`."""
    route = _CONVERTER.sub(r"{\1}", _GROUP.sub(r"{\1}", route))
    return "/" + route.replace("^", "").replace("$", "").replace("\\", "")


def routes(patterns: Any = None, before: str = "") -> Iterator[tuple[str, Any]]:
    """Every public address and the view class that answers it."""
    for item in get_resolver().url_patterns if patterns is None else patterns:
        route = before + str(item.pattern)
        if isinstance(item, URLResolver):
            yield from routes(item.url_patterns, route)
        elif isinstance(item, URLPattern) and is_public(route):
            view = getattr(item.callback, "view_class", None)
            if view is not None and issubclass(view, ApiViewMixin):
                yield template(route), view


def is_public(route: str) -> bool:
    return route.startswith(PREFIX) and not route.startswith(LEFT_OUT)


def learned() -> dict[str, Any]:
    if not ANSWERS.exists():
        return {}
    data: dict[str, Any] = json.loads(ANSWERS.read_text(encoding="utf-8"))
    return data


def _parameters(path: str, view: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [
        {"name": name, "in": "path", "required": True, "schema": {"type": "string"}}
        for name in re.findall(r"{(\w+)}", path)
    ]
    for name in sorted(view.query_names | ALWAYS_ALLOWED):
        schema: dict[str, Any] = {"type": "string"}
        if name in ("limit", "offset"):
            schema = {"type": "integer", "minimum": 0 if name == "offset" else 1}
        elif name == "lang":
            schema = {"type": "string", "enum": list(LANGUAGES)}
        out.append({"name": name, "in": "query", "schema": schema})
    return out


def _summary(view: Any) -> str:
    doc = view.__dict__.get("__doc__")
    if doc:
        return " ".join(doc.split("\n\n")[0].split())
    words = re.sub(r"(?<!^)(?=[A-Z])", " ", view.__name__.removesuffix("View"))
    return words.capitalize()


def _operation(path: str, method: str, view: Any, shapes: dict[str, Any]) -> dict[str, Any]:
    operation: dict[str, Any] = {
        "operationId": method + "_" + re.sub(r"\W+", "_", path.removeprefix("/api/v1/")).strip("_"),
        "summary": _summary(view),
        "tags": [path.removeprefix("/api/v1/").split("/")[0]],
        "parameters": _parameters(path, view),
        "responses": {
            "200": {
                "description": "The answer",
                "content": {"application/json": {"schema": shapes.get(f"{method} {path}", {})}},
            },
            "default": {"$ref": "#/components/responses/Error"},
        },
    }
    field = FORM_FIELDS.get(path.removeprefix("/api/v1/"))
    if method == "post" and field:
        form = {"type": "object", "properties": {field: {"type": "string"}}, "required": [field]}
        operation["requestBody"] = {
            "required": True,
            "content": {"application/x-www-form-urlencoded": {"schema": form}},
        }
    return operation


@lru_cache(maxsize=1)
def document() -> dict[str, Any]:
    shapes = learned()
    paths: dict[str, Any] = {}
    for path, view in routes():
        methods = [m for m in ("get", "post") if hasattr(view, m)]
        paths[path] = {m: _operation(path, m, view, shapes) for m in methods}
    error = {
        "type": "object",
        "properties": {
            "code": {"type": "string"},
            "message": {"type": "string"},
            "details": {"type": ["object", "null"]},
        },
        "required": ["code", "message"],
    }
    body = {
        "type": "object",
        "properties": {
            "status": {"type": "integer"},
            "has_error": {"const": True},
            "data": {"type": "null"},
            "error": {"$ref": "#/components/schemas/Error"},
        },
    }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Political Accountability Platform: public API",
            "version": API_SCHEMA_VERSION,
            "description": "Read-only and keyless. API_REFERENCE.md explains every field. "
            "The shapes are learned from real answers: a new field may be added at any time.",
        },
        "servers": [{"url": "/"}],
        "paths": dict(sorted(paths.items())),
        "components": {
            "schemas": {"Error": error},
            "responses": {
                "Error": {
                    "description": "Something was wrong: read error.code and error.message",
                    "content": {"application/json": {"schema": body}},
                }
            },
        },
    }
