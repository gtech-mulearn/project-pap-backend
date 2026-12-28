"""Reading the map: shapes, their credit and the map's version.

A shape is read only through place_current.boundary_id, which the projector sets to the place's
newest live version with a publishable source. So a shape that waits in an upload, was
withdrawn, or cites a link-only source never reaches a reader.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from django.contrib.postgres.aggregates import StringAgg
from django.db.models import FloatField, Max, Min, QuerySet, TextField
from django.db.models.expressions import RawSQL
from django.db.models.functions import MD5, Cast

from pap.api.common.facts import Facts, live, published_facts
from pap.api.maps import config
from pap.api.places.helpers import descendant_ids, overlaps
from pap.db.models import Boundary, PinCodeWard, PlaceCurrent, SourceCurrent
from pap.shared.constants import PLACE_LOCAL_BODY, PLACE_WARD

DIGITS = 6  # about 10 cm: no visible gap opens between neighbours
_SHAPE = RawSQL(f'ST_AsGeoJSON("boundary"."geometry", {DIGITS})', [], TextField())  # noqa: S611 - a constant


def _edge(name: str) -> RawSQL:
    return RawSQL(f'{name}("boundary"."geometry")', [], FloatField())  # noqa: S611 - constants


_EDGES = {"w": "ST_XMin", "s": "ST_YMin", "e": "ST_XMax", "n": "ST_YMax"}


def with_shape(state: str) -> QuerySet[PlaceCurrent]:
    """The state's places that have a shape to show."""
    return PlaceCurrent.objects.filter(state_code=state, boundary_id__isnull=False)


def of_level(rows: QuerySet[PlaceCurrent], level: str) -> QuerySet[PlaceCurrent]:
    if level == config.LEVEL_AC:
        return rows.filter(seat_type_code="ac")
    kind = PLACE_LOCAL_BODY if level == config.LEVEL_LOCAL_BODY else PLACE_WARD
    return rows.filter(place_type_code=kind)


def level_of(place: PlaceCurrent) -> str | None:
    """The map level a place belongs to; None for a Lok Sabha seat or district."""
    if place.seat_type_code == "ac":
        return config.LEVEL_AC
    if place.place_type_code in (PLACE_LOCAL_BODY, PLACE_WARD):
        return str(place.place_type_code)
    return None


def map_version(state: str) -> str:
    """Changes when a shape is published, taken back or hidden, or a setting changes."""
    shapes = with_shape(state).aggregate(
        digest=MD5(
            StringAgg(Cast("boundary_id", TextField()), delimiter=",", ordering="boundary_id")
        )
    )["digest"]
    seen = f"{shapes or ''}|{config.latest_change(state)}"
    return hashlib.sha256(seen.encode()).hexdigest()[:16]


def bounds(boundary_ids: Any) -> list[float] | None:
    """[west, south, east, north] around these shapes."""
    found = Boundary.objects.filter(id__in=boundary_ids).aggregate(
        w=Min(_edge(_EDGES["w"])),
        s=Min(_edge(_EDGES["s"])),
        e=Max(_edge(_EDGES["e"])),
        n=Max(_edge(_EDGES["n"])),
    )
    return None if found["w"] is None else [round(found[k], DIGITS) for k in "wsen"]


def places_in(within: PlaceCurrent | None, state: str, level: str) -> list[PlaceCurrent]:
    """The places of a level inside a place (or in the whole state), with or without a shape."""
    rows = PlaceCurrent.objects.filter(state_code=state)
    if within is not None:
        rows = rows.filter(entity_id__in=descendant_ids(within) - {within.entity_id})
    return list(
        of_level(rows, level).order_by("eci_number", "local_body_id", "ward_number", "public_id")
    )


