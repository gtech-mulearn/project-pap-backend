"""Edit a record: correct fields, clear one, withdraw it (soft delete) or restore it.

Nothing is overwritten (rule 7). Each changed field gets a new claim that supersedes the one
shown, with the editor's reason; the old claim stays in the ledger and in the history. Every
claim cites a source (rule 1): the one the request names, or, for an editorial fix that names
none, the source of the claim it corrects (source kind `editorial`). A new claim is unverified,
so the page shows `?` until a checker verifies it. Statuses and totals are not fields here,
so no request can set one (rules 5 and 6).

Display rule. A page shows, for each field, the claim with the latest valid_from and then the
latest in ledger order. A correction therefore keeps the valid_from of the claim it corrects
(so it wins), unless the request gives a later date (a new fact). A date earlier than the
value shown is refused: the new value would not show.

The projection row (`*_current`) is rebuilt from the claims (pap/ingest/projector.py), and
the record is queued for a page refresh (publish_outbox).

The service runs inside the caller's transaction; pap/staff/records.py opens it, locks the
record and rolls back for a check (?check=1).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any
from uuid import UUID

from django.utils import timezone

from pap.accounts.principal import StaffPrincipal
from pap.ingest import birth_date, text
from pap.ingest.ledger import Ledger, SourceRow
from pap.ingest.projector import Projector, Shown, as_date, is_withdrawn, shown_claims
from pap.ingest.workbooks import SourceDef
from pap.shared.constants import NATIONAL_STATE, SHARED_POSTS, WITHDRAWN
from pap.staff import checks
from pap.staff import registry as r
from pap.staff.actor import STAFF_CONSOLE

SOURCE_KINDS = ("official_api", "official_document", "community_data", "observation", "editorial")
EDITORIAL = "editorial"

# The "Data collector" source (decision D34): a value the research team collected without an
# official document. One source per team, date and method (a batch). Never for the facts that
# always need an official document: criminal cases, money amounts and election results.
COLLECTOR = "data_collector"
COLLECTION_METHODS = {
    "field_visit": "Field visit",
    "office_visit": "Visit to the office",
    "phone_call_to_office": "Phone call to the office",
    "notice_board": "Notice board",
    "ward_sabha": "Ward sabha or public meeting",
    "other": "Other",
}
COLLECTOR_REFUSED_KINDS = {"affidavit_case", "contest"}
COLLECTOR_REFUSED_FIELDS = {"votes_evm", "votes_postal", "votes_total", "result"}
DEFAULT_STATE = "kl"  # the pilot state; a request may name another
MAX_REASON = 1000
MAX_LISTED = 50
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
BODY_KEYS = {"values", "reason", "source", "valid_from", "expected", "machine_translated"}


class EditError(Exception):
    """A refused request: the HTTP status, a short code, a plain message and details."""

    def __init__(
        self, status: int, code: str, message: str, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def bad(message: str, details: dict[str, Any] | None = None) -> EditError:
    return EditError(400, "bad_request", message, details)


@dataclass(frozen=True)
class Record:
    entity_id: UUID
    public_id: str
    kind: r.Kind
    state: str
    redirected_from: str | None = None
    scope: UUID | None = None  # the place a new record's claims are scoped to (a work's seat)


@dataclass
class Request:
    """A write request's common parts, checked."""

    reason: dict[str, str]
    source: dict[str, Any] | None = None
    valid_from: date | None = None
    expected: dict[str, str] = field(default_factory=dict)
    machine_translated: frozenset[str] = frozenset()


def _today() -> date:
    return timezone.localdate()


