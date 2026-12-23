"""Make a map file ready for the console's map upload (POST /staff/v1/map-uploads).

    python manage.py prepare_map_shapes wards.geojson ready.geojson --level ward
    python manage.py prepare_map_shapes seats.geojson ready.geojson --level ac --year 2008

The draft map cuts a ward or local body into one piece for each Assembly seat it lies in. PAP
stores one whole shape and links it to both seats (place_overlap), so this joins the pieces and
keeps only the fields the upload matches by: the SEC code, the ward number and the name.

A place whose other piece is not in the file is marked `is_partial`, and the upload leaves it
out: a part of a ward must never look like the whole ward. Nothing is written to the database;
PostGIS only joins the shapes. The output file must not exist yet.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection

from pap.ingest import ids

LEVELS = ("ac", "local_body", "ward")
# Joined piece by piece edge: snapped to about 1 cm, so no hairline is left where they meet.
GRID = 0.0000001
_JOIN = (
    "SELECT ST_AsGeoJSON(ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_UnaryUnion(ST_Collect("
    "ST_SnapToGrid(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(g), 4326)), %s)))), 3)), 7) "
    "FROM unnest(%s::text[]) AS g"
)


class Command(BaseCommand):
    help = "Join split shapes and keep the fields the console's map upload matches by."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("source", type=Path)
        parser.add_argument("output", type=Path)
        parser.add_argument("--level", choices=LEVELS, required=True)
        parser.add_argument("--year", type=int, help="delimitation year of the seats (ac)")
        parser.add_argument("--state", default="kl")

    def handle(self, *args: Any, **options: Any) -> None:
        source, output, level = options["source"], options["output"], options["level"]
        if level == "ac" and not options["year"]:
            raise CommandError("--level ac needs --year, the seats' delimitation year")
        if output.exists():
            raise CommandError(f"{output}: this file exists already; give a new name")
        try:
            features = json.loads(source.read_text(encoding="utf-8-sig"))["features"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise CommandError(f"{source}: not a readable GeoJSON FeatureCollection") from exc

        pieces: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
        for number, feature in enumerate(features, start=1):
            try:
                pieces[_key(level, feature["properties"])].append(feature)
            except (KeyError, TypeError) as exc:
                raise CommandError(f"shape {number}: it has no {exc} field") from exc

        out, joined, partial = [], 0, []
        for key, group in pieces.items():
            about = _about(level, key, group, options["state"], options["year"])
            joined += len(group) > 1
            if about.get("is_partial"):
                partial.append(f"{about['name']} ({' '.join(key)})")
            out.append({"type": "Feature", "properties": about, "geometry": _join(group)})
        text = json.dumps({"type": "FeatureCollection", "features": out}, ensure_ascii=False)
        output.write_text(text, encoding="utf-8", newline="\n")
        self.stdout.write(f"{len(features)} shapes read, {len(out)} places written to {output}.")
        self.stdout.write(f"{joined} place(s) joined from pieces.")
        for name in partial:
            self.stdout.write(f"only a part is in the file, will be left out: {name}")


def _key(level: str, given: dict[str, Any]) -> tuple[str, ...]:
    if level == "ac":
        return (str(int(given["ac_no"])),)
    if level == "local_body":
        return (str(given["lsg_code"]),)
    return (str(given["lsg_code"]), str(int(given["ward_no"])))


def _about(
    level: str, key: tuple[str, ...], group: list[dict[str, Any]], state: str, year: int | None
) -> dict[str, Any]:
    first = group[0]["properties"]
    if level == "ac":
        return {
            "place_id": ids.constituency(state, "ac", year or 0, int(key[0])),
            "name": first.get("ac_name"),
        }
    if level == "local_body":
        # The draft says how many of the body's wards each piece holds.
        held = sum(int(f["properties"].get("wards_in_segment") or 0) for f in group)
        partial = any(f["properties"].get("is_partial") for f in group)
        return {
            "sec_code": key[0],
            "name": first.get("lsg_name"),
            "is_partial": partial and held < int(first.get("wards_total") or 0),
        }
    return {
        "sec_code": key[0],
        "ward_number": int(key[1]),
        "name": first.get("ward_name"),
        "is_partial": bool(first.get("is_split")) and len(group) == 1,
    }


def _join(group: list[dict[str, Any]]) -> Any:
    if len(group) == 1:
        return group[0]["geometry"]
    with connection.cursor() as cursor:
        cursor.execute(_JOIN, (GRID, [json.dumps(f["geometry"]) for f in group]))
        return json.loads(cursor.fetchone()[0])
