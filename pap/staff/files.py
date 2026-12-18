"""Files sent to the staff edit API: source documents, images of records, place boundaries.

    POST /staff/v1/documents                  a document file, kept as a source record
    POST /staff/v1/records/{id}/images        an image of a record (portrait, symbol ...)
    GET  /staff/v1/records/{id}/boundaries    a place's boundary versions
    POST /staff/v1/records/{id}/boundaries    a new boundary version, from GeoJSON

Each is a multipart form: `file`, `reason`, and the fields named below; `source`, where
taken, is the same JSON object as in other writes, sent as text. ?check=1 checks everything
and saves nothing, and no file is written.

Files are stored once under their SHA-256 (rule 2) by pap/staff/storage.py, only when the
write commits. Their type is read from their first bytes, never from their name. A document
goes to the private archive; an image to the public media folder, as the loaders' portraits
do (dev server decision, alter 0014), with its own source record: licence unknown and not
publishable until the licence and credit are recorded (decision D1). A boundary is a valid
MultiPolygon in EPSG:4326, kept in the database; its digest (SHA-256 of the shape as
little-endian WKB) is the claim that cites the document it comes from (rule 1). A shape is
never repaired: an invalid one is refused with PostGIS's reason.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import date
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import DatabaseError, transaction
from django.utils import timezone

from pap.ingest import ids, text
from pap.ingest.constants import MAX_PHOTO_BYTES
from pap.ingest.ledger import SourceRow
from pap.staff import checks, storage
from pap.staff import registry as r
from pap.staff.edits import DEFAULT_STATE, EDITORIAL, EditError, Editor, Record, bad, parse_request

MAX_DOCUMENT_BYTES = 50 * 1024 * 1024
MAX_BOUNDARY_BYTES = 20 * 1024 * 1024
ACQUIRED_VIA = "staff_upload"

_FILE_TYPES: dict[str, tuple[str, Any]] = {
    "pdf": ("application/pdf", lambda d: d.startswith(b"%PDF-")),
    "jpg": ("image/jpeg", lambda d: d.startswith(b"\xff\xd8\xff")),
    "png": ("image/png", lambda d: d.startswith(b"\x89PNG\r\n\x1a\n")),
    "webp": ("image/webp", lambda d: d[:4] == b"RIFF" and d[8:12] == b"WEBP"),
}
DOCUMENT_TYPES = ("pdf", "jpg", "png", "webp")
IMAGE_TYPES = ("jpg", "png", "webp")

PLACE_KINDS = ("constituency", "local_body", "ward", "district")
# Which records an image role belongs to (card and hero fit any record shown on a page).
IMAGE_ROLES: dict[str, tuple[str, ...]] = {
    "portrait": ("person",),
    "party_symbol": ("party", "front"),
    "work_photo": ("work",),
    "card": ("person", "party", "front", "work", "organisation", *PLACE_KINDS),
    "hero": ("person", "party", "front", "work", "organisation", *PLACE_KINDS),
}
_VERSION_KEY = re.compile(r"[0-9a-z][0-9a-z._-]{0,39}")
_WGS84 = {
    "urn:ogc:def:crs:OGC:1.3:CRS84",
    "urn:ogc:def:crs:OGC::CRS84",
    "urn:ogc:def:crs:EPSG::4326",
    "EPSG:4326",
}
# The shape is read from GeoJSON the same way when checked and when stored.
_SHAPE_FACTS = (
    "SELECT ST_IsValid(g), ST_IsValidReason(g), encode(sha256(ST_AsBinary(g, 'NDR')), 'hex'), "
    "ST_NPoints(g), ST_XMin(g), ST_YMin(g), ST_XMax(g), ST_YMax(g) "
    "FROM (SELECT ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)) AS g) AS shape"
)
_INSERT_BOUNDARY = (
    "INSERT INTO boundary (id, state_code, place_id, version_key, geometry, geometry_sha256) "
    "VALUES (%s, %s, %s, %s, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)), "
    "decode(%s, 'hex'))"
)


@dataclass(frozen=True)
class Upload:
    name: str
    data: bytes


# ---------------------------------------------------------------- form fields


def _request(form: dict[str, Any], with_source: bool) -> Any:
    body: dict[str, Any] = {"reason": form.get("reason")}
    raw = form.get("source")
    if raw not in (None, ""):
        if not with_source:
            raise bad("this upload takes no `source`")
        try:
            body["source"] = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError as exc:
            raise bad("`source` is a JSON object sent as text") from exc
    return parse_request(body, {"reason", "source"})


def _unknown(form: dict[str, Any], allowed: set[str]) -> None:
    extra = sorted(set(form) - allowed - {"reason", "source", "file"})
    if extra:
        raise bad(f"unknown fields: {', '.join(extra)}", {"allowed": sorted(allowed)})


def _text(form: dict[str, Any], key: str, required: bool = False) -> str | None:
    raw = form.get(key)
    if raw in (None, ""):
        if required:
            raise bad(f"`{key}` is required")
        return None
    checked, problem = checks.check(r.Field(key, r.PLAIN, key), raw)
    if problem:
        raise bad(f"`{key}` {problem}")
    if problem := text.personal_data_error(checked):
        raise bad(f"`{key}` {problem}")
    return str(checked)


def _code(form: dict[str, Any], key: str, list_name: str, default: str | None = None) -> str:
    value = form.get(key) or default
    codes = checks.allowed_codes(r.Field(key, r.CODE, key, list_name=list_name))
    if value not in codes:
        raise bad(f"`{key}` is one of: {', '.join(sorted(codes))}")
    return str(value)


def _date(form: dict[str, Any], key: str) -> date | None:
    raw = form.get(key)
    if raw in (None, ""):
        return None
    checked, problem = checks.check(r.Field(key, r.DATE, key), raw)
    if problem:
        raise bad(f"`{key}` {problem}")
    return date.fromisoformat(checked)


def _flag(form: dict[str, Any], key: str) -> bool:
    raw = str(form.get(key) or "false").strip().lower()
    if raw not in {"true", "false", "1", "0", "yes", "no"}:
        raise bad(f"`{key}` is true or false")
    return raw in {"true", "1", "yes"}


def _state(editor: Editor, form: dict[str, Any]) -> str:
    state = form.get("state") or DEFAULT_STATE
    if editor.ledger.fetchone("SELECT 1 FROM state WHERE state_code = %s", (state,)) is None:
        raise bad(f"`state` {state!r} is not a known state code")
    return str(state)


def _sniff(upload: Upload | None, allowed: tuple[str, ...], limit: int) -> tuple[str, str, bytes]:
    """(extension, media type, bytes): the type is read from the file's first bytes."""
    if upload is None or not upload.data:
        raise bad("send the file as `file`")
    if len(upload.data) > limit:
        raise EditError(413, "too_large", f"The file is larger than {limit // 1024 // 1024} MB.")
    for ext in allowed:
        media_type, looks_like = _FILE_TYPES[ext]
        if looks_like(upload.data):
            return ext, media_type, upload.data
    raise EditError(
        415, "wrong_type", f"The file is not one of: {', '.join(allowed)} (read from its bytes)."
    )


