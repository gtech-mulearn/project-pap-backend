"""Answering readers, blocking abuse and switching the reader features on or off.

    POST  /staff/v1/reports/{ref}/reply                 {text, reply_key, seen_replies}
    POST  /staff/v1/reports/{ref}/replies/{id}/send     try the email again
    POST  /staff/v1/readers/{id}/block | unblock        admins: the reader's ratings stop counting
    GET   /staff/v1/settings/features
    PATCH /staff/v1/settings/features                   admins: {"ratings": false, ...}

A reply is saved first and emailed after, so a mail failure never loses it: it shows as failed
and can be sent again. Before each try the row is claimed as `sending`, so two clicks (or two
people) never email the same reply twice.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from uuid import UUID

from django.db import connections, transaction

from pap.accounts.db import act_as
from pap.ingest.text import personal_data_error
from pap.reader import contacts, messages, switches
from pap.reader.constants import CHANNEL_EMAIL, CHANNEL_PHONE
from pap.staff.edits import EditError, bad

if TYPE_CHECKING:
    from pap.staff.edits import Editor

MAX_REPLY = 4000
_LABELS = {
    switches.EMAIL: "Email verification",
    switches.PHONE: "Phone verification",
    switches.RATINGS: "Ratings",
    switches.COMMENTS: "Comments",
    switches.ERROR_REPORTS: "Report an error",
    switches.RIGHT_OF_REPLY: "Right of reply",
}


# ---------------------------------------------------------------- replies


def replies(editor: Editor, report_id: Any) -> list[dict[str, Any]]:
    editor.ledger.cursor.execute(
        "SELECT r.id, r.body, r.delivery_code, r.attempts, r.created_at, r.sent_at, "
        'u.display_name FROM report_reply r JOIN "user" u ON u.id = r.created_by '
        "WHERE r.report_id = %s ORDER BY r.created_at, r.id",
        (report_id,),
    )
    return [
        {
            "id": str(row[0]),
            "text": row[1],
            "delivery": row[2],
            "attempts": row[3],
            "written_at": row[4].isoformat(),
            "sent_at": row[5].isoformat() if row[5] else None,
            "written_by": row[6],
        }
        for row in editor.ledger.cursor.fetchall()
    ]


def sender(editor: Editor, report_id: Any) -> dict[str, Any] | None:
    """Who sent a message, as much as staff need: never the full address or phone."""
    row = editor.ledger.fetchone(
        "SELECT d.id, d.email_enc, d.blocked_at IS NOT NULL, d.erased_at IS NOT NULL, "
        "p.sender_role_code FROM report p JOIN reader d ON d.id = p.reader_id WHERE p.id = %s",
        (report_id,),
    )
    if row is None:
        return None
    return {
        "id": str(row[0]),
        "email": contacts.mask(contacts.decrypt(row[1])) if row[1] else None,
        "blocked": row[2],
        "deleted": row[3],
        "says_they_are": row[4],
    }


def _uuid(value: Any, what: str) -> UUID:
    try:
        return UUID(str(value))
    except ValueError as exc:
        raise bad(f"`{what}` must be a UUID") from exc


def add_reply(editor: Editor, reference: str, body: Any) -> dict[str, Any]:
    """Save a reply (deliver() emails it). The same reply_key is saved once."""
    from pap.staff import triage

    if not isinstance(body, dict):
        raise bad("send a JSON object")
    allowed = {"text", "reply_key", "seen_replies"}
    if unknown := sorted(set(body) - allowed):
        raise bad(f"unknown keys: {', '.join(unknown)}", {"allowed": sorted(allowed)})
    text = body.get("text")
    if not isinstance(text, str) or not text.strip():
        raise bad("write the reply in `text`")
    text = text.strip()
    if len(text) > MAX_REPLY or "\x00" in text:
        raise bad(f"`text` is up to {MAX_REPLY} characters")
    if problem := personal_data_error(text):
        raise bad(f"`text` {problem}")
    key = _uuid(body.get("reply_key"), "reply_key")
    row = triage._report(editor, reference, lock=True)
    editor.allow_record(row[13])
    earlier = editor.ledger.fetchone(
        "SELECT id, report_id FROM report_reply WHERE reply_key = %s", (key,)
    )
    if earlier is not None:
        if earlier[1] != row[0]:
            raise bad("this `reply_key` belongs to another message")
        return {"reference": reference, "reply_id": str(earlier[0]), "added": False}
    who = sender(editor, row[0])
    if who is None:
        raise EditError(409, "no_sender", "This report was sent without an account: no reply.")
    seen = body.get("seen_replies")
    written = editor.ledger.fetch_required(
        "SELECT count(*) FROM report_reply WHERE report_id = %s", (row[0],)
    )[0]
    if seen is not None and seen != written:
        raise EditError(
            409, "changed_meanwhile", "Someone else has replied meanwhile. Read their reply first."
        )
    found = editor.ledger.fetch_required(
        "INSERT INTO report_reply (report_id, reply_key, body) VALUES (%s, %s, %s) RETURNING id",
        (row[0], key, text),
    )
    return {"reference": reference, "reply_id": str(found[0]), "added": True}


def check_scope(editor: Editor, reference: str) -> None:
    """Refuse to email about a record of a state the signed-in person does not cover."""
    from pap.staff import triage

    editor.allow_record(triage._report(editor, reference)[13])


def deliver(alias: str, actor_id: UUID, reference: str, reply_id: UUID) -> dict[str, Any]:
    """Email a saved reply, outside the transaction that saved it."""
    connection = connections[alias]
    with transaction.atomic(using=alias), connection.cursor() as cur:
        act_as(cur, actor_id)
        cur.execute(
            "SELECT r.delivery_code, r.last_attempt_at > now() - interval '2 minutes', r.body, "
            "p.description, d.email_enc FROM report_reply r JOIN report p ON p.id = r.report_id "
            "LEFT JOIN reader d ON d.id = p.reader_id "
            "WHERE r.id = %s AND p.public_reference = %s FOR UPDATE OF r",
            (reply_id, reference),
        )
        row = cur.fetchone()
        if row is None:
            raise EditError(404, "not_found", "No such reply on this message.")
        state, recent, body, description, email_enc = row
        if state == "sent":
            return {"delivery": "sent", "changed": False}
        if state == "sending" and recent:
            raise EditError(409, "sending", "This reply is being sent now.")
        address = contacts.decrypt(email_enc) if switches.states(alias)[switches.EMAIL] else None
        cur.execute(
            "UPDATE report_reply SET delivery_code = %s, attempts = attempts + %s, "
            "last_attempt_at = now() WHERE id = %s",
            ("sending" if address else "no_email", 1 if address else 0, reply_id),
        )
    if address is None:
        return {"delivery": "no_email", "changed": state != "no_email"}
    text = json.loads(description) if isinstance(description, str) else description
    lang = "ml" if "ml" in text else "en"
    try:
        messages.send_reply(address, reference, body, lang)
        outcome = "sent"
    except messages.NotSent:
        outcome = "failed"
    with transaction.atomic(using=alias), connection.cursor() as cur:
        act_as(cur, actor_id)
        cur.execute(
            "UPDATE report_reply SET delivery_code = %s, "
            "sent_at = CASE WHEN %s THEN now() END WHERE id = %s",
            (outcome, outcome == "sent", reply_id),
        )
    return {"delivery": outcome, "changed": True}


# ---------------------------------------------------------------- blocking


def set_blocked(editor: Editor, reader_id: UUID, blocked: bool) -> dict[str, Any]:
    """Block: signed out everywhere, nothing more accepted, their scores stop counting."""
    cursor = editor.ledger.cursor
    row = editor.ledger.fetchone(
        "SELECT blocked_at IS NOT NULL, erased_at IS NOT NULL FROM reader WHERE id = %s FOR UPDATE",
        (reader_id,),
    )
    if row is None:
        raise EditError(404, "not_found", "No reader has this ID.")
    if row[0] == blocked:
        return {"id": str(reader_id), "blocked": blocked, "changed": False}
    if blocked:
        cursor.execute(
            "UPDATE reader SET blocked_at = now(), blocked_by = pap_current_user_id() "
            "WHERE id = %s",
            (reader_id,),
        )
        cursor.execute("DELETE FROM reader_session WHERE reader_id = %s", (reader_id,))
    else:
        # A deleted account kept its hashes only for the block: they go with it.
        cursor.execute(
            "UPDATE reader SET blocked_at = NULL, blocked_by = NULL, "
            "email_hmac = CASE WHEN erased_at IS NULL THEN email_hmac END, "
            "phone_hmac = CASE WHEN erased_at IS NULL THEN phone_hmac END WHERE id = %s",
            (reader_id,),
        )
    cursor.execute(
        "UPDATE work_rating SET is_counted = %s WHERE reader_id = %s", (not blocked, reader_id)
    )
    return {"id": str(reader_id), "blocked": blocked, "changed": True}


# ---------------------------------------------------------------- switches


def features(editor: Editor) -> dict[str, Any]:
    from django.conf import settings

    editor.ledger.cursor.execute(
        "SELECT DISTINCT ON (f.code) f.code, f.is_on, f.created_at, u.display_name "
        'FROM feature_switch f JOIN "user" u ON u.id = f.created_by ORDER BY f.code, f.id DESC'
    )
    changed = {row[0]: row[1:] for row in editor.ledger.cursor.fetchall()}
    ready = {
        switches.EMAIL: messages.is_set_up(CHANNEL_EMAIL),
        switches.PHONE: messages.is_set_up(CHANNEL_PHONE),
    }
    listed = []
    for code, default in switches.DEFAULTS.items():
        row = changed.get(code)
        listed.append(
            {
                "code": code,
                "label": _LABELS[code],
                "is_on": row[0] if row else default,
                "set_up": ready.get(code, True),
                "changed_at": row[1].isoformat() if row else None,
                "changed_by": row[2] if row else None,
            }
        )
    return {
        "open": bool(settings.READER_ENABLED),
        "sending_possible": any(
            f["is_on"] for f in listed if f["code"] in (switches.EMAIL, switches.PHONE)
        ),
        "features": listed,
    }


def set_features(editor: Editor, body: Any) -> dict[str, Any]:
    if not isinstance(body, dict) or not body:
        raise bad("send the switches to change, like {'ratings': false}")
    if unknown := sorted(set(body) - set(switches.DEFAULTS)):
        raise bad(f"unknown switches: {', '.join(unknown)}", {"allowed": list(switches.DEFAULTS)})
    if any(type(value) is not bool for value in body.values()):
        raise bad("a switch is true or false")
    editor.ledger.cursor.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('feature-switches', 0))"
    )
    now = {f["code"]: f for f in features(editor)["features"]}
    for code, wanted in body.items():
        if wanted == now[code]["is_on"]:
            continue
        if wanted and not now[code]["set_up"]:
            raise EditError(
                409,
                "not_set_up",
                f"{_LABELS[code]} cannot be turned on yet: this server has no "
                f"{'text message' if code == switches.PHONE else 'email'} provider.",
            )
        editor.ledger.cursor.execute(
            "INSERT INTO feature_switch (code, is_on) VALUES (%s, %s)", (code, wanted)
        )
    return features(editor)
