"""The public map in the console: its settings, and shapes that wait for an admin.

An editor uploads a GeoJSON file of place shapes. Each shape is matched to a place by an
official identifier, checked, and kept in map_upload_item: nothing is public yet. An admin
reads the report and publishes the upload (all of its shapes or none), or takes a published one
back, which brings back the shapes shown before it. A shape becomes a `boundary` record with
its claims only when it is published, because the projector shows a place's newest one at once.

Nothing is overwritten: an upload never changes, its events are appended, and taking back is
the usual withdrawal (rule 7).
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from django.db import DatabaseError, transaction
from django.utils import timezone

from pap.api.maps import config
from pap.ingest import ids, text
from pap.ingest.collection.resolve import name_key
from pap.ingest.ledger import SourceRow
from pap.shared.constants import WITHDRAWN
from pap.staff import checks, files
from pap.staff import registry as r
from pap.staff import warnings as warn
from pap.staff.edits import EDITORIAL, EditError, Editor, Record, bad, parse_request

LEVELS = ("district", "pc", "ac", "local_body", "ward")
DATED_LEVELS = ("pc", "ac", "ward")  # their IDs hold a delimitation year
READY, SAME, REFUSED = "ready", "same", "refused"
WAITING, PUBLISHED, TAKEN_BACK = "waiting", "published", "taken_back"
MAX_SHAPES = 5000
MAX_LISTED = 200
AREA_CHANGE = 0.20
OVERLAP = 0.01  # of the smaller neighbour
MIN_PART = 1e-12
PIECE_DIGITS = 6

# Longitude and latitude a state's shapes lie in: west, south, east, north. Anything outside is
# a wrong file or a swapped pair. A state not listed here is checked against India.
INDIA = (68.0, 6.0, 98.0, 38.0)
STATE_AREA = {"kl": (74.8, 8.1, 77.5, 12.9)}

SETTING_LABELS = {
    config.ENABLED: "Map",
    config.LEVELS: "Levels shown",
    config.BACKGROUND: "Street background",
    config.USE_LOCATION: "Use my location",
    config.PIN_SEARCH: "PIN code search",
    config.START_PLACE: "Starting place",
    config.NOTICE: "Notice on provisional boundaries",
}

_LEVEL_SQL = {
    "district": "p.place_type_code = 'district'",
    "pc": "p.seat_type_code = 'pc'",
    "ac": "p.seat_type_code = 'ac'",
    "local_body": "p.place_type_code = 'local_body'",
    "ward": "p.place_type_code = 'ward'",
}


# ---------------------------------------------------------------- settings


def settings(editor: Editor, state: str) -> dict[str, Any]:
    """Every setting of a state's map with who changed it last, and the choices offered."""
    state = files._state(editor, {"state": state})
    editor.ledger.cursor.execute(
        "SELECT DISTINCT ON (m.code) m.code, m.value, m.created_at, u.display_name, m.reason, "
        'm.id FROM map_setting m JOIN "user" u ON u.id = m.created_by '
        "WHERE m.state_code = %s ORDER BY m.code, m.id DESC",
        (state,),
    )
    changed = {row[0]: row[1:] for row in editor.ledger.cursor.fetchall()}
    listed = []
    for code, default in config.DEFAULTS.items():
        row = changed.get(code)
        listed.append(
            {
                "code": code,
                "label": SETTING_LABELS[code],
                "value": _json(row[0]) if row else default,
                "changed_at": row[1].isoformat() if row else None,
                "changed_by": row[2] if row else None,
                "reason": _json(row[3]) if row else None,
            }
        )
    counts = editor.ledger.fetch_required(
        "SELECT count(*) FILTER (WHERE p.boundary_id IS NOT NULL), "
        "count(*) FILTER (WHERE p.boundary_id IS NULL AND EXISTS "
        "(SELECT 1 FROM boundary b WHERE b.place_id = p.entity_id)) "
        "FROM place_current p WHERE p.state_code = %s",
        (state,),
    )
    return {
        "state": state,
        # Send it back with a change: a stale one means someone else changed a setting.
        "version": str(max((str(row[4]) for row in changed.values()), default="")),
        "settings": listed,
        "choices": {
            "levels": list(config.MAP_LEVELS),
            "backgrounds": [
                {"code": b.code, "label": b.label, "set_up": config.is_set_up(b)}
                for b in config.backgrounds().values()
            ],
        },
        "places_with_a_shape": int(counts[0]),
        "places_with_hidden_shapes": int(counts[1]),
        "pin_coverage": _pins(editor, state),
    }


