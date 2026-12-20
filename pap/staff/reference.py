"""Reference rows the staff console keeps: topics, a topic card's department labels, the
local body type labels and the coverage register.

These are not facts about a place or person and carry no claims: a topic or type label is
vocabulary, a department label is an editorial display setting ("Never a fact or an input to
a status or total"), and the coverage register says what we hold. A row is changed in place;
the database's audit columns record who changed it and when (updated_by, updated_at), and
the request's reason goes to the structured log. Codes never change and are never removed:
claims name them.

    GET    /staff/v1/topics
    POST   /staff/v1/topics                                  {code, label, ...}
    PATCH  /staff/v1/topics/{code}                           {label, manifesto_project_code}
    POST   /staff/v1/topics/{code}/organisations             {organisation_id, state, sort_order}
    DELETE /staff/v1/topics/{code}/organisations/{org id}    ?state=kl
    GET    /staff/v1/local-body-types
    PATCH  /staff/v1/local-body-types/{code}                 {label}
    GET    /staff/v1/coverage?place={place id}               (pap/staff/coverage.py)
    PUT    /staff/v1/coverage                                {place_id, dataset_code, ...}

Every write carries a `reason`, like any staff edit.
"""

from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING, Any

from pap.shared.constants import LANGUAGES
from pap.staff import checks
from pap.staff import registry as r
from pap.staff.edits import EditError, bad, parse_request

if TYPE_CHECKING:
    from pap.staff.edits import Editor

log = logging.getLogger(__name__)

_CODE = re.compile(r"[a-z][a-z0-9_]{1,59}")


def _reason(body: Any, allowed: set[str]) -> str:
    if not isinstance(body, dict):
        raise bad("send a JSON object")
    request = parse_request({k: v for k, v in body.items() if k == "reason"}, {"reason"})
    unknown = sorted(set(body) - allowed - {"reason"})
    if unknown:
        raise bad(f"unknown keys: {', '.join(unknown)}", {"allowed": sorted(allowed | {"reason"})})
    return request.reason["en"] if isinstance(request.reason, dict) else str(request.reason)


def _label(given: Any, before: dict[str, str] | None = None) -> dict[str, str]:
    """A label map checked language by language (Malayalam in Malayalam script, no personal
    data); a language sent as null is removed. English is always kept."""
    if not isinstance(given, dict) or not given:
        raise bad('`label` is an object of language tag to text, like {"en": "Water"}')
    label = dict(before or {})
    problems = {}
    for lang, text_value in given.items():
        if lang not in LANGUAGES:
            problems[lang] = f"the language is one of {', '.join(LANGUAGES)}"
            continue
        if text_value is None:
            label.pop(lang, None)
            continue
        value, problem = checks.check(r.Field(f"label.{lang}", r.TEXT, "Label"), text_value)
        if problem:
            problems[lang] = problem
        else:
            label[lang] = value
    if problems:
        raise bad("the label has problems", {"fields": problems})
    if not label.get("en"):
        raise bad("a label always has English text", {"fields": {"en": "is required"}})
    return label


def _logged(action: str, reason: str, **details: Any) -> None:
    log.info("staff reference edit", extra={"action": action, "reason": reason, **details})


def _json(raw: Any) -> Any:
    return json.loads(raw) if isinstance(raw, str) else raw


# ---------------------------------------------------------------- topics


def topics(editor: Editor) -> dict[str, Any]:
    cursor = editor.ledger.cursor
    cursor.execute("SELECT code, label, manifesto_project_code FROM topic ORDER BY code")
    found = {
        code: {"code": code, "label": _json(label), "manifesto_project_code": mp, "labels": []}
        for code, label, mp in cursor.fetchall()
    }
    cursor.execute(
        "SELECT t.code, x.state_code, e.public_id, o.name ->> 'en', x.sort_order "
        "FROM topic_organisation x JOIN topic t ON t.id = x.topic_id "
        "JOIN entity e ON e.id = x.organisation_id "
        "LEFT JOIN organisation_current o ON o.entity_id = x.organisation_id "
        "ORDER BY t.code, x.state_code, x.sort_order NULLS LAST, e.public_id"
    )
    for code, state, org, name, order in cursor.fetchall():
        found[code]["labels"].append(
            {"state": state, "organisation_id": org, "name": name, "sort_order": order}
        )
    return {"topics": list(found.values())}


def _topic_id(editor: Editor, code: str) -> Any:
    row = editor.ledger.fetchone("SELECT id FROM topic WHERE code = %s", (code,))
    if row is None:
        raise EditError(404, "not_found", f"No topic has the code {code!r}.")
    return row[0]