def _live_record(editor: Editor, ref: str, kinds: tuple[str, ...], what: str) -> Record:
    record = editor.find(ref)
    if record.kind.code not in kinds:
        raise EditError(422, "wrong_kind", f"{record.kind.label} records have no {what}.")
    if editor.is_withdrawn(record):
        raise EditError(409, "withdrawn", "This record is withdrawn; restore it first.")
    return record


# ---------------------------------------------------------------- documents


def add_document(editor: Editor, using: str, upload: Upload | None, form: dict[str, Any]) -> Any:
    """A document file as a source record (or the one already kept for the same bytes)."""
    store = storage.archive()
    _unknown(
        form,
        {
            "title",
            "publisher",
            "record_type",
            "document_on",
            "official_reference",
            "original_url",
            "licence",
            "link_only",
            "state",
        },
    )
    _request(form, with_source=False)
    ext, media_type, data = _sniff(upload, DOCUMENT_TYPES, MAX_DOCUMENT_BYTES)
    sha = hashlib.sha256(data).hexdigest()
    public_id = ids.source(sha)
    title = _text(form, "title", required=True)
    publisher = _text(form, "publisher", required=True)
    record_type = _code(form, "record_type", "document_type", default="other")
    licence = _code(form, "licence", "licence", default="unknown")
    document_on = _date(form, "document_on")
    reference = _text(form, "official_reference")
    url = None
    if form.get("original_url"):
        url, problem = checks.check(r.Field("original_url", r.URL, "Link"), form["original_url"])
        if problem:
            raise bad(f"`original_url` {problem}")
    publishable = not _flag(form, "link_only")
    state = _state(editor, form)
    kept = editor.ledger.fetchone(
        "SELECT e.state_code, c.hash12 FROM entity e "
        "LEFT JOIN source_current c ON c.entity_id = e.id WHERE e.public_id = %s",
        (public_id,),
    )
    if kept is not None and kept[1]:
        return {"id": public_id, "hash12": kept[1], "created": False}
    if kept is not None:
        state = kept[0]  # the same bytes sent as an image first: one record, its state
    entity_id = editor.ledger.entity(public_id, "source_record", state)
    key = f"{sha}.{ext}"
    editor.ledger.cursor.execute(
        "INSERT INTO source_record (id, state_code, sha256, archive_key, media_type, size_bytes, "
        "record_type_code, title, issuer_name, official_reference, document_on, original_url, "
        "licence_code, publishable, collected_at, acquired_via_code) VALUES (%s, %s, %s, %s, "
        "%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now(), %s) ON CONFLICT (id, state_code) "
        "DO NOTHING",
        (
            entity_id,
            state,
            bytes.fromhex(sha),
            key,
            media_type,
            len(data),
            record_type,
            json.dumps({"en": title}, ensure_ascii=False),
            json.dumps({"en": publisher}, ensure_ascii=False),
            reference,
            document_on,
            url,
            licence,
            publishable,
            ACQUIRED_VIA,
        ),
    )
    editor.ledger.upsert_current(
        "source_current",
        entity_id,
        public_id,
        state,
        {
            "hash12": sha[:12],
            "record_type_code": record_type,
            "title": {"en": title},
            "issuer_name": {"en": publisher},
            "official_reference": reference,
            "document_on": document_on,
            "original_url": url,
            "licence_code": licence,
            "language_tags": [],
            "sha256_hex": sha,
            "media_type": media_type,
            "size_bytes": len(data),
            "collected_at": timezone.now(),
            "is_archived": True,
            "has_searchable_text": False,
        },
        {},
    )
    store.save_on_commit(key, data, using)
    return {
        "id": public_id,
        "hash12": sha[:12],
        "created": True,
        "media_type": media_type,
        "size_bytes": len(data),
        "publishable": publishable,
    }