def set_settings(editor: Editor, body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise bad("send a JSON object")
    request = parse_request(
        {k: v for k, v in body.items() if k not in ("state", "version", "settings")}, {"reason"}
    )
    state = files._state(editor, body)
    editor.allow(state)
    wanted = body.get("settings")
    if not isinstance(wanted, dict) or not wanted:
        raise bad("send the settings to change, like {'settings': {'enabled': true}}")
    if unknown := sorted(set(wanted) - set(config.DEFAULTS)):
        raise bad(f"unknown settings: {', '.join(unknown)}", {"allowed": list(config.DEFAULTS)})
    _one_at_a_time(editor, state)
    before = settings(editor, state)
    if body.get("version") != before["version"]:
        raise EditError(
            409,
            "changed_meanwhile",
            "Someone changed the map settings after you opened them. Reload and try again.",
            {"version": before["version"]},
        )
    now = {s["code"]: s["value"] for s in before["settings"]}
    after = {**now, **{code: _setting(editor, state, code, v) for code, v in wanted.items()}}
    if after[config.ENABLED] and not before["places_with_a_shape"]:
        raise EditError(
            409, "no_shapes", "The map cannot be turned on: no shapes are published yet."
        )
    for code, value in after.items():
        if value != now[code]:
            editor.ledger.cursor.execute(
                "INSERT INTO map_setting (state_code, code, value, reason) VALUES (%s, %s, %s, %s)",
                (state, code, json.dumps(value), json.dumps(request.reason)),
            )
    return settings(editor, state)


def _setting(editor: Editor, state: str, code: str, value: Any) -> Any:
    """One setting's new value, checked."""
    if code in (config.ENABLED, config.USE_LOCATION, config.PIN_SEARCH):
        if type(value) is not bool:
            raise bad(f"`{code}` is true or false")
        if code == config.PIN_SEARCH and value and not _pins(editor, state)["pin_codes"]:
            raise EditError(
                409, "no_pin_data", "PIN search cannot be turned on: no PIN codes are loaded yet."
            )
        return value
    if code == config.LEVELS:
        if not isinstance(value, list) or any(v not in config.MAP_LEVELS for v in value):
            raise bad(f"`levels` is a list of: {', '.join(config.MAP_LEVELS)}")
        if not value:
            raise bad("at least one level must be shown; to hide everything, turn the map off")
        return [level for level in config.MAP_LEVELS if level in value]
    if code == config.BACKGROUND:
        found = config.backgrounds().get(value) if isinstance(value, str) else None
        if found is None:
            raise bad(f"`background` is one of: {', '.join(config.backgrounds())}")
        if not config.is_set_up(found):
            raise EditError(
                409, "not_set_up", f"{found.label} is not set up on this server (its file address)."
            )
        return value
    if code == config.NOTICE:
        return _notice(value)
    return _start_place(editor, state, value)


def _notice(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) != {"en", "ml"}:
        raise bad("`notice` needs both languages: {'en': ..., 'ml': ...}")
    out = {}
    for tag in ("en", "ml"):
        checked, problem = checks.check(r.Field(f"notice.{tag}", r.TEXT, "Notice"), value[tag])
        if not problem and not str(checked or "").strip():
            problem = "is empty"
        if not problem and len(str(checked)) > 300:
            problem = "is longer than 300 characters"
        if problem:
            raise bad(f"`notice.{tag}` {problem}")
        out[tag] = str(checked)
    return out


def _start_place(editor: Editor, state: str, value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise bad("`start_place` is a place's ID, or null for the whole mapped area")
    row = editor.ledger.fetchone(
        "SELECT boundary_id IS NOT NULL, seat_type_code IS NOT NULL "
        "OR place_type_code = 'district' FROM place_current "
        "WHERE public_id = %s AND state_code = %s",
        (value, state),
    )
    if row is None or not row[1]:
        raise bad("`start_place` is a seat or a district of this state")
    if not row[0]:
        raise EditError(
            409, "no_shape", "The map cannot start there: this place has no published shape."
        )
    return value


def _pins(editor: Editor, state: str) -> dict[str, int]:
    """What PIN search would find: links not withdrawn, to wards that are published."""
    editor.ledger.cursor.execute(
        "SELECT l.id, l.pin_code, l.ward_id FROM pin_code_ward l "
        "JOIN place_current p ON p.entity_id = l.ward_id AND p.place_type_code = 'ward' "
        "WHERE l.state_code = %s",
        (state,),
    )
    rows = editor.ledger.cursor.fetchall()
    gone = editor.withdrawn_among([row[0] for row in rows])
    kept = [row for row in rows if row[0] not in gone]
    wards = editor.ledger.fetch_required(
        "SELECT count(*) FROM place_current WHERE place_type_code = 'ward' AND state_code = %s",
        (state,),
    )
    return {
        "pin_codes": len({row[1] for row in kept}),
        "wards_with_a_pin": len({row[2] for row in kept}),
        "wards": int(wards[0]),
    }


def _one_at_a_time(editor: Editor, state: str) -> None:
    """One settings change, publish or take-back of a state's map at a time."""
    editor.ledger.cursor.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"map:{state}",)
    )


# ---------------------------------------------------------------- uploading


@dataclass
class _Place:
    entity_id: UUID
    public_id: str
    name: dict[str, str]
    shown: UUID | None


@dataclass
class _Row:
    number: int
    label: str
    place: _Place | None = None
    outcome: str = REFUSED
    problems: list[dict[str, Any]] | None = None
    shape: str | None = None
    sha: str | None = None
    boundary: UUID | None = None
    given: str = ""  # the name in the file

    def problem(self, code: str, message: str) -> None:
        self.problems = [*(self.problems or []), _problem(self, code, message, True)]


def _problem(row: _Row, code: str, message: str, refused: bool) -> dict[str, Any]:
    return {
        "row": row.number,
        "label": row.label,
        "place": row.place.public_id if row.place else None,
        "code": code,
        "message": message,
        "refused": refused,
    }


class _RowError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def add_upload(
    editor: Editor, using: str, upload: files.Upload | None, form: dict[str, Any]
) -> dict[str, Any]:
    """Check a file of shapes and keep it for an admin. Shapes that cannot be used are left
    out and named in the report; a file with nothing to publish is refused."""
    files._unknown(
        form, {"state", "level", "delimitation_year", "version_key", "version_on", "is_provisional"}
    )
    request = files._request(form, with_source=True)
    if not request.source:
        raise bad("name the `source` of the shapes (the document or map they come from)")
    state = files._state(editor, form)
    editor.allow(state)
    level = str(form.get("level") or "")
    if level not in LEVELS:
        raise bad(f"`level` is one of: {', '.join(LEVELS)}")
    year = _year(form, level)
    version_key = version(form)
    version_on = files._date(form, "version_on")
    if upload is None or not upload.data:
        raise bad("send the GeoJSON file as `file`")
    if len(upload.data) > files.MAX_BOUNDARY_BYTES:
        raise EditError(413, "too_large", "The file is larger than 20 MB.")
    features = _features(upload.data)
    source = editor.source(state, request.source)
    rows = _match(editor, state, level, year, features)
    _shapes(editor, using, state, version_key, features, rows)
    if not any(row.outcome != REFUSED for row in rows):
        problems = [p for row in rows for p in row.problems or []]
        raise EditError(
            422,
            "nothing_usable",
            "No shape in this file can be used.",
            {"count": len(problems), "problems": problems[:MAX_LISTED]},
        )
    if not any(row.outcome == READY for row in rows):
        return {"created": False, "status": "unchanged", "counts": _counts(rows), "problems": []}
    upload_id = _keep(
        editor,
        state=state,
        level=level,
        version_key=version_key,
        version_on=version_on,
        provisional=files._flag(form, "is_provisional"),
        source=source,
        locator=editor._locator(request),
        upload=upload,
        reason=request.reason,
        rows=rows,
        whole_level=year if level in DATED_LEVELS else 0,
    )
    return {"created": True, **read_upload(editor, upload_id)}


