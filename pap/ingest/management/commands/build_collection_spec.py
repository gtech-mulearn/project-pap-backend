"""Freeze a blank collection template's Column guide and Lists into the loader's spec.

    python manage.py build_collection_spec "PAP xl sheet template v2.xlsx"

Run it when the template changes, review the diff of reference/collection_v2.json, and
commit it with the loader changes the new columns need. A template older than the stored copy
is refused: rebuilding from it would silently drop the columns added since.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from pap.ingest.collection.constants import SPEC_PATH
from pap.ingest.collection.spec import build_spec


class Command(BaseCommand):
    help = "Write reference/collection_v2.json from a blank collection template."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("template", type=Path)
        parser.add_argument("--out", type=Path, default=SPEC_PATH)
        parser.add_argument(
            "--drop-columns",
            action="store_true",
            help="allow removing columns the stored copy has and the template does not",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        path: Path = options["template"]
        if not path.is_file():
            raise CommandError(f"{path}: file not found")
        try:
            spec = build_spec(path)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        out: Path = options["out"]
        lost = _lost_columns(out, spec)
        if lost and not options["drop_columns"]:
            raise CommandError(
                f"{path.name} does not have these columns of {out.name}: {', '.join(lost)}. Add "
                "them to the template first, or pass --drop-columns to remove them"
            )
        out.write_text(json.dumps(spec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        columns = sum(len(t["columns"]) for t in spec["tabs"])
        self.stdout.write(
            f"{out.name}: template {spec['version']}, {len(spec['tabs'])} tabs, "
            f"{columns} columns, {len(spec['lists'])} pick lists"
        )


def _lost_columns(out: Path, spec: dict[str, Any]) -> list[str]:
    """Columns of the stored copy ("Tab: key") that the new spec would remove."""
    if not out.is_file():
        return []
    stored = json.loads(out.read_text(encoding="utf-8"))
    kept = {(t["name"], c["key"]) for t in spec["tabs"] for c in t["columns"]}
    return [
        f"{t['name']}: {c['key']}"
        for t in stored["tabs"]
        for c in t["columns"]
        if (t["name"], c["key"]) not in kept
    ]