# ---------------------------------------------------------------- images


def add_image(
    editor: Editor, using: str, ref: str, upload: Upload | None, form: dict[str, Any]
) -> Any:
    """An image of a record. A person's newest live portrait is the one their page shows."""
    store = storage.media()
    kind = r.kind_of("entity_image")
    if kind is None:
        raise RuntimeError("the entity_image kind is not registered")
    _unknown(form, {"image_role", *(f.key for f in kind.fields)})
    request = _request(form, with_source=True)
    record = _live_record(editor, ref, tuple(sorted(set().union(*IMAGE_ROLES.values()))), "image")
    role = _code(form, "image_role", "image_role")
    if record.kind.code not in IMAGE_ROLES.get(role, ()):
        raise bad(f"a {role} image is not for {record.kind.label} records")
    values = {f.key: form.get(f.key) for f in kind.fields if form.get(f.key) not in (None, "")}
    if not values.get("alt.en"):
        raise bad("`alt.en` is required (what the image shows, for readers who cannot see it)")
    cleaned = editor.check_values(kind, values)
    ext, media_type, data = _sniff(upload, IMAGE_TYPES, MAX_PHOTO_BYTES)
    sha = hashlib.sha256(data).hexdigest()
    key = f"{sha}.{ext}"
    public_id = ids.image(record.public_id, role, sha[:12])
    if editor.ledger.fetchone("SELECT 1 FROM entity WHERE public_id = %s", (public_id,)):
        raise EditError(
            409, "already_added", "This image is on the record already.", {"id": public_id}
        )
    known = editor.ledger.fetchone(
        "SELECT state_code FROM entity WHERE public_id = %s", (ids.source(sha),)
    )
    file_state = known[0] if known else record.state
    photo = SimpleNamespace(
        sha256=sha, archive_key=key, media_type=media_type, size_bytes=len(data)
    )
    file_source = editor.ledger.photo_source(photo, cleaned["alt.en"], file_state, ACQUIRED_VIA)
    image_id = editor.ledger.entity_image(
        record.entity_id, record.public_id, file_source, record.state, role, sha[:12]
    )
    # The description and credit are ours unless a document (a permission letter) is named.
    source = (
        editor.source(record.state, request.source)
        if request.source
        else SourceRow(file_source, file_state, sha[:12], EDITORIAL, False)
    )
    today = timezone.localdate()
    written = {}
    for f in kind.fields:
        if cleaned.get(f.key) is None:
            continue
        claim = editor.ledger.correct(
            image_id,
            record.state,
            f.key,
            cleaned[f.key],
            today,
            source,
            {"via": "staff_console"},
            request.reason,
        )
        written[f.key] = {"value": cleaned[f.key], "claim_id": claim["claim"]}
    store.save_on_commit(key, data, using)
    editor.after_change(Record(image_id, public_id, kind, record.state))
    return {
        "id": public_id,
        "kind": "entity_image",
        "created": True,
        "subject": record.public_id,
        "file": key,
        "url": f"{settings.MEDIA_BASE_URL}/{key}" if settings.MEDIA_BASE_URL else None,
        "values": written,
    }