def add_one(
    editor: Editor, record: Record, upload: files.Upload, form: dict[str, Any],
    request: Any, version_key: str, version_on: date | None, shape: str, sha: str,
) -> tuple[UUID, SourceRow]:  # fmt: skip
    """One place's own shape (POST records/{id}/boundaries), kept for an admin like a file."""
    source = editor.source(record.state, request.source)
    found = editor.ledger.fetch_required(
        "SELECT p.name, p.boundary_id, coalesce(p.seat_type_code, p.place_type_code) "
        "FROM place_current p WHERE p.entity_id = %s",
        (record.entity_id,),
    )
    shown = UUID(str(found[1])) if found[1] else None
    name = _json(found[0]) or {}
    place = _Place(record.entity_id, record.public_id, name, shown)
    row = _Row(1, name.get("en") or record.public_id, place, READY, None, shape, sha)
    upload_id = _keep(
        editor,
        state=record.state,
        level=str(found[2]),
        version_key=version_key,
        version_on=version_on,
        provisional=files._flag(form, "is_provisional"),
        source=source,
        locator=editor._locator(request),
        upload=upload,
        reason=request.reason,
        rows=[row],
        whole_level=None,
    )
    return upload_id, source


def version(form: dict[str, Any]) -> str:
    key = str(form.get("version_key") or "")
    if not files._VERSION_KEY.fullmatch(key):
        raise bad(
            "`version_key` names this version: lower case letters, digits, '.', '_' or '-' "
            '(for example "2025" or "sec-2025-draft"), at most 40'
        )
    return key


def _year(form: dict[str, Any], level: str) -> int | None:
    raw = str(form.get("delimitation_year") or "").strip()
    if level not in DATED_LEVELS:
        if raw:
            raise bad("`delimitation_year` is for seats and wards only")
        return None
    if not raw.isdigit() or not 1950 <= int(raw) <= 2100:
        raise bad("`delimitation_year` is the year of the seats or wards in the file, like 2025")
    return int(raw)


def _features(data: bytes) -> list[dict[str, Any]]:
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise bad("the file is not GeoJSON (UTF-8 JSON)") from exc
    if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection":
        raise bad("the file is a GeoJSON FeatureCollection, one feature for each place")
    files._crs(doc)
    found = doc.get("features")
    if not isinstance(found, list) or not found:
        raise bad("the file has no features")
    if len(found) > MAX_SHAPES:
        raise bad(f"the file has {len(found)} shapes; send at most {MAX_SHAPES} at a time")
    if any(not isinstance(f, dict) or not isinstance(f.get("properties"), dict) for f in found):
        raise bad("every feature needs `properties` with the place's ID or official code")
    return found


def _plain(value: Any) -> str:
    """A code as text: 7, 7.0 and " 7 " are one ward number."""
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _given(properties: dict[str, Any]) -> str:
    name = " ".join(_plain(properties.get("name") or properties.get("ward_name")).split())[:120]
    return "" if text.personal_data_error(name) else name


def _label(properties: dict[str, Any], number: int) -> str:
    for key in ("name", "name_en", "ward_name", "place_id", "sec_code", "lgd_code"):
        found = " ".join(_plain(properties.get(key)).split())[:120]
        if found and not text.personal_data_error(found):
            ward = _plain(properties.get("ward_number"))
            return f"{found} (ward {ward})" if ward.isdigit() and key != "place_id" else found
    return f"Shape {number}"


