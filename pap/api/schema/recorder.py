"""Holds every public answer the tests get against the OpenAPI file (pap/conftest.py).

A new, missing or changed field fails the test that got it. When the change is meant, learn it:

    PAP_LEARN_ANSWERS=1 pytest pap/api            # merge the tests' answers into answers.json
    python manage.py learn_api_schema <base URL>  # merge a running server's answers too
"""

from __future__ import annotations

import json
from typing import Any

from pap.api.schema.openapi import ANSWERS, is_public, learned, template
from pap.api.schema.shapes import merge, misfits, shape_of

SCHEMA = "/api/v1/schema"


class Recorder:
    def __init__(self, learn: bool) -> None:
        self.learn = learn
        self.shapes = learned()
        self.changed = False

    def key(self, method: str, response: Any) -> str | None:
        """`get /api/v1/works`, or None for an answer the file does not describe."""
        match = getattr(response, "resolver_match", None)
        if match is None or response.status_code != 200 or not is_public(match.route):
            return None
        if method not in ("GET", "POST") or template(match.route) == SCHEMA:
            return None
        return f"{method.lower()} {template(match.route)}"

    def see(self, method: str, response: Any) -> None:
        key = self.key(method, response)
        if key is None:
            return
        body = json.loads(response.content)
        if self.learn:
            self.add(key, body)
            return
        wrong = misfits(self.shapes[key], body) if key in self.shapes else ["it is not described"]
        if wrong:
            raise AssertionError(
                f"{key} does not match the OpenAPI file: {'; '.join(wrong[:5])}. If the change is "
                "meant, run the test with PAP_LEARN_ANSWERS=1 and commit answers.json."
            )

    def add(self, key: str, body: Any) -> None:
        shape = shape_of(body)
        merged = merge(self.shapes[key], shape) if key in self.shapes else shape
        if merged != self.shapes.get(key):
            self.shapes[key], self.changed = merged, True

    def save(self) -> None:
        """Merge into the file as it is now: test groups may run side by side."""
        if self.changed:
            for key, shape in learned().items():
                self.shapes[key] = merge(self.shapes[key], shape) if key in self.shapes else shape
            text = json.dumps(dict(sorted(self.shapes.items())), indent=1, sort_keys=True)
            ANSWERS.write_text(text + "\n", encoding="utf-8", newline="\n")