# ---------------------------------------------------------------- boundaries


def _position(point: Any) -> list[float]:
    if not isinstance(point, list) or len(point) not in (2, 3):
        raise bad("a position is [longitude, latitude]")
    if any(isinstance(n, bool) or not isinstance(n, int | float) for n in point):
        raise bad("a position holds numbers only")
    lon, lat = float(point[0]), float(point[1])
    if not (math.isfinite(lon) and math.isfinite(lat)):
        raise bad("a position holds finite numbers only")
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise bad(
            f"[{lon}, {lat}] is not longitude, latitude in degrees (EPSG:4326, longitude first)"
        )
    return [lon, lat]  # a height is dropped: boundaries are flat


def _polygon(rings: Any) -> list[list[list[float]]]:
    if not isinstance(rings, list) or not rings:
        raise bad("a polygon is a list of rings")
    out = []
    for ring in rings:
        if not isinstance(ring, list) or len(ring) < 4:
            raise bad("a ring has at least 4 positions")
        points = [_position(p) for p in ring]
        if points[0] != points[-1]:
            raise bad("a ring ends where it starts")
        out.append(points)
    return out


def _crs(doc: dict[str, Any]) -> None:
    crs = doc.get("crs")
    if crs is None:
        return
    name = (crs.get("properties") or {}).get("name") if isinstance(crs, dict) else None
    if name not in _WGS84:
        raise bad("the shape must be in longitude and latitude (EPSG:4326 / CRS84)")


def read_geometry(data: bytes) -> dict[str, Any]:
    """The one Polygon or MultiPolygon of a GeoJSON file, checked, as a MultiPolygon."""
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise bad("the file is not GeoJSON (UTF-8 JSON)") from exc
    if not isinstance(doc, dict):
        raise bad("the file is not GeoJSON")
    _crs(doc)
    if doc.get("type") == "FeatureCollection":
        features = doc.get("features")
        if not isinstance(features, list) or len(features) != 1:
            count = len(features) if isinstance(features, list) else 0
            raise bad(f"send one feature per boundary (this file has {count})")
        doc = features[0]
        if not isinstance(doc, dict):
            raise bad("the feature is not a GeoJSON object")
        _crs(doc)
    if doc.get("type") == "Feature":
        doc = doc.get("geometry")
        if not isinstance(doc, dict):
            raise bad("the feature has no shape")
    kind = doc.get("type")
    if kind == "Polygon":
        polygons = [_polygon(doc.get("coordinates"))]
    elif kind == "MultiPolygon":
        parts = doc.get("coordinates")
        if not isinstance(parts, list) or not parts:
            raise bad("a MultiPolygon is a list of polygons")
        polygons = [_polygon(p) for p in parts]
    else:
        raise bad(f"a boundary is a Polygon or MultiPolygon, not {kind!r}")
    return {"type": "MultiPolygon", "coordinates": polygons}