class _Places:
    """The places of one level, by the identifiers a file may name them with."""

    def __init__(self, editor: Editor, state: str, level: str, year: int | None) -> None:
        self.editor, self.state, self.level, self.year = editor, state, level, year
        cursor = editor.ledger.cursor
        cursor.execute(
            "SELECT p.entity_id, p.public_id, p.name, p.boundary_id, p.lgd_code, "  # noqa: S608 - constant SQL only
            "p.local_body_id, p.ward_number, p.delimitation_year FROM place_current p "
            f"WHERE p.state_code = %s AND {_LEVEL_SQL[level]}",
            (state,),
        )
        self.by_id: dict[str, tuple[_Place, Any]] = {}
        self.by_lgd: dict[str, list[str]] = defaultdict(list)
        self.by_ward: dict[tuple[UUID, str], list[str]] = defaultdict(list)
        for eid, public_id, name, shown, lgd, body, ward, dated in cursor.fetchall():
            place = _Place(
                UUID(str(eid)), public_id, _json(name) or {}, UUID(str(shown)) if shown else None
            )
            self.by_id[public_id] = (place, dated)
            if lgd:
                self.by_lgd[str(lgd)].append(public_id)
            if level == "ward" and dated == year:
                self.by_ward[(UUID(str(body)), str(ward))].append(public_id)
        self.bodies: dict[str, list[UUID]] = defaultdict(list)
        if level == "ward":
            cursor.execute(
                "SELECT lgd_code, entity_id FROM place_current WHERE state_code = %s "
                "AND place_type_code = 'local_body' AND lgd_code IS NOT NULL",
                (state,),
            )
            for lgd, eid in cursor.fetchall():
                self.bodies[str(lgd)].append(UUID(str(eid)))
        cursor.execute(
            "SELECT DISTINCT external_key, entity_id FROM external_id WHERE state_code = %s "
            "AND system_code = 'sec_local_body' AND retired_at IS NULL",
            (state,),
        )
        self.sec: dict[str, list[UUID]] = defaultdict(list)
        for key, eid in cursor.fetchall():
            self.sec[str(key).upper()].append(UUID(str(eid)))
        self.by_entity = {p.entity_id: pid for pid, (p, _) in self.by_id.items()}

    def find(self, properties: dict[str, Any]) -> _Place:
        """By PAP ID, then LGD code, then SEC code (a ward: with its number). Never by name."""
        place_id = _plain(properties.get("place_id"))
        lgd = _plain(properties.get("lgd_code"))
        sec = _plain(properties.get("sec_code")).upper()
        if place_id:
            found = [place_id] if place_id in self.by_id else []
        elif self.level == "ward":
            number = _plain(properties.get("ward_number"))
            if not (lgd or sec) or not number:
                raise _RowError(
                    "no_identifier",
                    "A ward needs `place_id`, or `ward_number` with its local body's `lgd_code` "
                    "or `sec_code`.",
                )
            bodies = self.bodies.get(lgd, []) if lgd else self.sec.get(sec, [])
            found = [p for b in bodies for p in self.by_ward.get((b, number), [])]
        elif lgd:
            found = self.by_lgd.get(lgd, [])
        elif sec and self.level == "local_body":
            found = [self.by_entity[e] for e in self.sec.get(sec, []) if e in self.by_entity]
        else:
            raise _RowError(
                "no_identifier", "The shape names no place: give `place_id` or an official code."
            )
        if len(found) > 1:
            raise _RowError("several_places", "This code fits more than one place: use `place_id`.")
        if not found:
            raise _RowError(
                "unknown_place",
                f"No {self._what()} in PAP has this ID or code (or it is withdrawn).",
            )
        place, dated = self.by_id[found[0]]
        if self.level in DATED_LEVELS and dated != self.year:
            raise _RowError(
                "wrong_year",
                f"This place belongs to the {dated} delimitation, not {self.year}: the same "
                "number is a different area.",
            )
        return place

    def _what(self) -> str:
        names = {"pc": "Lok Sabha seat", "ac": "Assembly seat", "local_body": "local body"}
        what = names.get(self.level, self.level)
        return f"{what} of {self.year}" if self.year else what


def _match(
    editor: Editor, state: str, level: str, year: int | None, features: list[dict[str, Any]]
) -> list[_Row]:
    places = _Places(editor, state, level, year)
    rows = []
    for number, feature in enumerate(features, start=1):
        properties = feature["properties"]
        row = _Row(number, _label(properties, number), given=_given(properties))
        rows.append(row)
        try:
            row.place = places.find(properties)
            if properties.get("is_partial") not in (None, False, "", 0, "false", "False"):
                raise _RowError(
                    "partial", "The shape is only a part of the place, so it is not used."
                )
        except _RowError as exc:
            row.problem(exc.code, exc.message)
    named: dict[UUID, list[_Row]] = defaultdict(list)
    for row in rows:
        if row.place and not row.problems:
            named[row.place.entity_id].append(row)
    for same in named.values():
        if len(same) > 1:
            listed = ", ".join(str(row.number) for row in same)
            for row in same:
                row.problem(
                    "twice", f"Shapes {listed} are the same place: join them into one shape."
                )
    return rows


def _shapes(
    editor: Editor,
    using: str,
    state: str,
    version_key: str,
    features: list[dict[str, Any]],
    rows: list[_Row],
) -> None:
    """Read each matched shape, and compare it with the versions its place has already."""
    held = _versions(editor, [row.place.entity_id for row in rows if row.place])
    for row in rows:
        if row.problems or row.place is None:
            continue
        try:
            row.shape, row.sha = _shape(editor, using, state, features[row.number - 1])
            row.outcome, row.boundary = _compare(row, held[row.place.entity_id], version_key)
        except _RowError as exc:
            row.outcome = REFUSED
            row.problem(exc.code, exc.message)


def _shape(editor: Editor, using: str, state: str, feature: dict[str, Any]) -> tuple[str, str]:
    try:
        shape = json.dumps(files.shape_of(feature.get("geometry")))
    except EditError as exc:
        raise _RowError("bad_shape", f"The shape cannot be read: {exc.message}.") from exc
    try:
        with transaction.atomic(using=using):  # PostGIS may still refuse the shape
            found = editor.ledger.fetch_required(files._SHAPE_FACTS, (shape,))
    except DatabaseError as exc:
        raise _RowError("bad_shape", "The shape cannot be read.") from exc
    valid, why, sha, _points, *edges = found
    if not valid:
        raise _RowError("invalid_shape", f"The shape is not valid: {why}.")
    west, south, east, north = (float(e) for e in edges)
    area = STATE_AREA.get(state, INDIA)
    if not _inside((west, south, east, north), area):
        if _inside((south, west, north, east), area):
            raise _RowError(
                "swapped", "Latitude and longitude are the wrong way round (longitude is first)."
            )
        raise _RowError("outside_state", "The shape lies outside the state.")
    return shape, sha


def _inside(edges: tuple[float, ...], area: tuple[float, ...]) -> bool:
    return (
        edges[0] >= area[0] and edges[1] >= area[1] and edges[2] <= area[2] and edges[3] <= area[3]
    )


