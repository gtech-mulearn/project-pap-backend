"""What a preview shows before staff confirm (note N17, A13): every write's answer, with
`?check=1` or without, carries readable labels next to IDs and codes, and `effects`: what else
the change does (values that will show ? again, pages hidden, records withdrawn with it,
person IDs that will lead elsewhere). The shape is the same for record edits, adds, withdrawals,
restores, merges, merge reversals and the Verified action.

Each effect: `code`, `message` in plain words and `links` ({id, label}).
"""

from __future__ import annotations

from typing import Any

from pap.shared.constants import INDEPENDENT
from pap.staff import registry as r
from pap.staff.edits import Editor, Record
from pap.staff.labels import Labeler, code_label


def _effect(code: str, message: str, links: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "links": links or []}


def _value_label(labels: Labeler, field: r.Field | None, value: Any) -> str | None:
    if field is None or value is None:
        return None
    if field.type == r.REF:
        return "Independent" if value == INDEPENDENT else labels.label(value)
    if field.type == r.CODE:
        return code_label(field, value)
    if field.type == r.BOOL:
        return "Yes" if value else "No"
    return None


def _links(labels: Labeler, ids: list[str]) -> list[dict[str, Any]]:
    labels.prepare(ids)
    return [{"id": i, "label": labels.label(i) or i} for i in ids]


def for_patch(editor: Editor, record: Record, result: dict[str, Any]) -> dict[str, Any]:
    labels = Labeler(editor.ledger.cursor)
    changed = result.get("changed") or []
    refs = [
        side["value"]
        for item in changed
        for side in (item.get("before"), item.get("after"))
        if side and isinstance(side.get("value"), str)
    ]
    labels.prepare([record.public_id, *refs])
    for item in changed:
        f = record.kind.field(item["field"])
        item["label"] = f.label if f else item["field"]
        for side in ("before", "after"):
            if item.get(side):
                item[side]["label"] = _value_label(labels, f, item[side]["value"])
    effects = []
    if changed:
        effects.append(
            _effect(
                "shows_unverified",
                f"{len(changed)} new value(s) will show ? until a checker verifies them.",
            )
        )
        effects.append(
            _effect(
                "pages_refreshed",
                "The public pages that show this record are refreshed.",
                _links(labels, [record.public_id]),
            )
        )
    return {**result, "record": _links(labels, [record.public_id])[0], "effects": effects}


def for_create(editor: Editor, kind: r.Kind, result: dict[str, Any]) -> dict[str, Any]:
    labels = Labeler(editor.ledger.cursor)
    values = result.get("values") or {}
    labels.prepare([v["value"] for v in values.values() if isinstance(v.get("value"), str)])
    for key, item in values.items():
        f = kind.field(key)
        item["label"] = f.label if f else key
        item["value_label"] = _value_label(labels, f, item.get("value"))
    effects = [
        _effect(
            "shows_unverified",
            f"The new {kind.label.split(' (')[0].lower()} shows ? until a checker verifies it.",
        )
    ]
    return {**result, "effects": effects}


def for_withdraw(editor: Editor, record: Record, result: dict[str, Any]) -> dict[str, Any]:
    labels = Labeler(editor.ledger.cursor)
    if not result.get("changed"):
        return {**result, "effects": []}
    effects = [
        _effect(
            "hidden",
            "The record stops showing on the public site and in drop-downs; it can be restored.",
            _links(labels, [record.public_id]),
        )
    ]
    also = result.get("also") or []
    if also:
        effects.append(
            _effect(
                "withdrawn_with_it",
                f"{len(also)} record(s) attached to it are withdrawn with it.",
                _links(labels, also),
            )
        )
    return {**result, "effects": effects}


def for_restore(editor: Editor, record: Record, result: dict[str, Any]) -> dict[str, Any]:
    labels = Labeler(editor.ledger.cursor)
    if not result.get("changed"):
        return {**result, "effects": []}
    return {
        **result,
        "effects": [
            _effect(
                "shown_again",
                "The record shows again on the public site with the values it had.",
                _links(labels, [record.public_id]),
            )
        ],
    }


def for_merge(editor: Editor, result: dict[str, Any], reverse: bool = False) -> dict[str, Any]:
    labels = Labeler(editor.ledger.cursor)
    pair = _links(labels, [result["from"], result["into"]])
    if reverse:
        effect = _effect(
            "split_again",
            "The two person records show separately again; the old ID no longer leads to the "
            "person kept.",
            pair,
        )
    else:
        effect = _effect(
            "redirects",
            "The retired person's ID and page lead to the person kept; their records show on "
            "the kept person's page. The merge can be reversed.",
            pair,
        )
    return {**result, "people": pair, "effects": [effect]}


def for_verify(result: dict[str, Any]) -> dict[str, Any]:
    done = result.get("verified")
    count = result.get("verified_values") or (len(done) if isinstance(done, list) else 0)
    effects = (
        [_effect("question_mark_dropped", f"{count} value(s) stop showing ? on public pages.")]
        if count
        else []
    )
    return {**result, "effects": effects}