def seats_of(places: Iterable[PlaceCurrent]) -> dict[UUID, list[dict[str, Any]]]:
    """The Assembly seats each ward or local body lies in. A ward with mappings of its own
    uses those, otherwise its local body's (as pap/api/places/helpers.py)."""
    wanted = [p for p in places if p.place_type_code in (PLACE_LOCAL_BODY, PLACE_WARD)]
    ids = {p.entity_id for p in wanted} | {p.local_body_id for p in wanted if p.local_body_id}
    if not ids:
        return {}
    mapped: dict[UUID, set[UUID]] = defaultdict(set)
    for place_id, seat_id in (
        overlaps().filter(place_id__in=ids).values_list("place_id", "assembly_seat_id")
    ):
        mapped[place_id].add(seat_id)
    seats = PlaceCurrent.objects.filter(
        entity_id__in={s for found in mapped.values() for s in found}
    )
    named = {s.entity_id: s for s in seats}
    out: dict[UUID, list[dict[str, Any]]] = {}
    for place in wanted:
        found = mapped.get(place.entity_id) or set()
        if not found and place.local_body_id:
            found = mapped.get(place.local_body_id) or set()
        listed = sorted((named[s] for s in found if s in named), key=lambda s: s.eci_number or 0)
        out[place.entity_id] = [{"id": s.public_id, "name": s.name} for s in listed]
    return out


def _named(place: PlaceCurrent) -> dict[str, Any]:
    number = place.eci_number if place.eci_number is not None else place.ward_number
    return {
        "id": place.public_id,
        "type": place.place_type_code,
        "seat_type": place.seat_type_code,
        "local_body_type": place.local_body_type_code,
        "name": place.name,
        "slug": place.slug,
        "number": number,
        "delimitation_year": place.delimitation_year,
    }


def collection(places: list[PlaceCurrent], facts: Facts) -> dict[str, Any]:
    """The places' shapes as a GeoJSON FeatureCollection, the places that have none, and the
    credit of every source."""
    ids = [p.boundary_id for p in places if p.boundary_id]
    rows = Boundary.objects.filter(id__in=ids).annotate(
        shape=_SHAPE, **{key: _edge(name) for key, name in _EDGES.items()}
    )
    shapes: dict[UUID, Any] = {b.id_id: b for b in rows}
    cited = published_facts(ids)
    seats = seats_of(places)
    features, missing, hashes = [], [], set()
    for place in places:
        shape_id = place.boundary_id
        boundary = shapes.get(shape_id) if shape_id else None
        known = cited.get(shape_id) if shape_id else None
        if boundary is None or known is None:
            missing.append(_named(place))
            continue
        ref = known.refs.get("geometry_sha256", {})
        if ref.get("source"):
            hashes.add(ref["source"])
        features.append(
            {
                "type": "Feature",
                "id": place.public_id,
                "bbox": [round(getattr(boundary, key), DIGITS) for key in "wsen"],
                "properties": {
                    **_named(place),
                    "assembly_seats": seats.get(place.entity_id, []),
                    "provisional": known.facts.get("is_provisional") is True,
                    "boundary_version": boundary.version_key,
                    "boundary": facts(known.facts.get("geometry_sha256"), ref),
                },
                "geometry": json.loads(boundary.shape),
            }
        )
    sources = credits(hashes)
    return {
        "type": "FeatureCollection",
        "features": features,
        "missing": missing,
        "sources": sources,
        "open_download": bool(sources) and all(s["open_download"] for s in sources),
    }


def credits(hashes: set[str]) -> list[dict[str, Any]]:
    """Who the shapes come from, and whether their licence lets others take them on."""
    rows = SourceCurrent.objects.filter(hash12__in=hashes).order_by("hash12")
    return [
        {
            "source": s.hash12,
            "title": s.title,
            "publisher": s.issuer_name,
            "url": s.original_url,
            "licence": s.licence_code,
            "open_download": s.licence_code in config.OPEN_LICENCES,
        }
        for s in rows
    ]


def wards_of_pin(pin: str, state: str) -> list[dict[str, Any]]:
    """Every ward of the state recorded for a PIN code; the reader picks theirs."""
    ward_ids = live(PinCodeWard.objects.filter(pin_code=pin, state_code=state)).values("ward_id")
    wards = list(
        PlaceCurrent.objects.filter(entity_id__in=ward_ids, place_type_code=PLACE_WARD).order_by(
            "local_body_id", "ward_number"
        )
    )
    seats = seats_of(wards)
    bodies = {
        b.entity_id: b
        for b in PlaceCurrent.objects.filter(
            entity_id__in={w.local_body_id for w in wards if w.local_body_id}
        )
    }
    out = []
    for ward in wards:
        body = bodies.get(ward.local_body_id) if ward.local_body_id else None
        out.append(
            {
                **_named(ward),
                "local_body": {"id": body.public_id, "name": body.name} if body else None,
                "assembly_seats": seats.get(ward.entity_id, []),
                "has_shape": ward.boundary_id is not None,
            }
        )
    return out