def _versions(editor: Editor, place_ids: list[UUID]) -> dict[UUID, list[tuple[UUID, str, str]]]:
    held: dict[UUID, list[tuple[UUID, str, str]]] = defaultdict(list)
    if place_ids:
        editor.ledger.cursor.execute(
            "SELECT place_id, id, version_key, encode(geometry_sha256, 'hex') FROM boundary "
            "WHERE place_id = ANY(%s)",
            ([str(i) for i in place_ids],),
        )
        for place, boundary, key, sha in editor.ledger.cursor.fetchall():
            held[UUID(str(place))].append((UUID(str(boundary)), key, sha))
    return held


def _compare(
    row: _Row, held: list[tuple[UUID, str, str]], version_key: str
) -> tuple[str, UUID | None]:
    """same: the shape shown now is this one. Otherwise ready, unless the version name is
    taken: a name means one shape for ever, so it may only bring back that very shape."""
    shown = row.place.shown if row.place else None
    if any(boundary == shown and sha == row.sha for boundary, _, sha in held):
        return SAME, shown
    for boundary, key, sha in held:
        if key == version_key:
            if sha != row.sha:
                raise _RowError(
                    "version_taken",
                    f"This place has another shape named {version_key!r}: use a new version name.",
                )
            return READY, boundary
    return READY, None


def _keep(
    editor: Editor,
    *,
    state: str,
    level: str,
    version_key: str,
    version_on: date | None,
    provisional: bool,
    source: SourceRow,
    locator: dict[str, Any],
    upload: files.Upload,
    reason: dict[str, str],
    rows: list[_Row],
    whole_level: int | None,
) -> UUID:
    """Store the shapes, look at them together, then write the upload with its problems.
    `whole_level`: the delimitation year (0: undated) when the file covers a level."""
    cursor = editor.ledger.cursor
    upload_id = UUID(str(editor.ledger.fetch_required("SELECT pap_uuidv7()")[0]))
    cursor.executemany(
        "INSERT INTO map_upload_item (upload_id, row_number, label, place_id, outcome_code, "
        "geometry, geometry_sha256, seen_boundary_id, boundary_id) VALUES (%s, %s, %s, %s, %s, "
        "ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)), decode(%s, 'hex'), %s, %s)",
        [
            (
                upload_id,
                row.number,
                row.label,
                row.place.entity_id if row.place else None,
                row.outcome,
                row.shape if row.outcome != REFUSED else None,
                row.sha if row.outcome != REFUSED else None,
                row.place.shown if row.place else None,
                row.boundary,
            )
            for row in rows
        ],
    )
    problems = [p for row in rows for p in row.problems or []]
    problems += _look_together(editor, upload_id, rows)
    if whole_level is not None:
        problems += _missing(editor, state, level, whole_level, rows)
    cursor.execute(
        "INSERT INTO map_upload (id, state_code, level_code, version_key, version_on, "
        "is_provisional, source_record_id, source_kind_code, source_locator, file_name, "
        "file_sha256, reason, problems) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
        "decode(%s, 'hex'), %s, %s)",
        (
            upload_id,
            state,
            level,
            version_key,
            version_on,
            provisional,
            source.id,
            source.kind,
            json.dumps(locator),
            _file_name(upload.name),
            hashlib.sha256(upload.data).hexdigest(),
            json.dumps(reason, ensure_ascii=False),
            json.dumps(problems, ensure_ascii=False),
        ),
    )
    return upload_id


def _file_name(name: str) -> str:
    kept = "".join(c for c in name.replace("\\", "/").rsplit("/", 1)[-1] if c.isprintable())
    return "shapes.geojson" if not kept or text.personal_data_error(kept) else kept[:200]


def _look_together(editor: Editor, upload_id: UUID, rows: list[_Row]) -> list[dict[str, Any]]:
    """Likely mistakes only visible beside other shapes: neighbours that overlap, an area far
    from the shape shown now, a name that differs. An admin must accept them."""
    cursor = editor.ledger.cursor
    by_number = {row.number: row for row in rows}
    out = []
    cursor.execute(
        "SELECT a.row_number, b.row_number, "
        "ST_Area(ST_Intersection(a.geometry, b.geometry)) "
        "/ greatest(least(ST_Area(a.geometry), ST_Area(b.geometry)), %s) AS part "
        "FROM map_upload_item a JOIN map_upload_item b ON b.upload_id = a.upload_id "
        "AND b.row_number > a.row_number AND a.geometry && b.geometry "
        "AND ST_Intersects(a.geometry, b.geometry) AND NOT ST_Touches(a.geometry, b.geometry) "
        "WHERE a.upload_id = %s AND a.outcome_code <> 'refused' AND b.outcome_code <> 'refused' "
        "ORDER BY 1, 2",
        (MIN_PART, upload_id),
    )
    for first, second, part in cursor.fetchall():
        if float(part) > OVERLAP:
            row, other = by_number[first], by_number[second]
            message = f"It covers {float(part):.0%} of the same ground as {other.label}."
            out.append(_problem(row, "neighbours_overlap", message, False))
    cursor.execute(
        "SELECT i.row_number, ST_Area(i.geometry::geography), ST_Area(b.geometry::geography) "
        "FROM map_upload_item i JOIN boundary b ON b.id = i.seen_boundary_id "
        "WHERE i.upload_id = %s AND i.outcome_code = 'ready' ORDER BY 1",
        (upload_id,),
    )
    for number, new, old in cursor.fetchall():
        change = float(new) / float(old) - 1 if old else 0.0
        if abs(change) > AREA_CHANGE:
            message = f"The area changes by {change:+.0%} from the shape shown now."
            out.append(_problem(by_number[number], "area_changed", message, False))
    for row in rows:
        if row.outcome != READY or not row.given or not (row.place and row.place.name):
            continue
        if name_key(row.given) not in {name_key(n) for n in row.place.name.values()}:
            known = row.place.name.get("en") or row.place.public_id
            message = f"The file calls it {row.given!r}, PAP calls it {known!r}."
            out.append(_problem(row, "name_differs", message, False))
    return out


