"""Warnings before a save (note N16, A12, D9): things that are likely wrong or hard to undo,
worked out before the write and returned beside the result. A warning never blocks a save the
way an error does, but a save must name the warnings it accepts (`accept_warnings`), so none is
skipped by mistake: a save that leaves one out answers 409 `warnings_not_accepted` with the
list, and the preview (`?check=1`) shows them without needing any accepted.

Each warning: `code`, `field` (or null), `message` in plain words, `links` to related records
({id, label}) and `needs_accepting`. A few are notes only (`needs_accepting: false`), such as
"nothing to change", and never hold a save back.

Errors stay errors (pap/staff/edits.py): overlapping terms of one post, a profile link already
on another person, a record still used by others.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pap.shared.constants import WITHDRAWN
from pap.staff import registry as r
from pap.staff.edits import EditError, Editor, Record, _today
from pap.staff.labels import Labeler

ACCEPT_KEY = "accept_warnings"
MIN_SAME_PERSON = 0.75  # a search score this high is "the same or a very similar name"


def _warning(
    code: str,
    message: str,
    field: str | None = None,
    links: list[dict[str, Any]] | None = None,
    *,
    needs_accepting: bool = True,
) -> dict[str, Any]:
    return {
        "code": code,
        "field": field,
        "message": message,
        "links": links or [],
        "needs_accepting": needs_accepting,
    }


def accepted(body: Any) -> tuple[Any, set[str]]:
    """The body without `accept_warnings`, and the codes it accepts."""
    if not isinstance(body, dict) or ACCEPT_KEY not in body:
        return body, set()
    given = body[ACCEPT_KEY]
    if not isinstance(given, list) or any(not isinstance(c, str) for c in given):
        raise EditError(400, "bad_request", "`accept_warnings` is a list of warning codes")
    return {k: v for k, v in body.items() if k != ACCEPT_KEY}, set(given)


def require(warnings: list[dict[str, Any]], codes: set[str], check: bool) -> None:
    """Refuse a save (not a preview) that does not accept every warning that needs it."""
    if check:
        return
    missing = sorted({w["code"] for w in warnings if w["needs_accepting"]} - codes)
    if missing:
        raise EditError(
            409,
            "warnings_not_accepted",
            "Read the warnings and send their codes in `accept_warnings` to save anyway.",
            {"warnings": warnings, "missing": missing},
        )


# ---------------------------------------------------------------- reading what is there now


def _date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _shown(editor: Editor, ref: Any) -> tuple[Record, dict[str, Any]] | None:
    """A record and its values shown now (None when the reference does not resolve)."""
    if not ref:
        return None
    try:
        record = editor.find(str(ref))
    except EditError:
        return None
    return record, {k: s.value for k, s in editor.claims(record).items()}


def _link(editor: Editor, public_id: str) -> dict[str, Any]:
    labels = Labeler(editor.ledger.cursor)
    return {"id": public_id, "label": labels.label(public_id) or public_id}


# ---------------------------------------------------------------- the checks


def _similar_people(editor: Editor, values: dict[str, Any]) -> list[dict[str, Any]]:
    from pap.staff.search import search

    name = values.get("name.en")
    if not isinstance(name, str) or len(name.strip()) < 3:
        return []
    found = search(editor, {"q": name, "kind": "person", "limit": 5})["results"]
    like = [x for x in found if not x["withdrawn"] and x["score"] >= MIN_SAME_PERSON]
    if not like:
        return []
    return [
        _warning(
            "similar_person",
            f"{len(like)} person record(s) with the same or a very similar name exist. If one "
            "is this person, open it instead, or send the pair to the merge queue.",
            "name.en",
            [{"id": x["id"], "label": x["label"]} for x in like],
        )
    ]


def _term_dates(editor: Editor, values: dict[str, Any]) -> list[dict[str, Any]]:
    """An office term inside its House or council term."""
    house = _shown(editor, values.get("legislature_term_id"))
    if house is None:
        return []
    record, shown = house
    began, ended = _date(shown.get("start_on")), _date(shown.get("end_on"))
    start, end = _date(values.get("start_on")), _date(values.get("end_on"))
    link = [_link(editor, record.public_id)]
    out = []
    if start and began and start < began:
        out.append(
            _warning(
                "before_house_term",
                "The start date is before the House term began.",
                "start_on",
                link,
            )
        )
    if start and ended and start > ended:
        out.append(
            _warning(
                "after_house_term",
                "The start date is after the House term ended.",
                "start_on",
                link,
            )
        )
    if end is None and ended and ended < _today():
        out.append(
            _warning(
                "open_after_house_ended",
                "The term has no end date, but the House term has ended.",
                "end_on",
                link,
            )
        )
    return out


def _source(
    editor: Editor, kind: r.Kind, body: dict[str, Any], values: dict[str, Any]
) -> list[dict[str, Any]]:
    """What the cited source means for the values: link-only, or dated after them."""
    given = body.get("source")
    if not isinstance(given, dict) or not given:
        return []
    out = []
    dated: date | None = None
    if given.get("id"):
        ref = str(given["id"]).strip()
        row = editor.ledger.fetchone(
            "SELECT s.publishable, c.document_on, c.public_id FROM source_current c "
            "JOIN source_record s ON s.id = c.entity_id "
            "WHERE c.hash12 = %s OR c.public_id = %s OR c.entity_id::text = %s LIMIT 1",
            (ref, ref, ref),
        )
        if row is None:
            return []  # the write itself reports an unknown source
        if row[0] is False:
            out.append(
                _warning(
                    "source_link_only",
                    "This source is link-only: the values that cite it will not be published.",
                    None,
                    [_link(editor, row[2])],
                )
            )
        dated = row[1]
    elif given.get("url"):
        if given.get("link_only") is True:
            out.append(
                _warning(
                    "source_link_only",
                    "This source is link-only: the values that cite it will not be published.",
                )
            )
        dated = _date(given.get("document_on"))
    start = _date(values.get("start_on")) or _date(body.get("valid_from"))
    if dated and start and dated > start:
        out.append(
            _warning(
                "source_after_value",
                "The document is dated after the value's start "
                "date: check it is the right document.",
                "start_on",
            )
        )
    return out


def _verified_changes(
    editor: Editor, record: Record, values: dict[str, Any]
) -> list[dict[str, Any]]:
    shown = editor.claims(record)
    ids = [s.claim_id for k, s in shown.items() if k in values]
    verified = editor._verified(ids)
    touched = sorted(
        k
        for k, s in shown.items()
        if k in values and str(s.claim_id) in verified and s.value != values[k]
    )
    if not touched:
        return []
    labels = [getattr(record.kind.field(k), "label", k) for k in touched]
    return [
        _warning(
            "changes_verified",
            f"A checker verified {', '.join(labels)}; the new value will show ? again until it "
            "is verified.",
            touched[0],
        )
    ]


def for_create(editor: Editor, kind: r.Kind, body: Any) -> list[dict[str, Any]]:
    if not isinstance(body, dict):
        return []
    given = body.get("values")
    values: dict[str, Any] = given if isinstance(given, dict) else {}
    out: list[dict[str, Any]] = []
    if kind.code == "person":  # a near spelling, or an exact one added with force_new
        out += _similar_people(editor, values)
    if kind.code == "office_term":
        out += _term_dates(editor, values)
    out += _source(editor, kind, body, values)
    return out


def for_patch(editor: Editor, record: Record, body: Any) -> list[dict[str, Any]]:
    if not isinstance(body, dict) or not isinstance(body.get("values"), dict):
        return []
    values = body["values"]
    shown = {k: s.value for k, s in editor.claims(record).items()}
    out = _verified_changes(editor, record, values)
    if values and all(shown.get(k) == v for k, v in values.items()) and not body.get("source"):
        out.append(
            _warning(
                "nothing_to_change",
                "Every value is the same as now: nothing will change.",
                needs_accepting=False,
            )
        )
    if record.kind.code == "office_term":
        out += _term_dates(editor, {**shown, **values})
    if record.kind.code == "person" and not (values.get("name.ml") or shown.get("name.ml")):
        out.append(
            _warning(
                "malayalam_name_missing",
                "This person has no Malayalam name yet; add it while you are here.",
                "name.ml",
                needs_accepting=False,
            )
        )
    out += _source(editor, record.kind, body, {**shown, **values})
    return out


def for_withdraw(editor: Editor, record: Record) -> list[dict[str, Any]]:
    shown = editor.claims(record)
    if shown.get(WITHDRAWN) is not None and shown[WITHDRAWN].value is True:
        return []
    out = []
    if record.kind.code == "person":
        out.append(
            _warning(
                "hides_public_page",
                "Withdrawing this person hides their public page and their name in every list.",
                None,
                [_link(editor, record.public_id)],
            )
        )
    verified = editor._verified([s.claim_id for s in shown.values()])
    if verified:
        out.append(
            _warning("withdraws_verified", f"{len(verified)} verified value(s) stop showing.", None)
        )
    return out
