"""Widen the OpenAPI file with a running server's answers (pap/api/schema/).

    python manage.py learn_api_schema https://pap-api.example.org

Real data has empty fields the tests' data does not. Reads only, one request at a time: the
first page of every list, and a few records of each.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from django.core.management.base import BaseCommand, CommandError, CommandParser

from pap.api.schema.openapi import routes
from pap.api.schema.recorder import Recorder

LISTS = tuple(
    f"/api/v1/{name}"
    for name in ("people", "parties", "elections", "contests", "manifestos", "promises", "works")
)
PLACE_TYPES = (
    "state",
    "district",
    "lok_sabha_constituency",
    "assembly_constituency",
    "local_body",
    "ward",
)


class Command(BaseCommand):
    help = "Learn the shape of every public answer from a running server."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("base", help="the server's address, https://...")
        parser.add_argument("--each", type=int, default=6, help="records read of each list")

    def handle(self, *args: Any, **options: Any) -> None:
        self.base = options["base"].rstrip("/")
        if not self.base.startswith(("https://", "http://localhost", "http://127.0.0.1")):
            raise CommandError("the address must start with https://")
        self.recorder = Recorder(learn=True)
        self.paths = {path for path, _ in routes()}
        self.asked = 0
        self._places(options["each"])
        for path in LISTS:
            self._list(path, options["each"])
        for path in ("/api/v1/observations", "/api/v1/changes", "/api/v1/contributions"):
            self._get(path, path, limit=100)
        for path in ("/api/v1/releases", "/api/v1/reconcile", "/api/v1/works/departments"):
            self._get(path, path)
        for text in ("water", "kerala", "ernakulam"):
            self._get("/api/v1/search", "/api/v1/search", q=text, limit=50)
        self.recorder.save()
        self.stdout.write(f"{self.asked} answers read; changed: {self.recorder.changed}")

    def _get(self, path: str, url: str, **params: Any) -> Any:
        if path not in self.paths:
            raise CommandError(f"{path} is not an address of this API")
        query = f"?{urlencode(params)}" if params else ""
        self.asked += 1
        try:
            asked = Request(  # noqa: S310 (https, checked above)
                f"{self.base}{url}{query}", headers={"User-Agent": "pap-learn-api-schema"}
            )
            with urlopen(asked, timeout=30) as response:  # noqa: S310
                body = json.loads(response.read())
        except HTTPError as exc:
            if exc.code not in (400, 404):  # no such record, or an address it does not have yet
                raise CommandError(f"{url} answered {exc.code}") from exc
            return None
        self.recorder.add(f"get {path}", body)
        return body

    def _details(self, path: str) -> list[str]:
        """The addresses below a list: one record, and what hangs on it."""
        return [p for p in self.paths if p.startswith(f"{path}/{{")]

    def _records(self, path: str, rows: list[Any], each: int) -> None:
        step = max(1, len(rows) // each)
        for row in rows[::step][:each]:
            row = row.get("person") or row  # a row of the people list is a term of a person
            for detail in self._details(path):
                record = quote(str(row["id"]), safe="/:")
                self._get(detail, f"{path}/{record}{detail.partition('}')[2]}")
            if path == "/api/v1/people":
                filed = "/api/v1/affidavits"
                body = self._get(filed, filed, person=row["id"])
                self._records(filed, body["data"] if body else [], 1)

    def _list(self, path: str, each: int) -> None:
        body = self._get(path, path, limit=100)
        self._records(path, body["data"] if body else [], each)

    def _places(self, each: int) -> None:
        for kind in PLACE_TYPES:
            body = self._get("/api/v1/places", "/api/v1/places", type=kind, limit=100)
            rows = body["data"] if body else []
            self._records("/api/v1/places", rows, max(2, each // 2))
            for row in rows[:2]:
                for path in ("overview", "funds", "loans", "works", "promises"):
                    self._get(f"/api/v1/{path}", f"/api/v1/{path}", place=row["id"])