def _missing(
    editor: Editor, state: str, level: str, year: int, rows: list[_Row]
) -> list[dict[str, Any]]:
    """Places that would still have no shape. For wards, only of the local bodies in the file:
    a file may cover one body."""
    given = [str(row.place.entity_id) for row in rows if row.place and row.outcome != REFUSED]
    near = (
        "AND p.local_body_id IN (SELECT local_body_id FROM place_current "
        "WHERE entity_id = ANY(%(given)s)) "
        if level == "ward"
        else ""
    )
    editor.ledger.cursor.execute(
        "SELECT p.public_id, p.name FROM place_current p "  # noqa: S608 - constant SQL only
        f"WHERE p.state_code = %(state)s AND {_LEVEL_SQL[level]} AND p.boundary_id IS NULL "
        f"AND (%(year)s = 0 OR p.delimitation_year = %(year)s) {near}"
        "AND NOT p.entity_id = ANY(%(given)s) ORDER BY p.public_id",
        {"state": state, "year": year, "given": given},
    )
    return [
        {
            "row": None,
            "label": (_json(name) or {}).get("en") or public_id,
            "place": public_id,
            "code": "shape_missing",
            "message": "This place has no shape, and the file does not have it either.",
            "refused": False,
        }
        for public_id, name in editor.ledger.cursor.fetchall()
    ]


def _counts(rows: list[_Row]) -> dict[str, int]:
    return {
        "read": len(rows),
        **{code: sum(row.outcome == code for row in rows) for code in (READY, SAME, REFUSED)},
    }


# ---------------------------------------------------------------- reading uploads

_UPLOADS = (
    "SELECT u.id, u.state_code, u.level_code, u.version_key, u.version_on, u.is_provisional, "
    "s.hash12, s.title, r.publishable, u.file_name, u.reason, u.problems, u.created_at, "
    "w.display_name, e.event_code, e.created_at, e.display_name, e.reason, "
    "(SELECT jsonb_object_agg(outcome_code, n) FROM (SELECT outcome_code, count(*) AS n "
    "FROM map_upload_item WHERE upload_id = u.id GROUP BY outcome_code) AS c) "
    'FROM map_upload u JOIN "user" w ON w.id = u.created_by '
    "JOIN source_record r ON r.id = u.source_record_id "
    "LEFT JOIN source_current s ON s.entity_id = u.source_record_id "
    "LEFT JOIN LATERAL (SELECT v.event_code, v.created_at, v.reason, x.display_name "
    'FROM map_upload_event v JOIN "user" x ON x.id = v.created_by '
    "WHERE v.upload_id = u.id ORDER BY v.id DESC LIMIT 1) e ON true "
)


def _describe(row: Any) -> dict[str, Any]:
    counted = _json(row[18]) or {}
    counts = {code: int(counted.get(code, 0)) for code in (READY, SAME, REFUSED)}
    return {
        "id": str(row[0]),
        "state": row[1],
        "level": row[2],
        "version_key": row[3],
        "version_on": row[4].isoformat() if row[4] else None,
        "is_provisional": row[5],
        "source": {"id": row[6], "title": _json(row[7]), "publishable": row[8]},
        "file_name": row[9],
        "reason": _json(row[10]),
        "uploaded_at": row[12].isoformat(),
        "uploaded_by": row[13],
        "status": row[14] or WAITING,
        "decided_at": row[15].isoformat() if row[15] else None,
        "decided_by": row[16],
        "decision_reason": _json(row[17]),
        "counts": {"read": sum(counts.values()), **counts},
    }


def uploads(editor: Editor, params: Any) -> dict[str, Any]:
    state = files._state(editor, {"state": params.get("state")})
    limit, offset = _number(params, "limit", 50, 200), _number(params, "offset", 0, 1_000_000)
    editor.ledger.cursor.execute(
        _UPLOADS + "WHERE u.state_code = %s ORDER BY u.id DESC LIMIT %s OFFSET %s",
        (state, limit + 1, offset),
    )
    found = editor.ledger.cursor.fetchall()
    return {
        "uploads": [_describe(row) for row in found[:limit]],
        "next_offset": offset + limit if len(found) > limit else None,
    }


def _number(params: Any, key: str, default: int, most: int) -> int:
    raw = str(params.get(key) or default)
    if not raw.isdigit() or int(raw) > most:
        raise bad(f"`{key}` is a whole number up to {most}")
    return int(raw)


def _upload(editor: Editor, upload_id: UUID) -> Any:
    row = editor.ledger.fetchone(_UPLOADS + "WHERE u.id = %s", (upload_id,))
    if row is None:
        raise EditError(404, "not_found", "No map upload has this ID.")
    return row


def read_upload(editor: Editor, upload_id: UUID) -> dict[str, Any]:
    """The report: what was read, what is wrong, and which warnings an admin must accept."""
    row = _upload(editor, upload_id)
    problems = _json(row[11]) or []
    return {**_describe(row), "problems": problems, "warnings": _warnings(problems)}