def _as_dict(value: Any, what: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise bad(f"`{what}` must be an object")
    return value


def parse_request(body: Any, allowed: set[str] = BODY_KEYS) -> Request:
    """The reason, source, date and expected claims every write carries."""
    if not isinstance(body, dict):
        raise bad("send a JSON object")
    unknown = sorted(set(body) - allowed)
    if unknown:
        raise bad(f"unknown keys: {', '.join(unknown)}", {"allowed": sorted(allowed)})
    reason = body.get("reason")
    if not isinstance(reason, str) or len(checks.tidy(reason)) < 3:
        raise bad("give a `reason` (a sentence saying why this changes)")
    reason = checks.tidy(reason)
    if len(reason) > MAX_REASON:
        raise bad(f"`reason` is longer than {MAX_REASON} characters")
    if problem := text.personal_data_error(reason):
        raise bad(f"`reason` {problem}")
    valid_from = None
    if body.get("valid_from") is not None:
        checked, problem = checks.check(
            r.Field("valid_from", r.DATE, "Valid from"), body["valid_from"]
        )
        if problem:
            raise bad(f"`valid_from` {problem}")
        valid_from = date.fromisoformat(checked)
        if valid_from > _today():
            raise bad("`valid_from` is in the future")
    expected = _as_dict(body.get("expected"), "expected")
    if any(not isinstance(v, str) for v in expected.values()):
        raise bad("`expected` maps a field to the claim ID shown for it")
    machine = body.get("machine_translated") or []
    if not isinstance(machine, list) or any(not isinstance(k, str) for k in machine):
        raise bad("`machine_translated` is a list of field keys")
    source = body.get("source")
    if source is not None and not isinstance(source, dict):
        raise bad("`source` must be an object")
    return Request({"en": reason}, source, valid_from, dict(expected), frozenset(machine))


def source_extras(given: dict[str, Any]) -> dict[str, Any]:
    """The optional details of a new source from the Source box (note N46): the title in
    Malayalam (in Malayalam script), the official number and the number of pages."""
    out: dict[str, Any] = {"title_ml": None, "official_reference": None, "page_count": None}
    for key, spec in (
        ("title_ml", r.Field("title.ml", r.TEXT, "Title (Malayalam)")),
        ("official_reference", r.Field("official_reference", r.PLAIN, "Official number")),
    ):
        raw = given.get(key)
        if raw in (None, ""):
            continue
        checked, problem = checks.check(spec, raw)
        if problem:
            raise bad(f"`source.{key}` {problem}")
        out[key] = str(checked)
    raw = given.get("page_count")
    if raw not in (None, ""):
        if isinstance(raw, str) and raw.strip().isdigit():
            raw = int(raw.strip())  # form fields arrive as text
        checked, problem = checks.check(r.Field("page_count", r.WHOLE, "Pages"), raw)
        if problem or not 1 <= int(checked) <= 100_000:
            raise bad("`source.page_count` is the number of pages, a whole number from 1")
        out["page_count"] = int(checked)
    return out


class Editor:
    """Edits within one transaction, recorded as the acting staff account.

    `actor` is the signed-in person (or, in scripts and tests, a service key). `roles` are
    the roles that allow this request's writes: a person may write only records of a state
    one of those grants covers (`allow`). Reads pass no roles and are not limited.
    """

    def __init__(
        self,
        cursor: Any,
        raw_connection: Any,
        actor: str | StaffPrincipal = STAFF_CONSOLE,
        roles: tuple[str, ...] = (),
    ) -> None:
        self.ledger = Ledger(cursor, raw_connection)
        # The source of the record being created (an evidence link's ID names its document).
        self.creating_source: SourceRow | None = None
        self.principal = actor if isinstance(actor, StaffPrincipal) else None
        self.roles = roles
        try:
            if isinstance(actor, StaffPrincipal):
                self.ledger.act_as_user(actor.id)
            else:
                self.ledger.act_as(actor)
        except RuntimeError as exc:
            raise EditError(503, "not_set_up", f"Edits are not set up here: {exc}.") from exc
        self.projector = Projector(self.ledger)
        self._known_codes: dict[tuple[str, str], set[str]] = {}

    # ------------------------------------------------------------ finding records

    def find(self, ref: str) -> Record:
        """A record by its public ID or entity UUID; a merged person leads to the kept one."""
        ref = ref.strip()
        column = "id" if _UUID.fullmatch(ref) else "public_id"
        row = self.ledger.fetchone(
            f"SELECT id, public_id, entity_type_code, state_code FROM entity WHERE {column} = %s",  # noqa: S608 - column is one of two names
            (ref,),
        )
        if row is None:
            raise EditError(404, "not_found", f"No record has the ID {ref!r}.")
        redirected_from = None
        target = self.ledger.fetchone(
            "SELECT e.id, e.public_id, e.entity_type_code, e.state_code FROM person_redirect p "
            "JOIN entity e ON e.id = p.target_person_id WHERE p.retired_person_id = %s",
            (row[0],),
        )
        if target is not None:
            redirected_from, row = row[1], target
        kind = r.kind_of(row[2])
        if kind is None:
            raise EditError(
                422, "not_editable", f"Records of kind {row[2]!r} cannot be edited here yet."
            )
        return Record(UUID(str(row[0])), row[1], kind, row[3], redirected_from)

    def allow(self, state: str) -> None:
        """Refuse a write on a state the signed-in person's grants for this action do not
        cover (403 out_of_scope). Service accounts and reads are not limited here."""
        if self.principal is None or not self.roles:
            return
        if not self.principal.covers(state, self.roles):
            raise EditError(
                403,
                "out_of_scope",
                f"Your role does not cover records of state {state!r}.",
                {"state": state, "roles": list(self.roles)},
            )

    def allowed_states(self) -> list[str] | None:
        """The states `allow` accepts for this request; None when it limits nothing."""
        if self.principal is None or not self.roles or self.principal.is_admin:
            return None
        if any(g.national and g.role in self.roles for g in self.principal.grants):
            return None
        named = {g.state for g in self.principal.grants if g.state} | {NATIONAL_STATE}
        return sorted(s for s in named if self.principal.covers(s, self.roles))

    def allow_record(self, entity_id: UUID | str | None) -> None:
        """`allow` for the state of a record named by its entity ID (None: nothing named)."""
        if entity_id is not None:
            self.allow(
                self.ledger.fetch_required(
                    "SELECT state_code FROM entity WHERE id = %s", (entity_id,)
                )[0]
            )

    def lock(self, record: Record) -> None:
        """One edit of a record at a time (held until the transaction ends). Every write on
        an existing record takes this lock first, so the state scope is checked here."""
        self.allow(record.state)
        self.ledger.cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(record.entity_id),)
        )

    def claims(self, record: Record) -> dict[str, Shown]:
        return shown_claims(self.ledger, record.entity_id, record.state)

    def is_withdrawn(self, record: Record) -> bool:
        return record.entity_id in self.withdrawn_among([record.entity_id])

    # ------------------------------------------------------------ reading

    def describe(self, record: Record) -> dict[str, Any]:
        """Every field: the value shown and its claim, then the full history of the field."""
        shown = self.claims(record)
        verified = self._verified([s.claim_id for s in shown.values()])
        history = self._history(record)
        fields = []
        for f in record.kind.fields:
            current = shown.get(f.key)
            fields.append(
                {
                    **f.describe(),
                    "shown": self._shown(current, verified) if current else None,
                    "history": history.get(f.key, []),
                }
            )
        return {
            "id": record.public_id,
            "kind": record.kind.code,
            "redirected_from": record.redirected_from,
            "withdrawn": is_withdrawn(shown),
            "withdrawal_history": history.get(WITHDRAWN, []),
            "fields": fields,
        }

    def _shown(self, s: Shown, verified: set[str]) -> dict[str, Any]:
        return {
            "value": s.value,
            "claim_id": str(s.claim_id),
            "valid_from": s.valid_from.isoformat(),
            "source": s.hash12,
            "source_kind": s.source_kind,
            "verified": str(s.claim_id) in verified,
        }

    def _verified(self, claim_ids: list[UUID]) -> set[str]:
        if not claim_ids:
            return set()
        self.ledger.cursor.execute(
            "SELECT claim_id FROM claim_event WHERE event_type_code = 'verified' "
            "AND claim_id = ANY(%s)",
            ([str(i) for i in claim_ids],),
        )
        return {str(row[0]) for row in self.ledger.cursor.fetchall()}

    def _history(self, record: Record) -> dict[str, list[dict[str, Any]]]:
        self.ledger.cursor.execute(
            "SELECT c.field_key, c.id, c.value, c.valid_from, c.chain_seq, s.hash12, "
            "c.source_kind_code, c.supersession_reason, c.created_at, u.service_key "
            "FROM claim c LEFT JOIN source_current s ON s.entity_id = c.source_record_id "
            'LEFT JOIN "user" u ON u.id = c.created_by '
            "WHERE c.state_code = %s AND c.entity_id = %s ORDER BY c.field_key, c.chain_seq DESC",
            (record.state, record.entity_id),
        )
        out: dict[str, list[dict[str, Any]]] = {}
        for (
            key,
            cid,
            value,
            vf,
            seq,
            hash12,
            kind,
            why,
            at,
            service,
        ) in self.ledger.cursor.fetchall():
            out.setdefault(key, []).append(
                {
                    "claim_id": str(cid),
                    "value": _json(value),
                    "valid_from": vf.isoformat(),
                    "chain_seq": int(seq),
                    "source": hash12,
                    "source_kind": kind,
                    "reason": _json(why),
                    "recorded_at": at.isoformat(),
                    # A service name, or "staff" for a person (staff names stay private).
                    "recorded_by": service or "staff",
                }
            )
        return out

    def search(self, kind: r.Kind, query: str, limit: int = MAX_LISTED) -> list[dict[str, Any]]:
        """Records of a kind whose title (the value shown) contains the query."""
        pattern = "%" + re.sub(r"([%_\\])", r"\\\1", query.strip()) + "%"
        if kind.search_query:
            self.ledger.cursor.execute(kind.search_query, (pattern, pattern, limit))
        elif not kind.title_field:
            return []
        else:
            self._search_title(kind, pattern, limit)
        found = self.ledger.cursor.fetchall()
        hidden = self.withdrawn_among([UUID(str(row[2])) for row in found])
        return [
            {"id": public_id, "title": title, "withdrawn": UUID(str(eid)) in hidden}
            for public_id, title, eid in found
        ]

    def _search_title(self, kind: r.Kind, pattern: str, limit: int) -> None:
        self.ledger.cursor.execute(
            "WITH shown AS (SELECT DISTINCT ON (c.entity_id) c.entity_id, c.value #>> '{}' "
            "AS title FROM claim c JOIN entity e ON e.id = c.entity_id "
            "WHERE e.entity_type_code = %s AND c.field_key = %s "
            "ORDER BY c.entity_id, c.valid_from DESC, c.chain_seq DESC) "
            "SELECT e.public_id, s.title, e.id FROM shown s JOIN entity e ON e.id = s.entity_id "
            "WHERE s.title ILIKE %s ORDER BY s.title, e.public_id LIMIT %s",
            (kind.code, kind.title_field, pattern, limit),
        )

    def withdrawn_among(self, entity_ids: list[UUID]) -> set[UUID]:
        if not entity_ids:
            return set()
        self.ledger.cursor.execute(
            "SELECT DISTINCT ON (entity_id) entity_id, value FROM claim "
            "WHERE field_key = %s AND entity_id = ANY(%s) "
            "ORDER BY entity_id, valid_from DESC, chain_seq DESC",
            (WITHDRAWN, [str(i) for i in entity_ids]),
        )
        return {UUID(str(e)) for e, v in self.ledger.cursor.fetchall() if _json(v) is True}

    # ------------------------------------------------------------ creating

    def create(self, kind: r.Kind, body: Any) -> dict[str, Any]:
        """A new record: its identity (pap/staff/creators.py), then one claim per value, all
        citing the source the request names (a new fact needs a document, rule 1)."""
        from pap.staff.creators import CREATORS

        creator = CREATORS.get(kind.code)
        if not kind.can_create or creator is None:
            raise EditError(422, "not_creatable", f"{kind.label} records cannot be added here.")
        if not isinstance(body, dict):
            raise bad("send a JSON object")
        force_new = body.get("force_new", False)
        if not isinstance(force_new, bool):
            raise bad("`force_new` is true or false")
        national = kind.extra.get("state")  # parties and fronts are national records
        state = body.get("state", national or DEFAULT_STATE)
        if national and state != national:
            raise bad(f"{kind.label} records are national: `state` is {national!r}")
        if (
            not isinstance(state, str)
            or self.ledger.fetchone("SELECT 1 FROM state WHERE state_code = %s", (state,)) is None
        ):
            raise bad(f"`state` {state!r} is not a known state code")
        self.allow(state)
        request = parse_request({k: v for k, v in body.items() if k not in ("force_new", "state")})
        self_citing = bool(kind.extra.get("cites_itself"))  # a new source is its own document
        if self_citing and request.source:
            raise bad("a new source cites itself: give its link and details in `values` only")
        if not request.source and not self_citing:
            raise bad("a new record needs a `source` (the document that records it)")
        values = _as_dict(body.get("values"), "values")
        names = {f.key for f in kind.fields}
        unknown = sorted(set(values) - names)
        if unknown:
            raise bad(f"{kind.label} has no field {', '.join(map(repr, unknown))}")
        missing = sorted(
            f.key
            for f in kind.fields
            if (f.required or f.required_on_create) and values.get(f.key) in (None, "")
        )
        if missing:
            raise bad("these fields are required: " + ", ".join(missing), {"missing": missing})
        cleaned = self.check_values(kind, {k: v for k, v in values.items() if v is not None})
        broken = [p for rule in kind.rules for p in rule(cleaned)]
        if broken:
            raise EditError(
                422, "rule_broken", "The record would break a rule.", {"fields": dict(broken)}
            )
        if self_citing:
            self.creating_source = None
        else:
            source = self.source(state, request.source or {})
            self.check_document(kind, set(cleaned), source)
            if birth_date.FIELD in cleaned and kind.code == "person":
                raise EditError(
                    422,
                    "add_affidavit_first",
                    "Add the person, their MP or MLA term and their affidavit first; then edit "
                    "the person to give the date of birth.",
                    {"fields": [birth_date.FIELD]},
                )
            self.check_collector(kind, set(cleaned), source)
            if kind.extra.get("source_kind"):  # a field observation is ours, whatever it cites
                source = replace(source, kind=kind.extra["source_kind"])
            self.creating_source = source
        record = creator(self, kind, cleaned, state, force_new)
        if self_citing:
            # The creator stored the source; its own values cite it (rule 1, rule 2).
            if self.creating_source is None:
                raise RuntimeError("the source creator did not store the source")
            source = self.creating_source
        self.lock(record)
        broken = self.record_rules(record, {}, cleaned)
        if broken:
            raise EditError(
                422, "rule_broken", "The record would break a rule.", {"fields": dict(broken)}
            )
        valid_from = request.valid_from or _today()
        dated_by = kind.extra.get("dated_by")  # evidence holds from its document's date
        if request.valid_from is None and dated_by and cleaned.get(dated_by):
            valid_from = min(date.fromisoformat(str(cleaned[dated_by])), _today())
        written = {}
        for f in kind.fields:
            if f.identity or cleaned.get(f.key) is None:
                continue
            ref = self.ledger.correct(
                record.entity_id,
                record.state,
                f.key,
                cleaned[f.key],
                valid_from,
                source,
                self._locator(request),
                request.reason,
                machine_translated=f.key in request.machine_translated,
                scope_place_id=record.scope,
            )
            written[f.key] = {"value": cleaned[f.key], "claim_id": ref["claim"]}
        if not written:
            # A record added with only the keys of its ID (a contest before its figures are
            # known) still cites the document that records it: a live-state claim (rule 1).
            self.ledger.correct(
                record.entity_id,
                record.state,
                WITHDRAWN,
                False,
                valid_from,
                source,
                self._locator(request),
                request.reason,
                scope_place_id=record.scope,
            )
        self.after_change(record)
        return {
            "id": record.public_id,
            "kind": kind.code,
            "created": True,
            "values": written,
            "source": source.hash12 or None,
            "valid_from": valid_from.isoformat(),
        }

    def check_values(self, kind: r.Kind, values: dict[str, Any]) -> dict[str, Any]:
        """Every value checked against its field (all problems reported at once)."""
        cleaned: dict[str, Any] = {}
        problems: dict[str, str] = {}
        for key, raw in values.items():
            f = kind.field(key)
            if f is None:
                continue
            value, problem = checks.check(f, raw, self._codes_in_use(kind, f))
            if problem is None and f.type == r.REF:
                value, problem = self._reference(f, value)
            if problem:
                problems[key] = problem
            else:
                cleaned[key] = value
        if problems:
            raise bad("Some values were refused.", {"fields": problems})
        return cleaned

    # ------------------------------------------------------------ correcting fields

    def patch(self, record: Record, body: Any, *, full: bool = False) -> dict[str, Any]:
        """Correct the fields in body["values"]. `full` (PUT) needs every editable field."""
        request = parse_request(body)
        values = _as_dict(body.get("values"), "values")
        if not values:
            raise bad("give the fields to change in `values`")
        return self.apply(record, values, request, full=full)

    def clear(self, record: Record, field_key: str, body: Any) -> dict[str, Any]:
        request = parse_request(body or {}, BODY_KEYS - {"values", "machine_translated"})
        return self.apply(record, {field_key: None}, request)

    def apply(
        self, record: Record, values: dict[str, Any], request: Request, *, full: bool = False
    ) -> dict[str, Any]:
        kind = record.kind
        fixed = sorted(set(values) & {f.key for f in kind.fields if f.create_only})
        if fixed:
            raise EditError(
                422,
                "part_of_id",
                f"{', '.join(fixed)} is part of this record's ID and cannot change; withdraw "
                "the record and add a new one instead.",
            )
        names = {f.key for f in kind.editable}
        unknown = sorted(set(values) - names)
        if unknown:
            raise EditError(
                422 if WITHDRAWN in unknown else 400,
                "unknown_field",
                f"{kind.label} has no editable field {', '.join(map(repr, unknown))}"
                + (" (use DELETE to withdraw a record)" if WITHDRAWN in unknown else ""),
                {"editable": sorted(names)},
            )
        if full:
            missing = sorted(names - set(values))
            if missing:
                raise bad(
                    "PUT sets every editable field; these are missing (send null to clear one, "
                    "or use PATCH): " + ", ".join(missing),
                    {"missing": missing},
                )
        not_machine = sorted(request.machine_translated - names)
        if not_machine:
            raise bad(f"`machine_translated` names unknown fields: {', '.join(not_machine)}")
        shown = self.claims(record)
        if is_withdrawn(shown):
            raise EditError(
                409, "withdrawn", "This record is withdrawn; restore it before editing it."
            )

        # 1. Check every value (all problems at once).
        required = sorted(
            k
            for k, v in values.items()
            if v is None
            and (f := kind.field(k))
            and (f.required or (f.required_on_create and k in shown))
        )
        if required:
            raise bad(
                "Some values were refused.",
                {"fields": dict.fromkeys(required, "is required and cannot be cleared")},
            )
        cleaned: dict[str, Any] = {k: None for k, v in values.items() if v is None}
        cleaned |= self.check_values(kind, {k: v for k, v in values.items() if v is not None})

        # 2. Rules over the record as it would be. Only problems this edit brings are refused:
        # an older record that already breaks a rule can still have other fields corrected.
        before_values = {k: s.value for k, s in shown.items()}
        after = before_values | cleaned
        known = [p for rule in kind.rules for p in rule(before_values)]
        broken = [p for rule in kind.rules for p in rule(after) if p not in known]
        broken += self.record_rules(record, before_values, after)
        if broken:
            raise EditError(
                422, "rule_broken", "The record would break a rule.", {"fields": dict(broken)}
            )

        # 3. Stale edits: the claim the editor saw must still be the one shown.
        stale = {
            key: str(shown[key].claim_id) if key in shown else None
            for key, seen in request.expected.items()
            if key in cleaned and (str(shown[key].claim_id) if key in shown else None) != seen
        }
        if stale:
            raise EditError(
                409,
                "changed_meanwhile",
                "These fields changed since you opened the record; reload and try again.",
                {"shown_now": stale},
            )

        # 4. Write one claim per changed field.
        explicit = self.source(record.state, request.source) if request.source else None
        if explicit is not None:
            self.check_collector(record.kind, set(cleaned), explicit)
        if cleaned.get(birth_date.FIELD) is not None and kind.code == "person":
            before = shown.get(birth_date.FIELD)
            if not _same(before, cleaned[birth_date.FIELD], explicit):
                self.check_birth_date(record, explicit)
        changed, unchanged = [], []
        for key, new in cleaned.items():
            before = shown.get(key)
            if _same(before, new, explicit):
                unchanged.append(key)
                continue
            if new is None and (before is None or before.value is None):
                unchanged.append(key)
                continue
            valid_from = self._valid_from(key, before, request)
            source = explicit or self.editorial_source(record, before)
            self.check_document(kind, {key}, source)
            if new is not None:  # clearing a value needs no document of its own
                self.check_collector(kind, {key}, source)
            ref = self.ledger.correct(
                record.entity_id,
                record.state,
                key,
                new,
                valid_from,
                source,
                self._locator(request),
                request.reason,
                machine_translated=key in request.machine_translated,
            )
            changed.append((key, before, new, ref["claim"], valid_from, source))

        if changed:
            self.add_aliases(record, before_values, after)
            self.tighten_licence(record, after)
            self.after_change(record)
            now = self.claims(record)
            for key, *_rest, claim_id, _vf, _src in changed:
                if key in now and str(now[key].claim_id) != claim_id:
                    raise EditError(  # cannot happen when _valid_from holds; never store it
                        409, "not_shown", f"The new value of {key} would not be shown."
                    )
        return {
            "id": record.public_id,
            "kind": kind.code,
            "changed": [
                {
                    "field": key,
                    "before": None
                    if b is None
                    else {"value": b.value, "claim_id": str(b.claim_id)},
                    "after": {
                        "value": new,
                        "claim_id": claim_id,
                        "valid_from": vf.isoformat(),
                        "source": src.hash12 or None,
                        "source_kind": src.kind,
                        "verified": False,
                    },
                }
                for key, b, new, claim_id, vf, src in changed
            ],
            "unchanged": unchanged,
        }

    def tighten_licence(self, record: Record, after: dict[str, Any]) -> None:
        """A source marked link-only is link-only everywhere at once (the loaders' rule):
        every claim that cites it stops being published."""
        key = record.kind.extra.get("only_tightens")
        if key and after.get(key) is False:
            self.ledger.cursor.execute(
                "UPDATE source_record SET publishable = false WHERE id = %s AND state_code = %s",
                (record.entity_id, record.state),
            )
            self.projector.rebuild_citing(record.entity_id)

    def check_document(self, kind: r.Kind, keys: set[str], source: SourceRow) -> None:
        """Some facts stand only on one kind of document: what a candidate declared (assets,
        criminal cases) only on their affidavit, never on news (rule 1 and the affidavit
        rule). `document_types` names the fields and the record types they accept."""
        wanted = kind.extra.get("document_types")
        if not wanted:
            return
        fields, types = wanted
        if not keys & set(fields):
            return
        found = self.ledger.fetchone(
            "SELECT record_type_code FROM source_record WHERE id = %s", (source.id,)
        )
        if found is None or found[0] not in types:
            raise EditError(
                422,
                "wrong_document",
                f"{', '.join(sorted(keys & set(fields)))} can only be recorded from "
                f"{' or '.join(types)}, not {found[0] if found else 'this source'}.",
                {"accepted": list(types)},
            )

    def check_birth_date(self, record: Record, source: SourceRow | None) -> None:
        """A date of birth is kept only for an MP or MLA, and only when the request names that
        person's own affidavit as its source (owner decision, 31 Dec 2026)."""
        fields = {"fields": [birth_date.FIELD]}
        if not birth_date.holds_seat(self.ledger, record.entity_id):
            raise EditError(
                422,
                "not_mp_or_mla",
                "A date of birth is kept only for a person with an MP or MLA term on record.",
                fields,
            )
        if source is None or not birth_date.is_own_affidavit(
            self.ledger, record.entity_id, source.id
        ):
            raise EditError(
                422,
                "needs_affidavit",
                "A date of birth needs this person's own affidavit as its source. Choose the "
                "source document of an affidavit on this person's record.",
                fields,
            )

    def add_aliases(self, record: Record, before: dict[str, Any], after: dict[str, Any]) -> None:
        """A corrected official number (a work's order number) is added as an alias, so a
        later upload that names the work by it finds this record. The old number stays an
        alias too: identifiers are never deleted."""
        alias = record.kind.extra.get("external_key")
        if not alias:
            return
        key, system, scope_field = alias
        new = after.get(key)
        if new and new != before.get(key):
            self.ledger.external_id(
                record.entity_id, record.state, system, str(new), str(after.get(scope_field) or "")
            )

    def record_rules(
        self, record: Record, before: dict[str, Any], after: dict[str, Any]
    ) -> list[tuple[str, str]]:
        """Rules that need the database. Like the kind rules, only problems the change brings
        count."""
        problems: list[tuple[str, str]] = []
        if record.kind.extra.get("one_sitting_holder"):
            problems += self._overlapping_terms(record, before, after)
        if record.kind.extra.get("one_front_at_a_time"):
            problems += self._overlapping_memberships(record, before, after)
        if (
            record.kind.extra.get("parent_for_assembly_seats")
            and after.get("parent_pc_id")
            and after.get("parent_pc_id") != before.get("parent_pc_id")
        ):
            seat_type = self.ledger.fetch_required(
                "SELECT seat_type_code FROM constituency WHERE id = %s", (record.entity_id,)
            )[0]
            if seat_type != "ac":
                problems.append(("parent_pc_id", "only an Assembly seat lies in a Lok Sabha seat"))
        for key, (other, message) in record.kind.extra.get("go_together", {}).items():
            if (after.get(key) is None) != (after.get(other) is None) and (
                (before.get(key) is None) == (before.get(other) is None) or not before
            ):
                missing = other if after.get(other) is None else key
                problems.append((missing, message))
        for key, (other, message) in record.kind.extra.get("one_of", {}).items():
            both = after.get(key) is not None and after.get(other) is not None
            known = before.get(key) is not None and before.get(other) is not None
            if both and not known:
                problems.append((other, message))
        no_place = record.kind.extra.get("only_without_place")
        if no_place and after.get(no_place) is True and before.get(no_place) is not True:
            self.ledger.cursor.execute(
                "SELECT id FROM work_place WHERE work_id = %s", (record.entity_id,)
            )
            links = {UUID(str(x[0])) for x in self.ledger.cursor.fetchall()}
            if links - self.withdrawn_among(list(links)):
                problems.append((no_place, "this work has a place; withdraw the place first"))
        original = record.kind.extra.get("original_text")
        if original:
            language = self.ledger.fetchone(original, (record.entity_id,))
            key = f"promise_text.{language[0]}" if language and language[0] else None
            if key and before.get(key) is not None and after.get(key) is None:
                problems.append((key, "the text in the manifesto's own language cannot be cleared"))
        tightens = record.kind.extra.get("only_tightens")
        if tightens and after.get(tightens) is True and before.get(tightens) is not True:
            stored = self.ledger.fetchone(
                "SELECT publishable FROM source_record WHERE id = %s", (record.entity_id,)
            )
            if stored is not None and stored[0] is False:
                problems.append(
                    (tightens, "a link-only source stays link-only (its licence was checked)")
                )
        dated = record.kind.extra.get("month_in_id")  # an election's poll month is in its ID
        if dated and after.get(dated) and after.get(dated) != before.get(dated):
            month = re.search(r"/(\d{4}-\d{2})/", record.public_id)
            if month and not str(after[dated]).startswith(month.group(1)):
                problems.append(
                    (
                        dated,
                        f"the poll month {month.group(1)} is part of this election's ID; a poll "
                        "in another month is another election",
                    )
                )
        alias = record.kind.extra.get("external_key")
        if alias:
            key, system, scope_field = alias
            new = after.get(key)
            if new and new != before.get(key):
                holder = self.ledger.find_external(
                    record.state, system, str(new), str(after.get(scope_field) or "")
                )
                if holder is not None and holder != record.entity_id:
                    other = self.ledger.fetch_required(
                        "SELECT public_id FROM entity WHERE id = %s", (holder,)
                    )
                    problems.append((key, f"{new} is already the number of {other[0]}"))
        for key in record.kind.extra.get("not_itself", ()):
            if after.get(key) == record.public_id and before.get(key) != record.public_id:
                problems.append((key, "a record cannot name itself here"))
        spans = record.kind.extra.get("one_at_a_time")
        if spans:
            problems += self._one_at_a_time(record, before, after, *spans)
        if record.kind.extra.get("whole_alone"):
            problems += self._whole_alone(record, before, after)
        cycle = record.kind.extra.get("no_cycle")
        if cycle:
            key, table, column = cycle
            new = after.get(key)
            if (
                new
                and new != before.get(key)
                and new != record.public_id
                and self._leads_back(record, str(new), table, column)
            ):
                problems.append((key, f"{new} is already part of this record (a loop)"))
        level_key = record.kind.extra.get("national_by")
        if level_key and after.get(level_key) is not None:
            national = after.get(level_key) in r.NATIONAL_LEVELS
            if national != (record.state == "in") and after.get(level_key) != before.get(level_key):
                problems.append(
                    (
                        level_key,
                        "this record is "
                        + ("national" if record.state == "in" else f"filed under {record.state}")
                        + "; a change of level cannot move it between national and state: "
                        "add the record again at the right level",
                    )
                )
        return problems

    def _siblings(self, record: Record, query: str) -> list[tuple[UUID, str, dict[str, Shown]]]:
        """Live records the query names (entity id, public id, claims shown)."""
        self.ledger.cursor.execute(query, (record.entity_id,))
        found = [UUID(str(row[0])) for row in self.ledger.cursor.fetchall()]
        hidden = self.withdrawn_among(found)
        out = []
        for eid in found:
            if eid in hidden:
                continue
            row = self.ledger.fetch_required(
                "SELECT public_id, state_code FROM entity WHERE id = %s", (eid,)
            )
            out.append((eid, row[0], shown_claims(self.ledger, eid, row[1])))
        return out

    def _one_at_a_time(
        self,
        record: Record,
        before: dict[str, Any],
        after: dict[str, Any],
        query: str,
        start: str,
        end: str,
        message: str,
    ) -> list[tuple[str, str]]:
        """Dated links of one owner may not come to overlap (one district at a time)."""
        span_before = (as_date(before.get(start)), as_date(before.get(end)))
        span_after = (as_date(after.get(start)), as_date(after.get(end)))
        if before and span_before == span_after:
            return []
        others = []
        for _eid, public_id, shown in self._siblings(record, query):
            first = as_date(shown[start].value) if start in shown else None
            last = as_date(shown[end].value) if end in shown else None
            others.append((public_id, (first, last)))
        known = [p for p, span in others if _overlap(span_before, span)] if before else []
        new = [p for p, span in others if _overlap(span_after, span) and p not in known]
        if not new:
            return []
        key = end if span_before[1] != span_after[1] else start
        return [(key, f"{message} ({', '.join(new[:5])})")]

    def _whole_alone(
        self, record: Record, before: dict[str, Any], after: dict[str, Any]
    ) -> list[tuple[str, str]]:
        """A place that lies wholly in one Assembly segment lies in no other."""
        if before and before.get("overlap_kind_code") == after.get("overlap_kind_code"):
            return []
        others = self._siblings(
            record,
            "SELECT y.id FROM place_overlap x JOIN place_overlap y "
            "ON y.place_id = x.place_id AND y.id <> x.id WHERE x.id = %s",
        )
        if not others:
            return []
        if after.get("overlap_kind_code") == "whole":
            return [
                (
                    "overlap_kind_code",
                    "this place lies in other segments too ("
                    + ", ".join(o[1] for o in others[:5])
                    + "); it cannot lie wholly in this one",
                )
            ]
        whole = [
            o[1]
            for o in others
            if o[2].get("overlap_kind_code") and o[2]["overlap_kind_code"].value == "whole"
        ]
        if whole and not before:
            return [
                (
                    "assembly_seat_id",
                    f"this place lies wholly in another segment ({', '.join(whole[:5])}); "
                    "correct that one to 'part' first",
                )
            ]
        return []

    def _leads_back(self, record: Record, start: str, table: str, column: str) -> bool:
        """Following `column` up from `start` reaches this record (a parent loop)."""
        found = self.ledger.fetchone("SELECT id FROM entity WHERE public_id = %s", (start,))
        current = UUID(str(found[0])) if found else None
        seen: set[UUID] = set()
        while current is not None and current not in seen:
            if current == record.entity_id:
                return True
            seen.add(current)
            row = self.ledger.fetchone(
                f"SELECT {column} FROM {table} WHERE entity_id = %s",  # noqa: S608 - names from the registry
                (current,),
            )
            current = UUID(str(row[0])) if row and row[0] else None
        return False

    def _overlapping_memberships(
        self, record: Record, before: dict[str, Any], after: dict[str, Any]
    ) -> list[tuple[str, str]]:
        """A party is in one front at a time: a membership's dates may not come to overlap
        another live membership of the same party (in any front)."""
        span_before = (as_date(before.get("from_on")), as_date(before.get("to_on")))
        span_after = (as_date(after.get("from_on")), as_date(after.get("to_on")))
        if before and span_before == span_after:
            return []
        self.ledger.cursor.execute(
            "SELECT e.id, e.public_id, e.state_code FROM front_membership m "
            "JOIN entity e ON e.id = m.id "
            "WHERE m.party_id = (SELECT party_id FROM front_membership WHERE id = %s) "
            "AND m.id <> %s ORDER BY e.public_id",
            (record.entity_id, record.entity_id),
        )
        rows = self.ledger.cursor.fetchall()
        hidden = self.withdrawn_among([UUID(str(row[0])) for row in rows])
        others = []
        for eid, public_id, state in rows:
            if UUID(str(eid)) in hidden:
                continue
            shown = shown_claims(self.ledger, UUID(str(eid)), state)
            start = as_date(shown["from_on"].value) if "from_on" in shown else None
            end = as_date(shown["to_on"].value) if "to_on" in shown else None
            others.append((public_id, (start, end)))

        def clashes(span: tuple[date | None, date | None]) -> list[str]:
            return [pid for pid, other in others if _overlap(span, other)]

        known = clashes(span_before) if before else []  # a new record has no clashes yet
        new = [pid for pid in clashes(span_after) if pid not in known]
        if not new:
            return []
        field = "to_on" if span_before[1] != span_after[1] else "from_on"
        return [
            (
                field,
                "these dates overlap another membership of this party ("
                + ", ".join(new[:5])
                + "); a party is in one front at a time, so end that membership first",
            )
        ]

    def _overlapping_terms(
        self, record: Record, before: dict[str, Any], after: dict[str, Any]
    ) -> list[tuple[str, str]]:
        """A post has one holder at a time: a term's dates may not come to overlap another
        live term of the same post (one ending on the day the next begins is fine). A
        committee's member post is shared, so it is left out."""
        span_before = (as_date(before.get("start_on")), as_date(before.get("end_on")))
        span_after = (as_date(after.get("start_on")), as_date(after.get("end_on")))
        if before and span_before == span_after:
            return []
        role = self.ledger.fetch_required(
            "SELECT p.role_code FROM office_term t JOIN post p ON p.id = t.post_id WHERE t.id = %s",
            (record.entity_id,),
        )[0]
        if role in SHARED_POSTS:
            return []
        self.ledger.cursor.execute(
            "SELECT c.entity_id, c.public_id, c.start_on, c.end_on FROM office_term_current c "
            "JOIN office_term t ON t.id = c.entity_id "
            "WHERE t.post_id = (SELECT post_id FROM office_term WHERE id = %s) "
            "AND c.entity_id <> %s ORDER BY c.start_on NULLS FIRST, c.public_id",
            (record.entity_id, record.entity_id),
        )
        rows = self.ledger.cursor.fetchall()
        hidden = self.withdrawn_among([UUID(str(row[0])) for row in rows])
        others = [
            (public_id, start, end)
            for eid, public_id, start, end in rows
            if UUID(str(eid)) not in hidden
        ]

        def clashes(span: tuple[date | None, date | None]) -> list[str]:
            return [pid for pid, start, end in others if _overlap(span, (start, end))]

        known = clashes(span_before) if before else []  # a new record has no clashes yet
        new = [pid for pid in clashes(span_after) if pid not in known]
        if not new:
            return []
        field = "end_on" if span_before[1] != span_after[1] else "start_on"
        return [
            (
                field,
                "these dates overlap another term of the same post ("
                + ", ".join(new[:5])
                + "); a post has one holder at a time, so correct or end that term first",
            )
        ]

    def _valid_from(self, key: str, before: Shown | None, request: Request) -> date:
        if request.valid_from is None:
            return before.valid_from if before else _today()
        if before and request.valid_from < before.valid_from:
            raise EditError(
                422,
                "dated_too_early",
                f"{key} shows a value dated {before.valid_from.isoformat()}; a new value dated "
                f"{request.valid_from.isoformat()} would not show. Leave out `valid_from` to "
                "correct that value, or give a date on or after it.",
            )
        return request.valid_from

    def _locator(self, request: Request) -> dict[str, Any]:
        locator: dict[str, Any] = {"via": "staff_console"}
        page = (request.source or {}).get("page")
        if isinstance(page, int) and not isinstance(page, bool) and page > 0:
            locator["page"] = page
        return locator

    def _codes_in_use(self, kind: r.Kind, f: r.Field) -> set[str]:
        if f.type != r.CODE:
            return set()
        key = (kind.code, f.key)
        if key not in self._known_codes:
            self.ledger.cursor.execute(
                "SELECT DISTINCT c.value #>> '{}' FROM claim c "
                "JOIN entity e ON e.id = c.entity_id WHERE e.entity_type_code = %s "
                "AND c.field_key = %s AND jsonb_typeof(c.value) = 'string'",
                (kind.code, f.key),
            )
            self._known_codes[key] = {row[0] for row in self.ledger.cursor.fetchall()}
            if f.list_name == "topic":  # a topic added in the console (pap/staff/reference.py)
                self.ledger.cursor.execute("SELECT code FROM topic")
                self._known_codes[key] |= {row[0] for row in self.ledger.cursor.fetchall()}
        return self._known_codes[key]

    def _reference(self, f: r.Field, value: str) -> tuple[Any, str | None]:
        """The public ID of the record a REF names: it exists, is of an allowed kind, is not
        withdrawn, and a merged person is replaced by the person kept."""
        if value in f.literals:
            return value, None
        try:
            target = self.find_any(value)
        except EditError as exc:
            return None, exc.message
        if target[2] not in f.targets:
            return None, f"{value!r} is a {target[2]}, not a {' or '.join(f.targets)}"
        if target[0] in self.withdrawn_among([target[0]]):
            return None, f"{target[1]!r} is withdrawn"
        if f.target_check and self.ledger.fetchone(f.target_check[0], (target[1],)) is None:
            return None, f"{target[1]!r} {f.target_check[1]}"
        return target[1], None

    def find_any(self, ref: str) -> tuple[UUID, str, str, str]:
        """(entity id, public id, kind, state) of any record, following person merges."""
        column = "id" if _UUID.fullmatch(ref) else "public_id"
        row = self.ledger.fetchone(
            f"SELECT id, public_id, entity_type_code, state_code FROM entity WHERE {column} = %s",  # noqa: S608 - column is one of two names
            (ref,),
        )
        if row is None:
            raise EditError(404, "not_found", f"No record has the ID {ref!r}.")
        target = self.ledger.fetchone(
            "SELECT e.id, e.public_id, e.entity_type_code, e.state_code FROM person_redirect p "
            "JOIN entity e ON e.id = p.target_person_id WHERE p.retired_person_id = %s",
            (row[0],),
        )
        row = target or row
        return UUID(str(row[0])), row[1], row[2], row[3]

    # ------------------------------------------------------------ sources

    def source(self, state: str, given: dict[str, Any]) -> SourceRow:
        """The source a request names: an existing source record, or a new web link."""
        self.allow(state)  # every write that cites a source writes into `state`
        kind = given.get("kind", "official_document")
        if kind not in SOURCE_KINDS:
            raise bad(f"`source.kind` is one of: {', '.join(SOURCE_KINDS)}")
        if "collector" in given:
            return self.collector_source(state, given)
        if given.get("id"):
            ref = str(given["id"]).strip()
            row = self.ledger.fetchone(
                "SELECT c.entity_id, c.state_code, c.hash12, r.publishable FROM source_current c "
                "JOIN source_record r ON r.id = c.entity_id AND r.state_code = c.state_code "
                "WHERE c.hash12 = %s OR c.public_id = %s OR c.entity_id::text = %s LIMIT 2",
                (ref, ref, ref),
            )
            if row is None:
                raise bad(f"no source record has the ID {ref!r}")
            return SourceRow(UUID(str(row[0])), row[1], row[2] or "", kind, bool(row[3]))
        url, title = given.get("url"), given.get("title")
        if not isinstance(url, str) or not isinstance(title, str) or not given.get("publisher"):
            raise bad(
                '`source` is either {"id": <source ID>} or a web link with `url`, `title` '
                "and `publisher` (optional: `title_ml`, `official_reference`, `document_on`, "
                "`record_type`, `page_count`, `kind`, `link_only`, `page`)"
            )
        link, problem = checks.check(r.Field("url", r.URL, "Link"), url)
        if problem:
            raise bad(f"`source.url` {problem}")
        document_on = None
        if given.get("document_on") is not None:
            checked, problem = checks.check(
                r.Field("document_on", r.DATE, "Date"), given["document_on"]
            )
            if problem:
                raise bad(f"`source.document_on` {problem}")
            document_on = date.fromisoformat(checked)
        record_type = given.get("record_type", "web_page")
        types = checks.allowed_codes(
            r.Field("record_type", r.CODE, "Type", list_name="document_type")
        )
        if record_type not in types:
            raise bad(f"`source.record_type` is one of: {', '.join(sorted(types))}")
        for name in ("title", "publisher"):
            if problem := text.personal_data_error(given[name]):
                raise bad(f"`source.{name}` {problem}")
        extra = source_extras(given)
        return self.ledger.source(
            SourceDef(
                key="staff",
                title=checks.tidy(title),
                publisher=checks.tidy(str(given["publisher"])),
                url=link,
                record_type_code=record_type,
                document_on=document_on,
                title_ml=extra["title_ml"],
                official_reference=extra["official_reference"],
                page_count=extra["page_count"],
                source_kind_code=kind,
                publishable=not bool(given.get("link_only")),
            ),
            state,
        )

    def collector_source(self, state: str, given: dict[str, Any]) -> SourceRow:
        """A "Data collector" source (D34): who collected the value (the team, never a phone
        number or email), when and how. It is stored as a source like any other, so every
        value still names its source, and an official document found later wins."""
        box = given.get("collector")
        extra = sorted(set(given) - {"collector", "kind", "page"})
        if not isinstance(box, dict) or extra:
            raise bad(
                '`source` for collected data is {"collector": {"team", "collected_on", '
                '"method", "note"?}} and nothing else'
            )
        team = box.get("team")
        checked, problem = checks.check(r.Field("team.en", r.TEXT, "Team"), team)
        if problem:
            raise bad(f"`source.collector.team` {problem}")
        team = str(checked)
        on, problem = checks.check(
            r.Field("collected_on", r.DATE, "Collected on"), box.get("collected_on")
        )
        if problem:
            raise bad(f"`source.collector.collected_on` {problem}")
        if date.fromisoformat(on) > _today():
            raise bad("`source.collector.collected_on` cannot be in the future")
        method = box.get("method")
        if method not in COLLECTION_METHODS:
            raise bad(
                "`source.collector.method` is one of: " + ", ".join(COLLECTION_METHODS),
                {"options": [{"code": c, "label": t} for c, t in COLLECTION_METHODS.items()]},
            )
        note = None
        if box.get("note") not in (None, ""):
            note, problem = checks.check(r.Field("note", r.PLAIN, "Note"), box["note"])
            if problem:
                raise bad(f"`source.collector.note` {problem}")
        label = COLLECTION_METHODS[method].lower()
        return self.ledger.source(
            SourceDef(
                key="collector",
                title=f"Collected by {team} on {date.fromisoformat(on):%d-%m-%Y} ({label})",
                publisher=team,
                # No document, so no web link: the source names the batch instead.
                url=f"urn:pap:collector:{method}:{on}:{text.slugify(team) or 'team'}",
                record_type_code="other",
                document_on=date.fromisoformat(on),
                source_kind_code="observation",
                acquired_via_code=COLLECTOR,
                note=str(note) if note else None,
            ),
            state,
        )

    def check_collector(self, kind: r.Kind, keys: set[str], source: SourceRow) -> None:
        """Criminal cases, money amounts and election results always need an official
        document (D34): refuse a Data collector source for them."""
        found = self.ledger.fetchone(
            "SELECT acquired_via_code FROM source_record WHERE id = %s", (source.id,)
        )
        if found is None or found[0] != COLLECTOR:
            return
        refused = sorted(
            k
            for k in keys
            if kind.code in COLLECTOR_REFUSED_KINDS
            or k in COLLECTOR_REFUSED_FIELDS
            or (kind.field(k) is not None and kind.field(k).type == r.PAISE)  # type: ignore[union-attr]
        )
        if refused:
            raise EditError(
                422,
                "needs_official_document",
                f"{', '.join(refused)} need an official document; collected data cannot "
                "be used for criminal cases, money amounts or election results.",
                {"fields": refused},
            )

    def editorial_source(
        self, record: Record, before: Shown | None, fallback: Record | None = None
    ) -> SourceRow:
        """An editorial fix cites the source of the value it corrects, or failing that the
        source of the record's latest claim (or of `fallback`, the parent being withdrawn,
        for a child with no claims of its own, such as a photo). Otherwise a source is
        needed."""
        if before is not None:
            source_id = before.source_id
        elif record.kind.extra.get("cites_itself"):
            source_id = record.entity_id  # a correction of a source cites that source
        else:
            row = None
            for each in (record, fallback):
                if each is None or row is not None:
                    continue
                row = self.ledger.fetchone(
                    "SELECT source_record_id FROM claim WHERE state_code = %s "
                    "AND entity_id = %s ORDER BY created_at DESC, chain_seq DESC LIMIT 1",
                    (each.state, each.entity_id),
                )
            if row is None:
                raise bad("this record cites no source yet: name one in `source`")
            source_id = UUID(str(row[0]))
        row = self.ledger.fetch_required(
            "SELECT r.id, r.state_code, coalesce(c.hash12, ''), r.publishable FROM source_record r "
            "LEFT JOIN source_current c ON c.entity_id = r.id WHERE r.id = %s",
            (source_id,),
        )
        return SourceRow(UUID(str(row[0])), row[1], row[2], EDITORIAL, bool(row[3]))

    # ------------------------------------------------------------ withdraw and restore

    def withdraw(self, record: Record, body: Any) -> dict[str, Any]:
        """Soft delete: a `withdrawn` claim with the reason. Refused while other records name
        this one; its own children (identity-linked, e.g. a work's money events) are withdrawn
        with it only when the request says cascade=true."""
        body = body or {}
        cascade = body.get("cascade", False) if isinstance(body, dict) else False
        if not isinstance(cascade, bool):
            raise bad("`cascade` is true or false")
        request = parse_request(
            {k: v for k, v in body.items() if k != "cascade"} if isinstance(body, dict) else body,
            {"reason", "source"},
        )
        if is_withdrawn(self.claims(record)):
            return {"id": record.public_id, "withdrawn": True, "changed": False, "also": []}
        family = self.family(record)
        if family and not cascade:
            raise EditError(
                409,
                "has_children",
                f"{len(family)} record(s) belong to this one. Withdraw them first, or send "
                "cascade=true to withdraw them in the same request with the same reason.",
                {"children": [c.public_id for c in family][:MAX_LISTED]},
            )
        blocking = [b for each in (record, *family) for b in self.blockers(each)]
        if blocking:
            raise EditError(
                409,
                "still_used",
                f"{len(blocking)} record(s) depend on this one (terms, candidacies, ...); "
                "withdraw or correct them first.",
                {"used_by": blocking[:MAX_LISTED]},
            )
        leaving = {record.public_id, *(c.public_id for c in family)}
        pointing = [
            p for each in (record, *family) for p in self.referring(each) if p["id"] not in leaving
        ]
        if pointing:
            raise EditError(
                409,
                "still_named",
                f"{len(pointing)} record(s) name this one; change them first.",
                {"named_by": pointing[:MAX_LISTED]},
            )
        explicit = self.source(record.state, request.source) if request.source else None
        for each in (*family, record):
            self.lock(each)
            locator = self._locator(request)
            kept = self.projector.kept_for_withdrawal(each.entity_id)
            if kept:
                # Columns no claim backs (a term's House term): saved so a restore keeps them.
                locator["kept"] = kept
            self.ledger.correct(
                each.entity_id,
                each.state,
                WITHDRAWN,
                True,
                _today(),
                explicit or self.editorial_source(each, None, fallback=record),
                locator,
                request.reason,
            )
            self.after_change(each)
        return {
            "id": record.public_id,
            "withdrawn": True,
            "changed": True,
            "also": [c.public_id for c in family],
        }

    def family(self, record: Record, seen: set[UUID] | None = None) -> list[Record]:
        """The live records attached to this one, and theirs, children first."""
        seen = seen if seen is not None else {record.entity_id}
        out: list[Record] = []
        for child_id, public_id, kind_code, state in self.children(record):
            if child_id in seen:
                continue
            seen.add(child_id)
            kind = r.kind_of(kind_code) or r.Kind(kind_code, kind_code, ())
            child = Record(child_id, public_id, kind, state)
            out += [*self.family(child, seen), child]
        return out

    # ------------------------------------------------------------ an observation's documents

    def _observation_only(self, record: Record) -> None:
        if record.kind.code != "field_observation":
            raise EditError(
                422, "not_an_observation", "Only a field observation lists its documents here."
            )

    def observation_sources(self, record: Record) -> dict[str, Any]:
        """The documents a field observation cites (its notes and photos)."""
        self._observation_only(record)
        self.ledger.cursor.execute(
            "SELECT c.public_id, c.hash12, c.title ->> 'en', f.source_locators "
            "FROM field_observation_source f "
            "JOIN source_current c ON c.entity_id = f.source_record_id "
            "WHERE f.observation_id = %s ORDER BY f.id",
            (record.entity_id,),
        )
        return {
            "id": record.public_id,
            "sources": [
                {
                    "id": pid,
                    "source": hash12 or None,
                    "title": title,
                    "locators": json.loads(locators) if isinstance(locators, str) else locators,
                }
                for pid, hash12, title, locators in self.ledger.cursor.fetchall()
            ],
        }

    def add_observation_source(self, record: Record, body: Any) -> dict[str, Any]:
        """One more document for a live observation (more notes, a photo). A document is added
        once; nothing is taken away here (withdraw the observation and add it again instead).
        The reason is kept with the document's place in it."""
        self._observation_only(record)
        request = parse_request(body or {}, {"reason", "source"})
        if not request.source:
            raise bad("name the document in `source`")
        if is_withdrawn(self.claims(record)):
            raise EditError(
                409, "withdrawn", "This observation is withdrawn; restore it before adding to it."
            )
        source = self.source(record.state, request.source)
        if self.ledger.fetchone(
            "SELECT 1 FROM field_observation_source WHERE observation_id = %s "
            "AND source_record_id = %s",
            (record.entity_id, source.id),
        ):
            raise EditError(409, "exists", "The observation already cites this document.")
        self.ledger.cursor.execute(
            "INSERT INTO field_observation_source (observation_id, source_record_id, "
            "source_locators) VALUES (%s, %s, %s)",
            (
                record.entity_id,
                source.id,
                json.dumps([{**self._locator(request), "reason": request.reason}]),
            ),
        )
        return {"id": record.public_id, "source": source.hash12 or None, "added": True}

    def restore(self, record: Record, body: Any) -> dict[str, Any]:
        request = parse_request(body or {}, {"reason", "source"})
        shown = self.claims(record)
        if not is_withdrawn(shown):
            return {"id": record.public_id, "withdrawn": False, "changed": False}
        parents = self.withdrawn_parents(record)
        if parents:
            raise EditError(
                409,
                "parent_withdrawn",
                "This record belongs to a withdrawn record; restore that first.",
                {"withdrawn_parents": parents},
            )
        twins_query = record.kind.extra.get("twins")  # records that hold the same identity
        if twins_query:
            self.ledger.cursor.execute(twins_query, (record.entity_id,))
            twins = self.ledger.cursor.fetchall()
            hidden = self.withdrawn_among([UUID(str(t[0])) for t in twins])
            live_twins = sorted(t[1] for t in twins if UUID(str(t[0])) not in hidden)
            if live_twins:
                raise EditError(
                    409,
                    "twin_live",
                    "Another record holds the same fact; withdraw it first, or it would count "
                    "twice.",
                    {"twins": live_twins},
                )
        # A link restored beside a newer one would break one-at-a-time rules.
        values = {k: s.value for k, s in shown.items() if k != WITHDRAWN}
        clashes: list[tuple[str, str]] = []
        spans = record.kind.extra.get("one_at_a_time")
        if spans:
            clashes += self._one_at_a_time(record, {}, values, *spans)
        if record.kind.extra.get("whole_alone"):
            clashes += self._whole_alone(record, {}, values)
        if record.kind.extra.get("one_sitting_holder"):
            clashes += self._overlapping_terms(record, {}, values)
        if record.kind.extra.get("one_front_at_a_time"):
            clashes += self._overlapping_memberships(record, {}, values)
        if clashes:
            raise EditError(
                409,
                "would_clash",
                "Restoring this record would clash with a live one; correct that first.",
                {"fields": dict(clashes)},
            )
        source = (
            self.source(record.state, request.source)
            if request.source
            else self.editorial_source(record, shown[WITHDRAWN])
        )
        self.ledger.correct(
            record.entity_id,
            record.state,
            WITHDRAWN,
            False,
            max(_today(), shown[WITHDRAWN].valid_from),
            source,
            self._locator(request),
            request.reason,
        )
        self.after_change(record)
        return {"id": record.public_id, "withdrawn": False, "changed": True}

    def referring(self, record: Record) -> list[dict[str, str]]:
        """Live records whose value shown for some field is this record's public ID."""
        self.ledger.cursor.execute(
            "WITH named AS (SELECT DISTINCT entity_id, field_key FROM claim "
            "WHERE value = to_jsonb(%s::text)), "
            "shown AS (SELECT DISTINCT ON (c.entity_id, c.field_key) c.entity_id, c.field_key, "
            "c.value FROM claim c JOIN named n USING (entity_id, field_key) "
            "ORDER BY c.entity_id, c.field_key, c.valid_from DESC, c.chain_seq DESC) "
            "SELECT e.id, e.public_id, e.entity_type_code, s.field_key FROM shown s "
            "JOIN entity e ON e.id = s.entity_id WHERE s.value = to_jsonb(%s::text) "
            "ORDER BY e.public_id",
            (record.public_id, record.public_id),
        )
        found = self.ledger.cursor.fetchall()
        hidden = self.withdrawn_among([UUID(str(row[0])) for row in found])
        return [
            {"id": public_id, "kind": kind, "field": key}
            for eid, public_id, kind, key in found
            if UUID(str(eid)) not in hidden
        ]

    def children(self, record: Record) -> list[tuple[UUID, str, str, str]]:
        """Live records attached to this one through an identity column."""
        out: list[tuple[UUID, str, str, str]] = []
        for dependent in record.kind.dependents:
            self.ledger.cursor.execute(
                "SELECT e.id, e.public_id, e.entity_type_code, e.state_code FROM entity e "  # noqa: S608 - SQL from the registry, not from a request
                f"WHERE e.id IN ({dependent.query}) ORDER BY e.public_id",
                (record.entity_id,),
            )
            out += [(UUID(str(a)), b, c, d) for a, b, c, d in self.ledger.cursor.fetchall()]
        hidden = self.withdrawn_among([c[0] for c in out])
        return [c for c in out if c[0] not in hidden]

    def blockers(self, record: Record) -> list[dict[str, str]]:
        """Live records that depend on this one and are not its own children."""
        found: list[tuple[UUID, str, str]] = []
        for blocker in record.kind.blockers:
            self.ledger.cursor.execute(
                "SELECT e.id, e.public_id, e.entity_type_code FROM entity e "  # noqa: S608 - SQL from the registry
                f"WHERE e.id IN ({blocker.query}) ORDER BY e.public_id",
                (record.entity_id,),
            )
            found += [(UUID(str(a)), b, c) for a, b, c in self.ledger.cursor.fetchall()]
        hidden = self.withdrawn_among([f[0] for f in found])
        out = [{"id": b, "kind": c} for a, b, c in found if a not in hidden]
        for query, label in record.kind.row_blockers:
            self.ledger.cursor.execute(query, (record.entity_id,))
            out += [{"id": str(row[0]), "kind": label} for row in self.ledger.cursor.fetchall()]
        return out

    def parents(self, record: Record) -> list[UUID]:
        if not record.kind.parents_query:
            return []
        self.ledger.cursor.execute(record.kind.parents_query, (record.entity_id,))
        return [UUID(str(row[0])) for row in self.ledger.cursor.fetchall()]

    def withdrawn_parents(self, record: Record) -> list[str]:
        if not record.kind.parents_query:
            return []
        self.ledger.cursor.execute(
            "SELECT e.id, e.public_id FROM entity e "  # noqa: S608 - SQL from the registry
            f"WHERE e.id IN ({record.kind.parents_query})",
            (record.entity_id,),
        )
        rows = self.ledger.cursor.fetchall()
        hidden = self.withdrawn_among([UUID(str(row[0])) for row in rows])
        return [public_id for eid, public_id in rows if UUID(str(eid)) in hidden]

    # ------------------------------------------------------------ after a change

    def after_change(self, record: Record) -> None:
        """Rebuild the projection row and queue the record's pages for a refresh."""
        touched = [record.entity_id]
        if record.kind.refresh_parents:
            touched += self.parents(record)
        stamp = timezone.now().isoformat()
        for entity_id in touched:
            self.projector.rebuild(entity_id)
            self.ledger.cursor.execute(
                "INSERT INTO publish_outbox (event_key, entity_id, action_code) "
                "VALUES (%s, %s, 'refresh') ON CONFLICT DO NOTHING",
                (f"staff:{stamp}", entity_id),
            )


def _overlap(a: tuple[date | None, date | None], b: tuple[date | None, date | None]) -> bool:
    """Two date spans share a day beyond a handover (no start: always; no end: still on)."""
    low = max(a[0] or date.min, b[0] or date.min)
    high = min(a[1] or date.max, b[1] or date.max)
    return low < high


def _same(before: Shown | None, new: Any, explicit: SourceRow | None) -> bool:
    """Nothing to write: the value shown already is this one, from this source (or the
    request names no source)."""
    if before is None or before.value != new or new is None:
        return False
    return explicit is None or explicit.id == before.source_id


def _json(value: Any) -> Any:
    """jsonb as Python (Django's cursor may return it as text)."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value