def _mp_code(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _CODE.fullmatch(value):
        raise bad("`manifesto_project_code` is a lower-case code like per_504")
    return value


def add_topic(editor: Editor, body: Any) -> dict[str, Any]:
    reason = _reason(body, {"code", "label", "manifesto_project_code"})
    code = body.get("code")
    if not isinstance(code, str) or not _CODE.fullmatch(code):
        raise bad("`code` is lower-case letters, digits and '_', like drinking_water")
    if editor.ledger.fetchone("SELECT 1 FROM topic WHERE code = %s", (code,)):
        raise EditError(409, "exists", f"The topic {code!r} is already there.")
    label = _label(body.get("label"))
    editor.ledger.cursor.execute(
        "INSERT INTO topic (code, label, manifesto_project_code) VALUES (%s, %s::jsonb, %s)",
        (code, json.dumps(label, ensure_ascii=False), _mp_code(body.get("manifesto_project_code"))),
    )
    _logged("topic added", reason, code=code)
    return {"code": code, "label": label, "added": True}


def edit_topic(editor: Editor, code: str, body: Any) -> dict[str, Any]:
    reason = _reason(body, {"label", "manifesto_project_code"})
    _topic_id(editor, code)
    row = editor.ledger.fetch_required(
        "SELECT label, manifesto_project_code FROM topic WHERE code = %s FOR UPDATE", (code,)
    )
    label = _label(body["label"], _json(row[0])) if "label" in body else _json(row[0])
    mp = _mp_code(body["manifesto_project_code"]) if "manifesto_project_code" in body else row[1]
    editor.ledger.cursor.execute(
        "UPDATE topic SET label = %s::jsonb, manifesto_project_code = %s WHERE code = %s",
        (json.dumps(label, ensure_ascii=False), mp, code),
    )
    _logged("topic changed", reason, code=code)
    return {"code": code, "label": label, "manifesto_project_code": mp, "changed": True}


def add_topic_label(editor: Editor, code: str, body: Any) -> dict[str, Any]:
    """A department shown on a topic's card in one state (editorial, never a fact)."""
    reason = _reason(body, {"organisation_id", "state", "sort_order"})
    topic_id = _topic_id(editor, code)
    ref = body.get("organisation_id")
    if not isinstance(ref, str):
        raise bad("`organisation_id` is the ID of an organisation")
    org = editor.find_any(ref)
    if org[2] != "organisation":
        raise bad(f"{org[1]!r} is a {org[2]}, not an organisation")
    if org[0] in editor.withdrawn_among([org[0]]):
        raise bad(f"{org[1]!r} is withdrawn")
    state = body.get("state", org[3])
    if not isinstance(state, str) or not editor.ledger.fetchone(
        "SELECT 1 FROM state WHERE state_code = %s", (state,)
    ):
        raise bad(f"`state` {state!r} is not a known state code")
    order = body.get("sort_order")
    if order is not None and (isinstance(order, bool) or not isinstance(order, int) or order < 0):
        raise bad("`sort_order` is a whole number, 0 or more")
    if editor.ledger.fetchone(
        "SELECT 1 FROM topic_organisation WHERE state_code = %s AND topic_id = %s "
        "AND organisation_id = %s",
        (state, topic_id, org[0]),
    ):
        raise EditError(409, "exists", "This department is already on the topic's card.")
    editor.ledger.cursor.execute(
        "INSERT INTO topic_organisation (state_code, topic_id, organisation_id, sort_order) "
        "VALUES (%s, %s, %s, %s)",
        (state, topic_id, org[0], order),
    )
    _logged("topic label added", reason, code=code, organisation=org[1], state=state)
    return {"code": code, "organisation_id": org[1], "state": state, "added": True}


def remove_topic_label(
    editor: Editor, code: str, ref: str, state: str | None, body: Any
) -> dict[str, Any]:
    """Take a department off a topic's card. The label is a display setting, not a fact, so
    the row goes; the log keeps who removed it and why."""
    reason = _reason(body, set())
    topic_id = _topic_id(editor, code)
    org = editor.find_any(ref)
    state = state or org[3]
    editor.ledger.cursor.execute(
        "DELETE FROM topic_organisation WHERE state_code = %s AND topic_id = %s "
        "AND organisation_id = %s",
        (state, topic_id, org[0]),
    )
    if editor.ledger.cursor.rowcount == 0:
        raise EditError(404, "not_found", "This department is not on the topic's card.")
    _logged("topic label removed", reason, code=code, organisation=org[1], state=state)
    return {"code": code, "organisation_id": org[1], "state": state, "removed": True}


# ---------------------------------------------------------------- local body types


def local_body_types(editor: Editor) -> dict[str, Any]:
    editor.ledger.cursor.execute("SELECT code, label FROM local_body_type ORDER BY code")
    return {
        "types": [
            {"code": code, "label": _json(label)} for code, label in editor.ledger.cursor.fetchall()
        ]
    }


def edit_local_body_type(editor: Editor, code: str, body: Any) -> dict[str, Any]:
    reason = _reason(body, {"label"})
    row = editor.ledger.fetchone(
        "SELECT label FROM local_body_type WHERE code = %s FOR UPDATE", (code,)
    )
    if row is None:
        raise EditError(404, "not_found", f"No local body type has the code {code!r}.")
    if "label" not in body:
        raise bad("send the `label` to change")
    label = _label(body["label"], _json(row[0]))
    editor.ledger.cursor.execute(
        "UPDATE local_body_type SET label = %s::jsonb WHERE code = %s",
        (json.dumps(label, ensure_ascii=False), code),
    )
    _logged("local body type label changed", reason, code=code)
    return {"code": code, "label": label, "changed": True}


# The coverage register moved to pap/staff/coverage.py (A32).