def upload_shapes(editor: Editor, upload_id: UUID, params: Any) -> dict[str, Any]:
    """The preview: each usable shape beside the one shown when it was checked."""
    _upload(editor, upload_id)
    limit, offset = _number(params, "limit", 200, 500), _number(params, "offset", 0, 1_000_000)
    editor.ledger.cursor.execute(
        "SELECT i.row_number, i.label, i.outcome_code, p.public_id, "
        "ST_AsGeoJSON(i.geometry, %s), ST_AsGeoJSON(b.geometry, %s) FROM map_upload_item i "
        "JOIN entity p ON p.id = i.place_id LEFT JOIN boundary b ON b.id = i.seen_boundary_id "
        "WHERE i.upload_id = %s AND i.outcome_code <> 'refused' ORDER BY i.row_number "
        "LIMIT %s OFFSET %s",
        (PIECE_DIGITS, PIECE_DIGITS, upload_id, limit + 1, offset),
    )
    found = editor.ledger.cursor.fetchall()

    def layer(column: int) -> dict[str, Any]:
        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": x[3],
                    "properties": {"row": x[0], "label": x[1], "outcome": x[2], "place": x[3]},
                    "geometry": json.loads(x[column]),
                }
                for x in found[:limit]
                if x[column]
            ],
        }

    return {
        "new": layer(4),
        "shown_now": layer(5),
        "next_offset": offset + limit if len(found) > limit else None,
    }


_SUMMARIES = {
    "neighbours_overlap": "{n} pair(s) of shapes cover the same ground.",
    "area_changed": "{n} shape(s) change a place's area by more than 20%.",
    "name_differs": "{n} name(s) in the file differ from PAP's: check they are the same places.",
    "shape_missing": "{n} place(s) have no shape, and this file does not have them either.",
}