def add_boundary(
    editor: Editor, using: str, ref: str, upload: Upload | None, form: dict[str, Any]
) -> Any:
    kind = r.kind_of("boundary")
    if kind is None:
        raise RuntimeError("the boundary kind is not registered")
    _unknown(form, {"version_key", "version_on", "is_provisional"})
    request = _request(form, with_source=True)
    if not request.source:
        raise bad("a boundary needs a `source` (the document the shape comes from)")
    record = _live_record(editor, ref, PLACE_KINDS, "boundary")
    version_key = str(form.get("version_key") or "")
    if not _VERSION_KEY.fullmatch(version_key):
        raise bad(
            "`version_key` names this version: lower case letters, digits, '.', '_' or '-' "
            '(for example "2025" or "sec-2025-draft"), at most 40'
        )
    version_on = _date(form, "version_on")
    provisional = _flag(form, "is_provisional")
    if upload is None or not upload.data:
        raise bad("send the GeoJSON file as `file`")
    if len(upload.data) > MAX_BOUNDARY_BYTES:
        raise EditError(413, "too_large", "The file is larger than 20 MB.")
    shape = json.dumps(read_geometry(upload.data))
    try:
        with transaction.atomic(using=using):  # PostGIS may still refuse the shape
            found = editor.ledger.fetch_required(_SHAPE_FACTS, (shape,))
    except DatabaseError as exc:
        raise bad("the shape could not be read") from exc
    valid, why, sha, points, *bounds = found
    if not valid:
        raise EditError(
            422, "invalid_shape", f"The shape is not valid: {why}. Fix it in the source tool."
        )
    public_id = ids.boundary(record.public_id, version_key)
    if editor.ledger.fetchone("SELECT 1 FROM entity WHERE public_id = %s", (public_id,)):
        raise EditError(
            409, "taken", f"This place has a version {version_key!r} already.", {"id": public_id}
        )
    same = editor.ledger.fetchone(
        "SELECT e.public_id FROM boundary b JOIN entity e ON e.id = b.id "
        "WHERE b.place_id = %s AND b.geometry_sha256 = decode(%s, 'hex')",
        (record.entity_id, sha),
    )
    if same:
        raise EditError(
            409, "same_shape", "This place has this exact shape already.", {"id": same[0]}
        )
    source = editor.source(record.state, request.source)
    boundary_id = editor.ledger.entity(public_id, "boundary", record.state)
    editor.ledger.cursor.execute(
        _INSERT_BOUNDARY,
        (boundary_id, record.state, record.entity_id, version_key, shape, sha),
    )
    today = timezone.localdate()
    valid_from = min(version_on, today) if version_on else today
    values: dict[str, Any] = {"geometry_sha256": sha, "is_provisional": provisional}
    if version_on:
        values["version_on"] = version_on.isoformat()
    locator: dict[str, Any] = {"via": "staff_console"}
    page = request.source.get("page")
    if isinstance(page, int) and not isinstance(page, bool) and page > 0:
        locator["page"] = page
    for key, value in values.items():
        editor.ledger.correct(
            boundary_id, record.state, key, value, valid_from, source, locator, request.reason
        )
    editor.after_change(Record(boundary_id, public_id, kind, record.state))
    return {
        "id": public_id,
        "kind": "boundary",
        "created": True,
        "place": record.public_id,
        "sha256": sha,
        "points": points,
        "bounds": [float(b) for b in bounds],
        "publishable": source.publishable,
        "source": source.hash12 or None,
    }


def boundaries(editor: Editor, ref: str) -> dict[str, Any]:
    record = editor.find(ref)
    if record.kind.code not in PLACE_KINDS:
        raise EditError(422, "wrong_kind", f"{record.kind.label} records have no boundary.")
    shown = editor.ledger.fetchone(
        "SELECT boundary_id FROM place_current WHERE entity_id = %s", (record.entity_id,)
    )
    editor.ledger.cursor.execute(
        "SELECT b.id, e.public_id, b.version_key, encode(b.geometry_sha256, 'hex'), "
        "ST_NPoints(b.geometry), round((ST_Area(b.geometry::geography) / 1e6)::numeric, 3), "
        "b.created_at FROM boundary b JOIN entity e ON e.id = b.id WHERE b.place_id = %s "
        "ORDER BY b.created_at DESC, b.id DESC",
        (record.entity_id,),
    )
    rows = editor.ledger.cursor.fetchall()
    withdrawn = editor.withdrawn_among([UUID(str(row[0])) for row in rows])
    return {
        "place": record.public_id,
        "boundaries": [
            {
                "id": public_id,
                "version_key": version_key,
                "sha256": sha,
                "points": points,
                "area_km2": float(area),
                "added_at": at.isoformat(),
                "withdrawn": UUID(str(bid)) in withdrawn,
                "shown": bool(shown and shown[0] and UUID(str(shown[0])) == UUID(str(bid))),
            }
            for bid, public_id, version_key, sha, points, area, at in rows
        ],
    }