def _warnings(problems: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One warning for each kind of problem, for `accept_warnings`."""
    kinds: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for problem in problems:
        kinds["rows_left_out" if problem["refused"] else problem["code"]].append(problem)
    out = []
    for code, found in kinds.items():
        count = len({p["row"] for p in found}) if code == "rows_left_out" else len(found)
        message = _SUMMARIES.get(code, "{n} shape(s) of the file are left out.").format(n=count)
        links = [{"id": p["place"], "label": p["label"]} for p in found if p["place"]]
        out.append(warn._warning(code, message, None, links[:20]))
    return out


# ---------------------------------------------------------------- publishing


def publish(editor: Editor, upload_id: UUID, body: Any, check: bool) -> dict[str, Any]:
    """Make every ready shape of an upload public, all or none."""
    body, codes = warn.accepted(body)
    request = parse_request(body, {"reason"})
    row = _locked(editor, upload_id)
    now = _describe(row)
    if now["status"] == PUBLISHED:
        raise EditError(409, "already_published", "This upload is published already.")
    if not now["source"]["publishable"]:
        raise EditError(
            409,
            "source_link_only",
            "The source is link-only, so its shapes would stay hidden. The owner clears a "
            "source with manage.py clear_sources.",
        )
    items = _ready(editor, upload_id)
    _still_true(editor, items, now["version_key"])
    warnings = _warnings(_json(row[11]) or [])
    warn.require(warnings, codes, check)
    source_id, kind, locator, version_on = editor.ledger.fetch_required(
        "SELECT source_record_id, source_kind_code, source_locator, version_on "
        "FROM map_upload WHERE id = %s",
        (upload_id,),
    )
    source = SourceRow(UUID(str(source_id)), now["state"], now["source"]["id"] or "", kind, True)
    facts = {"is_provisional": now["is_provisional"]}
    if version_on:
        facts["version_on"] = version_on.isoformat()
    today = timezone.localdate()
    valid_from = min(version_on, today) if version_on else today
    where = {**_json(locator), "map_upload": str(upload_id)}
    withdrawn = editor.withdrawn_among([i.boundary for i in items if i.boundary])
    for item in items:
        if item.boundary is None:
            item.boundary = _insert(editor, now["state"], now["version_key"], item)
            values = {"geometry_sha256": item.sha, **facts}
            for key, value in values.items():
                editor.ledger.correct(
                    item.boundary, now["state"], key, value, valid_from, source, where,
                    request.reason,
                )  # fmt: skip
        elif item.boundary in withdrawn:
            editor.ledger.correct(
                item.boundary, now["state"], WITHDRAWN, False, today,
                SourceRow(source.id, source.state_code, source.hash12, EDITORIAL, True),
                where, request.reason,
            )  # fmt: skip
    _refresh(editor, [i.place for i in items])
    _all_shown(editor, items)
    _event(editor, upload_id, PUBLISHED, request.reason)
    return {**read_upload(editor, upload_id), "published": len(items)}


@dataclass
class _Item:
    id: UUID
    place: UUID
    place_id: str
    sha: str
    seen: UUID | None
    boundary: UUID | None


def _locked(editor: Editor, upload_id: UUID) -> Any:
    """The upload, read again once no other publish or take-back of the state is running."""
    state = _upload(editor, upload_id)[1]
    editor.allow(state)
    _one_at_a_time(editor, state)
    return _upload(editor, upload_id)


def _ready(editor: Editor, upload_id: UUID) -> list[_Item]:
    editor.ledger.cursor.execute(
        "SELECT i.id, i.place_id, e.public_id, encode(i.geometry_sha256, 'hex'), "
        "i.seen_boundary_id, i.boundary_id FROM map_upload_item i "
        "JOIN entity e ON e.id = i.place_id "
        "WHERE i.upload_id = %s AND i.outcome_code = 'ready' ORDER BY i.row_number",
        (upload_id,),
    )
    return [
        _Item(
            UUID(str(x[0])),
            UUID(str(x[1])),
            x[2],
            x[3],
            UUID(str(x[4])) if x[4] else None,
            UUID(str(x[5])) if x[5] else None,
        )
        for x in editor.ledger.cursor.fetchall()
    ]


def _shown(editor: Editor, places: list[UUID]) -> dict[UUID, UUID | None]:
    """The shape each place shows now; a withdrawn place is not in the answer."""
    editor.ledger.cursor.execute(
        "SELECT entity_id, boundary_id FROM place_current WHERE entity_id = ANY(%s)",
        ([str(p) for p in places],),
    )
    return {
        UUID(str(place)): UUID(str(boundary)) if boundary else None
        for place, boundary in editor.ledger.cursor.fetchall()
    }


def _out_of_date(places: list[str]) -> EditError:
    return EditError(
        409,
        "out_of_date",
        f"{len(places)} place(s) changed after this file was checked. Upload it again to check "
        "it against what is shown now.",
        {"places": places[:MAX_LISTED]},
    )


def _still_true(editor: Editor, items: list[_Item], version_key: str) -> None:
    """The places are live and show what they showed when the editor's report was made."""
    shown = _shown(editor, [i.place for i in items])
    changed = [i.place_id for i in items if i.place not in shown or shown[i.place] != i.seen]
    if changed:
        raise _out_of_date(changed)
    # Another upload may have taken the version name for a place since.
    held = _versions(editor, [i.place for i in items if i.boundary is None])
    taken = [
        i.place_id
        for i in items
        if i.boundary is None and any(key == version_key for _, key, _ in held[i.place])
    ]
    if taken:
        raise _out_of_date(taken)


def _insert(editor: Editor, state: str, version_key: str, item: _Item) -> UUID:
    boundary = editor.ledger.entity(ids.boundary(item.place_id, version_key), "boundary", state)
    editor.ledger.cursor.execute(
        "INSERT INTO boundary (id, state_code, place_id, version_key, geometry, geometry_sha256) "
        "SELECT %s, %s, place_id, %s, geometry, geometry_sha256 FROM map_upload_item "
        "WHERE id = %s",
        (boundary, state, version_key, item.id),
    )
    editor.ledger.cursor.execute(
        "UPDATE map_upload_item SET boundary_id = %s WHERE id = %s", (boundary, item.id)
    )
    return boundary


def _refresh(editor: Editor, places: list[UUID]) -> None:
    """Rebuild the places' rows and queue their pages, as Editor.after_change does."""
    stamp = timezone.now().isoformat()
    for place in places:
        editor.projector.rebuild(place)
    editor.ledger.cursor.execute(
        "INSERT INTO publish_outbox (event_key, entity_id, action_code) "
        "SELECT %s, unnest(%s::uuid[]), 'refresh' ON CONFLICT DO NOTHING",
        (f"map:{stamp}", [str(p) for p in places]),
    )


def _all_shown(editor: Editor, items: list[_Item]) -> None:
    """A shape brought back may be older than one added since: then it would not show."""
    shown = _shown(editor, [i.place for i in items])
    hidden = [i.place_id for i in items if shown.get(i.place) != i.boundary]
    if hidden:
        raise EditError(
            409,
            "newer_shape",
            f"{len(hidden)} place(s) have a newer shape, so this one would not show. Upload the "
            "file again under a new version name.",
            {"places": hidden[:MAX_LISTED]},
        )


def _event(editor: Editor, upload_id: UUID, code: str, reason: dict[str, str]) -> None:
    editor.ledger.cursor.execute(
        "INSERT INTO map_upload_event (upload_id, event_code, reason) VALUES (%s, %s, %s)",
        (upload_id, code, json.dumps(reason, ensure_ascii=False)),
    )


# ---------------------------------------------------------------- going back


def take_back(editor: Editor, upload_id: UUID, body: Any, check: bool) -> dict[str, Any]:
    """Withdraw a published upload's shapes: each place shows its newest other shape again."""
    body, codes = warn.accepted(body)
    request = parse_request(body, {"reason"})
    row = _locked(editor, upload_id)
    now = _describe(row)
    if now["status"] != PUBLISHED:
        raise EditError(409, "not_published", "Only a published upload can be taken back.")
    items = [i for i in _ready(editor, upload_id) if i.boundary]
    before = _shown(editor, [i.place for i in items])
    gone = editor.withdrawn_among([i.boundary for i in items if i.boundary])
    source_id, locator = editor.ledger.fetch_required(
        "SELECT source_record_id, source_locator FROM map_upload WHERE id = %s", (upload_id,)
    )
    source = SourceRow(
        UUID(str(source_id)),
        now["state"],
        now["source"]["id"] or "",
        EDITORIAL,
        bool(now["source"]["publishable"]),
    )
    where = {**_json(locator), "map_upload": str(upload_id)}
    for item in items:
        if item.boundary and item.boundary not in gone:
            editor.ledger.correct(
                item.boundary, now["state"], WITHDRAWN, True, timezone.localdate(), source,
                where, request.reason,
            )  # fmt: skip
    _refresh(editor, [i.place for i in items])
    after = _shown(editor, [i.place for i in items])
    unchanged = [i for i in items if before.get(i.place) == after.get(i.place)]
    empty = [i for i in items if before.get(i.place) and not after.get(i.place)]
    _event(editor, upload_id, TAKEN_BACK, request.reason)
    warnings = []
    if empty:
        links = [{"id": i.place_id, "label": i.place_id} for i in empty[:20]]
        message = f"{len(empty)} place(s) have no earlier shape and will have no shape on the map."
        warnings.append(warn._warning("no_shape_left", message, None, links))
    if items and len(unchanged) == len(items):
        message = "Newer shapes are shown for all of these places: nothing public changes."
        warnings.append(warn._warning("nothing_public_changes", message, needs_accepting=False))
    warn.require(warnings, codes, check)  # undoes the work if refused
    return {
        **read_upload(editor, upload_id),
        "warnings": warnings,
        "effect": {
            "earlier_shape_shown": len(items) - len(unchanged) - len(empty),
            "no_shape": len(empty),
            "unchanged": len(unchanged),
        },
    }


def _json(value: Any) -> Any:
    """jsonb as Python (Django's cursor returns it as text)."""
    return json.loads(value) if isinstance(value, str) else value
