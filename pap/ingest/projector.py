"""Rebuild a record's published projection row (`*_current`) from its claims.

The claims ledger is the record; a projection row is a copy of the value shown for each field,
kept so pages can be read with one query. Every writer (the loaders and the staff edit API)
rebuilds the row through here, so the page shows exactly what the claims say: the claim shown
for a field is the one with the latest valid_from, then the latest in ledger order (the same
order as pap/api/common/facts.py).

The public API reads these rows as they are, so a value reaches a row only when it may be
published: its claim and its source record are both publishable (rule 10, public_claims). When
the claim shown cites a link-only source, the row shows the latest claim that may be published,
or nothing. The ledger keeps every claim and staff still see them all. The loaders look names up
in these rows, so a load works on full rows inside its transaction (open_rows, close_rows).

A withdrawn record (its `withdrawn` claim says true) has no projection row: the row is a copy,
and the ledger keeps every claim. Restoring the record rebuilds the row.

A few columns are not backed by any claim (an office term's House term, set by the loader from
the sheet's House terms tab). A rebuild keeps them from the row it replaces; a withdrawal saves
them in its claim's locator (`kept`), so a restore can put them back.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any
from uuid import UUID

from django.utils import timezone
from psycopg import sql

from pap.ingest import text
from pap.ingest.constants import FUND_STAGE_FIELDS as FUND_FIGURES
from pap.ingest.ledger import Ledger
from pap.shared import constants as shared
from pap.util import names

WITHDRAWN = shared.WITHDRAWN


@dataclass(frozen=True)
class Shown:
    """The claim shown for one field of a record."""

    claim_id: UUID
    field_key: str
    value: Any
    valid_from: date
    chain_seq: int
    source_id: UUID
    hash12: str | None
    source_kind: str
    publishable: bool

    @property
    def ref(self) -> dict[str, Any]:
        """The citation kept in the projection's fact_refs."""
        return {"claim": str(self.claim_id), "source": self.hash12}


def shown_claims(
    ledger: Ledger, entity_id: UUID, state_code: str, only_publishable: bool = False
) -> dict[str, Shown]:
    """The claim shown for every field of one record, whether or not it may be published
    (what staff see); with only_publishable, the latest claim that may be."""
    ledger.cursor.execute(
        "SELECT DISTINCT ON (c.field_key) c.id, c.field_key, c.value, c.valid_from, "
        "c.chain_seq, c.source_record_id, s.hash12, c.source_kind_code, "
        "c.publishable AND coalesce(r.publishable, false) "
        "FROM claim c LEFT JOIN source_current s ON s.entity_id = c.source_record_id "
        "LEFT JOIN source_record r ON r.id = c.source_record_id "
        "WHERE c.state_code = %s AND c.entity_id = %s "
        "AND (NOT %s OR (c.publishable AND coalesce(r.publishable, false))) "
        "ORDER BY c.field_key, c.valid_from DESC, c.chain_seq DESC",
        (state_code, entity_id, only_publishable),
    )
    out: dict[str, Shown] = {}
    for row in ledger.cursor.fetchall():
        value = json.loads(row[2]) if isinstance(row[2], str) else row[2]  # jsonb as text
        out[row[1]] = Shown(
            UUID(str(row[0])),
            row[1],
            value,
            row[3],
            int(row[4]),
            UUID(str(row[5])),
            row[6],
            row[7],
            bool(row[8]),
        )
    return out


def public_claims(
    ledger: Ledger, entity_id: UUID, state_code: str, shown: dict[str, Shown] | None = None
) -> dict[str, Shown]:
    """The claims a public row may show. A field whose claim shown cites a link-only source
    falls back to its latest publishable claim (as published_facts does). With none, the field
    stays in the answer with no value: a missing field would make a builder keep the value the
    row has, which is the hidden one. A cleared value (null) says nothing, so it always holds."""
    if shown is None:
        shown = shown_claims(ledger, entity_id, state_code)
    if all(s.publishable or s.value is None for s in shown.values()):
        return shown
    allowed = shown_claims(ledger, entity_id, state_code, only_publishable=True)
    return {
        key: s if s.publishable or s.value is None else allowed.get(key) or replace(s, value=None)
        for key, s in shown.items()
    }


def open_rows(ledger: Ledger) -> None:
    """Rebuild in full every row that hides a link-only value, and build full rows from now
    on. For a load, which finds seats, parties and people by the names in these rows: with a
    name hidden it would skip a row, or add a person twice. Call close_rows before the
    transaction commits; until then no other connection sees the full rows."""
    ledger.act_as("importer")
    ledger.full_rows = True
    _rebuild_hidden(ledger)


def close_rows(ledger: Ledger) -> None:
    """Hide the link-only values again (the end of open_rows)."""
    ledger.full_rows = False
    _rebuild_hidden(ledger)


def _rebuild_hidden(ledger: Ledger) -> None:
    """Rebuild every record whose claim shown for some field may not be published, and the
    person or place that shows it."""
    ledger.cursor.execute(
        "WITH shown AS ("
        " SELECT DISTINCT ON (state_code, entity_id, field_key) entity_id, value, publishable,"
        " source_record_id FROM claim"
        " ORDER BY state_code, entity_id, field_key, valid_from DESC, chain_seq DESC"
        "), hidden AS ("
        " SELECT DISTINCT s.entity_id FROM shown s"
        " JOIN source_record r ON r.id = s.source_record_id"
        " WHERE NOT (s.publishable AND r.publishable) AND s.value <> 'null'::jsonb"
        ") SELECT entity_id FROM hidden "
        "UNION SELECT l.person_id FROM person_link l JOIN hidden h ON h.entity_id = l.id "
        "UNION SELECT b.place_id FROM boundary b JOIN hidden h ON h.entity_id = b.id"
    )
    projector = Projector(ledger)
    for row in ledger.cursor.fetchall():
        projector.rebuild(UUID(str(row[0])))


def is_withdrawn(claims: dict[str, Shown]) -> bool:
    found = claims.get(WITHDRAWN)
    return bool(found and found.value is True)


def text_map(claims: dict[str, Shown], key: str) -> tuple[dict[str, str], dict[str, Any]]:
    """A language map from its per-language fields (`key.en`, `key.ml`), with their refs
    stored as key_en / key_ml (the shape the loaders write). A cleared value (null) is left
    out."""
    values: dict[str, str] = {}
    refs: dict[str, Any] = {}
    for field_key, shown in claims.items():
        prefix, _, lang = field_key.partition(".")
        if prefix == key and lang and shown.value not in (None, ""):
            values[lang] = shown.value
            refs[f"{key}_{lang}"] = shown.ref
    return values, refs


def value(claims: dict[str, Shown], key: str) -> Any:
    found = claims.get(key)
    return found.value if found else None


def ref(claims: dict[str, Shown], key: str) -> dict[str, Any] | None:
    found = claims.get(key)
    return found.ref if found and found.value is not None else None


Builder = Callable[["Projector", UUID, str, str, dict[str, Shown], dict[str, Any]], None]


@dataclass(frozen=True)
class Target:
    """Where a kind's projection row lives and how it is built. `kept` are the columns no
    claim backs: a rebuild keeps them from the row it replaces."""

    table: str
    build: Builder
    kept: tuple[str, ...] = ()


class Projector:
    """Rebuild projection rows inside the caller's transaction."""

    def __init__(self, ledger: Ledger) -> None:
        self.ledger = ledger

    def rebuild(self, entity_id: UUID) -> None:
        """Rebuild the projection row of any record (a no-op for kinds without one)."""
        row = self.ledger.fetch_required(
            "SELECT public_id, entity_type_code, state_code FROM entity WHERE id = %s",
            (entity_id,),
        )
        public_id, kind, state = row
        target = BUILDERS.get(kind)
        if target is None:
            return
        claims = shown_claims(self.ledger, entity_id, state)
        if is_withdrawn(claims) or (kind == "person" and self.merged_into(entity_id)):
            # A merged person has no page of their own: their ID redirects to the person kept.
            self.remove(target.table, entity_id, state)
            return
        # A source's own row is not a published fact: /records hides a link-only source, and
        # staff need its title.
        if kind != "source_record" and not self.ledger.full_rows:
            known = bool(claims)
            claims = public_claims(self.ledger, entity_id, state, claims)
            if known and not target.kept and not any(s.publishable for s in claims.values()):
                # Only link-only sources know this record (a promise, a fund statement). Its
                # row is made of claims alone, so it comes back when a source is cleared. A
                # row with unclaimed columns stays, with its claimed values empty.
                self.remove(target.table, entity_id, state)
                return
        kept = self.current_kept(target, entity_id, state)
        if kept is None:
            kept = self.saved_kept(target, entity_id, state)
        target.build(self, entity_id, public_id, state, claims, kept)

    def rebuild_citing(self, source_id: UUID) -> int:
        """Rebuild every record with a claim that cites this source, and the people and places
        whose row shows a link or boundary that cites it. Run when the source's publishable
        flag changes. Returns how many records were looked at."""
        self.ledger.cursor.execute(
            "SELECT entity_id FROM claim WHERE source_record_id = %s "
            "UNION SELECT l.person_id FROM person_link l JOIN claim c ON c.entity_id = l.id "
            "WHERE c.source_record_id = %s "
            "UNION SELECT b.place_id FROM boundary b JOIN claim c ON c.entity_id = b.id "
            "WHERE c.source_record_id = %s",
            (source_id, source_id, source_id),
        )
        found = [UUID(str(row[0])) for row in self.ledger.cursor.fetchall()]
        for entity_id in found:
            self.rebuild(entity_id)
        return len(found)

    def merged_into(self, person_id: UUID) -> UUID | None:
        """The person a merged person now redirects to (person_redirect, from merge_log)."""
        found = self.ledger.fetchone(
            "SELECT target_person_id FROM person_redirect WHERE retired_person_id = %s",
            (person_id,),
        )
        return UUID(str(found[0])) if found else None

    def kept_for_withdrawal(self, entity_id: UUID) -> dict[str, Any]:
        """The row's unclaimed columns, as JSON, for the withdrawal claim to save."""
        row = self.ledger.fetch_required(
            "SELECT entity_type_code, state_code FROM entity WHERE id = %s", (entity_id,)
        )
        target = BUILDERS.get(row[0])
        if target is None or not target.kept:
            return {}
        kept = self.current_kept(target, entity_id, row[1]) or {}
        return {k: _jsonable(v) for k, v in kept.items() if v is not None}

    def current_kept(self, target: Target, entity_id: UUID, state: str) -> dict[str, Any] | None:
        """The unclaimed columns of the row there now (None when there is no row)."""
        if not target.kept:
            return {}
        found = self.ledger.fetchone(
            self.ledger._sql(
                sql.SQL("SELECT {c} FROM {t} WHERE entity_id = %s AND state_code = %s").format(
                    c=sql.SQL(", ").join(map(sql.Identifier, target.kept)),
                    t=sql.Identifier(target.table),
                )
            ),
            (entity_id, state),
        )
        return dict(zip(target.kept, found, strict=True)) if found else None

    def saved_kept(self, target: Target, entity_id: UUID, state: str) -> dict[str, Any]:
        """The unclaimed columns the last withdrawal saved (a restored record has no row)."""
        if not target.kept:
            return {}
        found = self.ledger.fetchone(
            "SELECT source_locator -> 'kept' FROM claim WHERE state_code = %s "
            "AND entity_id = %s AND field_key = %s AND source_locator ? 'kept' "
            "ORDER BY chain_seq DESC LIMIT 1",
            (state, entity_id, WITHDRAWN),
        )
        saved = found[0] if found else None
        if isinstance(saved, str):
            saved = json.loads(saved)
        if not isinstance(saved, dict):
            return {}
        return {k: saved.get(k) for k in target.kept}

    def remove(self, table: str, entity_id: UUID, state: str) -> None:
        self.ledger.cursor.execute(
            self.ledger._sql(
                sql.SQL("DELETE FROM {t} WHERE entity_id = %s AND state_code = %s").format(
                    t=sql.Identifier(table)
                )
            ),
            (entity_id, state),
        )

    def write(
        self,
        table: str,
        entity_id: UUID,
        public_id: str,
        state: str,
        columns: dict[str, Any],
        refs: dict[str, Any],
    ) -> None:
        """Write the row with exactly these citations (earlier ones are replaced, not merged:
        a cleared field must lose its citation)."""
        self.ledger.upsert_current(
            table, entity_id, public_id, state, columns, refs, merge_refs=False
        )

    # ------------------------------------------------------------ builders

    def person(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """person_current: name, gender, slug, search key and the live profile links."""
        name, refs = text_map(claims, "name")
        gender = value(claims, "gender_code")
        if gender is not None:
            refs["gender_code"] = ref(claims, "gender_code")
        self.ledger.cursor.execute(
            "SELECT l.id, l.state_code FROM person_link l WHERE l.person_id = %s "
            "ORDER BY l.link_kind_code, l.link_key",
            (entity_id,),
        )
        links = []
        for link_id, link_state in self.ledger.cursor.fetchall():
            link = shown_claims(self.ledger, UUID(str(link_id)), link_state)
            if not self.ledger.full_rows:
                link = public_claims(self.ledger, UUID(str(link_id)), link_state, link)
            url = value(link, "url")
            if url and not is_withdrawn(link):
                kind = value(link, "link_kind_code")
                if kind is None:
                    kind = self.ledger.fetch_required(
                        "SELECT link_kind_code FROM person_link WHERE id = %s", (link_id,)
                    )[0]
                links.append({"kind": kind, "url": url})
        self.write(
            "person_current",
            entity_id,
            public_id,
            state,
            {
                "name": name,
                "slug": text.slug_of(name.get("en"), public_id),
                "search_key": names.search_key(name.get("en")),
                "gender_code": gender,
                "links": json.dumps(links) if links else None,
                "photo_file": self._portrait(entity_id, kept.get("photo_file")),
            },
            refs,
        )

    def _portrait(self, person_id: UUID, kept: Any) -> Any:
        """The media file of the person's newest live portrait. A person with no portrait
        record keeps the file the row has (written before portraits were records)."""
        self.ledger.cursor.execute(
            "SELECT i.id, i.state_code, s.archive_key FROM entity_image i "
            "JOIN source_record s ON s.id = i.source_record_id AND s.state_code = i.state_code "
            "WHERE i.subject_id = %s AND i.image_role_code = 'portrait' "
            "ORDER BY i.created_at DESC, i.id DESC",
            (person_id,),
        )
        found = self.ledger.cursor.fetchall()
        if not found:
            return kept
        for image_id, image_state, archive_key in found:
            if not is_withdrawn(shown_claims(self.ledger, UUID(str(image_id)), image_state)):
                return archive_key
        return None

    def _boundary(self, place_id: UUID, kept: Any) -> Any:
        """The place's newest live boundary whose shape cites a publishable source. A place
        with no boundary record keeps what the row has."""
        self.ledger.cursor.execute(
            "SELECT id, state_code FROM boundary WHERE place_id = %s "
            "ORDER BY created_at DESC, id DESC",
            (place_id,),
        )
        found = self.ledger.cursor.fetchall()
        if not found:
            return kept
        for boundary_id, boundary_state in found:
            claims = shown_claims(self.ledger, UUID(str(boundary_id)), boundary_state)
            shape = claims.get("geometry_sha256")
            if shape is not None and shape.publishable and not is_withdrawn(claims):
                return UUID(str(boundary_id))
        return None

    def office_term(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """office_term_current: holder and post from the identity row, the place from the
        post, everything else from the claims shown. The House term (legislature_term_id) is
        not a claim: the loader sets it and a rebuild keeps it. So is the party of a minister's
        term from the MP and MLA workbook, which has no party claim: kept until one is made."""
        post_id, person_id, place_id = self.ledger.fetch_required(
            "SELECT t.post_id, t.person_id, p.place_id FROM office_term t "
            "JOIN post p ON p.id = t.post_id WHERE t.id = %s",
            (entity_id,),
        )
        # A term of a merged person shows the person kept (the identity row keeps the old ID).
        person_id = self.merged_into(UUID(str(person_id))) or person_id
        party = value(claims, "party_id")
        party_id = None if "party_id" in claims else kept.get("party_id")
        if party and party != shared.INDEPENDENT:
            found = self.ledger.fetchone("SELECT id FROM entity WHERE public_id = %s", (party,))
            party_id = found[0] if found else None
        portfolio = value(claims, "portfolio.en")
        refs = {
            "person": ref(claims, "person_id"),
            "party": ref(claims, "party_id"),
            "start_on": ref(claims, "start_on"),
            "end_on": ref(claims, "end_on"),
            "end_kind": ref(claims, "end_kind_code"),
            "portfolio": ref(claims, "portfolio.en"),
        }
        self.write(
            "office_term_current",
            entity_id,
            public_id,
            state,
            {
                "post_id": post_id,
                "person_id": person_id,
                "place_id": place_id,
                "party_id": party_id,
                "start_on": as_date(value(claims, "start_on")),
                "end_on": as_date(value(claims, "end_on")),
                "start_kind_code": value(claims, "start_kind_code"),
                "end_kind_code": value(claims, "end_kind_code"),
                "portfolio": {"en": portfolio} if portfolio else None,
                "legislature_term_id": kept.get("legislature_term_id"),
            },
            {k: v for k, v in refs.items() if v is not None},
        )

    def election(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """election_current: authority and type from the identity row; name and dates from
        the claims. The MP and MLA workbook writes an election's name and counting date with
        no claim behind them: a field never claimed keeps the value the row has."""
        authority, type_code = self.ledger.fetch_required(
            "SELECT authority_code, election_type_code FROM election WHERE id = %s",
            (entity_id,),
        )
        name, refs = text_map(claims, "name")
        if not any(key.startswith("name.") for key in claims):
            name = _json_map(kept.get("name"))
        if "poll_on" in claims:
            poll = as_date(value(claims, "poll_on"))
            poll_from, poll_to = poll, poll
        else:
            poll_from, poll_to = as_date(kept.get("poll_from")), as_date(kept.get("poll_to"))
        if "count_on" in claims:
            count_on = as_date(value(claims, "count_on"))
        else:
            count_on = as_date(kept.get("count_on"))
        year = poll_from.year if poll_from else kept.get("election_year")
        refs = {"name": refs.get("name_en"), "count_on": ref(claims, "count_on")} | {
            k: v for k, v in refs.items() if k != "name_en"
        }
        if "poll_on" in claims:
            refs["poll_on"] = ref(claims, "poll_on")
        self.write(
            "election_current",
            entity_id,
            public_id,
            state,
            {
                "name": name or None,
                "authority_code": authority,
                "election_type_code": type_code,
                "election_year": year,
                "poll_from": poll_from,
                "poll_to": poll_to,
                "count_on": count_on,
            },
            {k: v for k, v in refs.items() if v is not None},
        )

    def party(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """party_current, for parties and fronts alike: names, colour, recognition and symbol
        from the claims. A party known only by its abbreviation is named by it (as the loaders
        write it), and the slug follows the short name. The symbol image is not a claim."""
        short, short_refs = text_map(claims, "short_name")
        name, name_refs = text_map(claims, "name")
        if not name and short.get("en"):
            name = {"en": short["en"]}
        refs: dict[str, Any] = {
            "name": name_refs.pop("name_en", None) or short_refs.get("short_name_en"),
            "short_name": short_refs.pop("short_name_en", None),
            **name_refs,
            **short_refs,
        }
        symbol, symbol_refs = text_map(claims, "symbol")
        refs |= symbol_refs
        for key in ("colour_hex", "recognition_code"):
            refs[key] = ref(claims, key)
        self.write(
            "party_current",
            entity_id,
            public_id,
            state,
            {
                "name": name or None,
                "short_name": short or None,
                "slug": text.slug_of(short.get("en") or name.get("en"), public_id),
                "colour_hex": value(claims, "colour_hex"),
                "recognition_code": value(claims, "recognition_code"),
                "symbol": symbol or None,
                "symbol_image_id": kept.get("symbol_image_id"),
            },
            {k: v for k, v in refs.items() if v is not None},
        )

    def place(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """place_current for seats, local bodies, wards and districts. Most columns come from
        the place's ID (type, ECI number, LGD code, ward number, delimitation year, body) and
        are kept as the row has them; the claims give the name, reservation, parent seat,
        districts and dates. The MP and MLA workbook writes some of those with no claim (a
        seat's parent, a ward with no name): a field never claimed keeps the row's value.
        A place with no row to start from is left alone (the loaders write it first), except
        a state: it comes from bootstrap.sql and no sheet row describes it, so a name claim is
        enough to give it a page."""
        if not kept.get("place_type_code"):
            if not (_STATE_ID.fullmatch(public_id) and "name.en" in claims):
                return
            kept = {**kept, "place_type_code": "state"}
        row = {column: kept.get(column) for column in PLACE_COLUMNS}
        row["name"] = _json_map(row["name"]) or None
        for column in ("effective_from", "effective_to"):
            row[column] = as_date(row[column])
        row["district_ids"] = [UUID(str(i)) for i in row["district_ids"] or []] or None
        refs: dict[str, Any] = {}
        name, name_refs = text_map(claims, "name")
        if any(key.startswith("name.") for key in claims):
            row["name"] = name or None
            refs["name"] = name_refs.pop("name_en", None)
            refs |= name_refs
        if "reservation_code" in claims:
            row["reservation_code"] = value(claims, "reservation_code")
        for column in ("effective_from", "effective_to"):
            if column in claims:
                row[column] = as_date(value(claims, column))
        if "parent_pc_id" in claims:
            parent = value(claims, "parent_pc_id")
            row["parent_pc_id"] = self._entity_of(parent) if parent else None
        if "district_ids" in claims:
            found = [self._entity_of(d) for d in value(claims, "district_ids") or []]
            row["district_ids"] = [d for d in found if d is not None] or None
        if row.get("place_type_code") == shared.PLACE_LOCAL_BODY:
            linked = self._body_districts(entity_id)
            if linked is not None:
                row["district_ids"] = linked or None
        for key in (
            "reservation_code",
            "lgd_code",
            "ward_number",
            "parent_pc_id",
            "district_ids",
            "effective_from",
            "effective_to",
        ):
            refs[key] = ref(claims, key)
        row["boundary_id"] = self._boundary(entity_id, row["boundary_id"])
        row["slug"] = _place_slug(row)
        self.write(
            "place_current",
            entity_id,
            public_id,
            state,
            row,
            {k: v for k, v in refs.items() if v is not None},
        )

    def promise(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """promise_current: the manifesto from the identity row, everything else from the
        claims. The status is not stored: it is worked out from the evidence when asked."""
        manifesto_id, original = self.ledger.fetch_required(
            "SELECT p.manifesto_id, m.manifesto_key FROM promise p "
            "JOIN manifesto m ON m.id = p.manifesto_id WHERE p.id = %s",
            (entity_id,),
        )
        texts, text_refs = text_map(claims, "promise_text")
        department = value(claims, "department_id")
        refs = {
            "promise_text": text_refs.get(f"promise_text_{original}")
            or text_refs.get("promise_text_en"),
            **text_refs,
            "topic_code": ref(claims, "topic_code"),
            "department_id": ref(claims, "department_id"),
            "target_quantity": ref(claims, "target_quantity"),
            "target_unit_code": ref(claims, "target_unit_code"),
            "due_on": ref(claims, "due_on"),
        }
        self.write(
            "promise_current",
            entity_id,
            public_id,
            state,
            {
                "manifesto_id": manifesto_id,
                "promise_text": texts or None,
                "topic_code": value(claims, "topic_code"),
                "department_id": self._entity_of(department) if department else None,
                "target_quantity": value(claims, "target_quantity"),
                "target_unit_code": value(claims, "target_unit_code"),
                "due_on": as_date(value(claims, "due_on")),
            },
            {k: v for k, v in refs.items() if v is not None},
        )

    def work(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """work_current: the claims give the title, fund, year, order number, office,
        location, multi-seat flag, dates and the proposer (a person public ID, set when a
        document names who recommended the work); a column never claimed (a department)
        keeps the row's value. Status and money are not
        stored: they are worked out from the money events when asked."""
        row = {column: kept.get(column) for column in WORK_COLUMNS}
        for column in ("title", "implementing_office_name", "location_description"):
            row[column] = _json_map(row[column]) or None
        for column in ("planned_start_on", "due_on"):
            row[column] = as_date(row[column])
        refs: dict[str, Any] = {}
        for column in ("title", "implementing_office_name", "location_description"):
            if any(key.startswith(f"{column}.") for key in claims):
                texts, text_refs = text_map(claims, column)
                row[column] = texts or None
                refs |= text_refs
        refs["title"] = refs.get("title_en")
        if "scheme_id" in claims:
            scheme = value(claims, "scheme_id")
            row["scheme_id"] = self._entity_of(scheme) if scheme else None
        refs["scheme"] = ref(claims, "scheme_id")
        if "proposed_by_person_id" in claims:
            proposer = value(claims, "proposed_by_person_id")
            row["proposed_by_person_id"] = self._entity_of(proposer) if proposer else None
            refs["proposed_by"] = ref(claims, "proposed_by_person_id")
        if "sanction_financial_year_start" in claims:
            year = value(claims, "sanction_financial_year_start")
            row["sanction_financial_year_start"] = int(year) if year is not None else None
        for column in ("is_multi_seat", "project_reference", "category_code"):
            if column in claims:
                row[column] = value(claims, column)
        for column in ("planned_start_on", "due_on"):
            if column in claims:
                row[column] = as_date(value(claims, column))
        for key in (
            "sanction_financial_year_start",
            "is_multi_seat",
            "project_reference",
            "category_code",
            "planned_start_on",
            "due_on",
        ):
            refs[key] = ref(claims, key)
        self.write(
            "work_current",
            entity_id,
            public_id,
            state,
            row,
            {k: v for k, v in refs.items() if v is not None},
        )

    def affidavit(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """affidavit_current: the candidacy from the identity row; the filing date, age,
        occupation, name and declared case counts from the claims. The affidavit document
        and the parents' names (written by the loader, never shown) are kept; an affidavit
        added by an editor cites the document its filing date came from."""
        candidacy_id = self.ledger.fetch_required(
            "SELECT candidacy_id FROM affidavit WHERE id = %s", (entity_id,)
        )[0]
        source_id = kept.get("source_record_id")
        if source_id is None and "filed_on" in claims and claims["filed_on"].publishable:
            source_id = claims["filed_on"].source_id
        occupation, occupation_refs = text_map(claims, "occupation")
        columns = (
            "filed_on",
            "age_at_filing",
            "name_in_affidavit",
            "declared_case_count",
            "declared_conviction_count",
        )
        row: dict[str, Any] = {column: value(claims, column) for column in columns}
        row["filed_on"] = as_date(row["filed_on"])
        self.write(
            "affidavit_current",
            entity_id,
            public_id,
            state,
            {
                "candidacy_id": candidacy_id,
                "source_record_id": source_id,
                "father_name": _json_map(kept.get("father_name")) or None,
                "mother_name": _json_map(kept.get("mother_name")) or None,
                **row,
                "occupation": occupation or None,
            },
            {
                k: v
                for k, v in {
                    **{column: ref(claims, column) for column in columns},
                    **occupation_refs,
                    "highest_education_code": ref(claims, "highest_education_code"),
                }.items()
                if v is not None
            },
        )

    def fund_scheme(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """fund_scheme_current: the code from the identity row (it is in the ID); names,
        group, level and administering body from the claims; the rules document is kept."""
        code = self.ledger.fetch_required(
            "SELECT scheme_code FROM fund_scheme WHERE id = %s", (entity_id,)
        )[0]
        name, name_refs = text_map(claims, "name")
        short, short_refs = text_map(claims, "short_name")
        body = value(claims, "administering_org_id")
        refs = {
            "name": name_refs.pop("name_en", None),
            **name_refs,
            "short_name": short_refs.pop("short_name_en", None),
            **short_refs,
            "fund_group_code": ref(claims, "fund_group_code"),
            "government_level_code": ref(claims, "government_level_code"),
            "administering_org_id": ref(claims, "administering_org_id"),
        }
        self.write(
            "fund_scheme_current",
            entity_id,
            public_id,
            state,
            {
                "scheme_code": code,
                "name": name or None,
                "short_name": short or None,
                "fund_group_code": value(claims, "fund_group_code"),
                "government_level_code": value(claims, "government_level_code"),
                "administering_org_id": self._entity_of(body) if body else None,
                "rules_source_id": kept.get("rules_source_id"),
            },
            {k: v for k, v in refs.items() if v is not None},
        )

    def organisation(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """organisation_current: names, kind, parent and level from the claims; the kind
        falls back to the identity row (the loaders write both). The slug follows the name
        (the ID resolves the page, so an old link still works)."""
        kind = (
            value(claims, "org_kind_code")
            or self.ledger.fetch_required(
                "SELECT org_kind_code FROM organisation WHERE id = %s", (entity_id,)
            )[0]
        )
        name, name_refs = text_map(claims, "name")
        short, short_refs = text_map(claims, "short_name")
        parent = value(claims, "parent_org_id")
        refs = {
            "name": name_refs.pop("name_en", None),
            **name_refs,
            "short_name": short_refs.pop("short_name_en", None),
            **short_refs,
            "org_kind_code": ref(claims, "org_kind_code"),
            "parent_org_id": ref(claims, "parent_org_id"),
            "government_level_code": ref(claims, "government_level_code"),
        }
        self.write(
            "organisation_current",
            entity_id,
            public_id,
            state,
            {
                "org_kind_code": kind,
                "name": name or None,
                "short_name": short or None,
                "parent_org_id": self._entity_of(parent) if parent else None,
                "government_level_code": value(claims, "government_level_code"),
                "slug": text.slug_of(name["en"], public_id) if name.get("en") else kept.get("slug"),
            },
            {k: v for k, v in refs.items() if v is not None},
        )

    def fund_position(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """fund_position_current: which fund, recipient, year and statement from the identity
        row; the statement's own figures from the claims (never a total we work out)."""
        identity = self.ledger.fetch_required(
            "SELECT scheme_id, recipient_id, financial_year_start, statement_as_of, "
            "statement_key FROM fund_position WHERE id = %s",
            (entity_id,),
        )
        figures = ("currency_code", *FUND_FIGURES)
        self.write(
            "fund_position_current",
            entity_id,
            public_id,
            state,
            {
                "scheme_id": identity[0],
                "recipient_id": identity[1],
                "financial_year_start": identity[2],
                "statement_as_of": identity[3],
                "statement_key": identity[4],
                **{f: value(claims, f) for f in figures},
            },
            {f: r for f in figures if (r := ref(claims, f)) is not None},
        )

    def loan(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """loan_current: the borrower from the identity row, everything else from the
        claims (an end date only an editor gives)."""
        borrower = self.ledger.fetch_required(
            "SELECT borrower_local_body_id FROM loan WHERE id = %s", (entity_id,)
        )[0]
        lender, lender_refs = text_map(claims, "lender_name")
        purpose, purpose_refs = text_map(claims, "purpose")
        org = value(claims, "lender_org_id")
        plain = (
            "agreement_reference",
            "currency_code",
            "sanctioned_paise",
            "borrowed_paise",
            "outstanding_paise",
            "interest_rate_pct",
            "last_repayment_year",
        )
        dates = ("balance_as_of", "start_on", "end_on")
        self.write(
            "loan_current",
            entity_id,
            public_id,
            state,
            {
                "borrower_local_body_id": borrower,
                "lender_name": lender or None,
                "lender_org_id": self._entity_of(org) if org else None,
                "purpose": purpose or None,
                **{f: value(claims, f) for f in plain},
                **{f: as_date(value(claims, f)) for f in dates},
            },
            {
                k: v
                for k, v in {
                    **{f: ref(claims, f) for f in (*plain, *dates, "lender_org_id")},
                    **lender_refs,
                    **purpose_refs,
                }.items()
                if v is not None
            },
        )

    def source(
        self,
        entity_id: UUID,
        public_id: str,
        state: str,
        claims: dict[str, Shown],
        kept: dict[str, Any],
    ) -> None:
        """source_current: the stored file's facts (hash, size, type, link) as the row has
        them, never changed; an editor's corrections to its title, issuer, reference, date,
        type and page count from the claims. A source with no row is left to the loaders."""
        if not kept.get("hash12"):
            return
        row = {column: kept.get(column) for column in SOURCE_COLUMNS}
        refs: dict[str, Any] = {}
        for column in ("title", "issuer_name"):
            row[column] = _json_map(row[column]) or None
            if any(key.startswith(f"{column}.") for key in claims):
                texts, text_refs = text_map(claims, column)
                row[column] = texts or None
                refs |= text_refs
        for column in ("official_reference", "record_type_code", "page_count"):
            if column in claims:
                row[column] = value(claims, column)
                refs[column] = ref(claims, column)
        row["document_on"] = as_date(row["document_on"])
        if "document_on" in claims:
            row["document_on"] = as_date(value(claims, "document_on"))
            refs["document_on"] = ref(claims, "document_on")
        for column in ("collected_at", "last_unchanged_at"):
            stamp = row[column]
            if isinstance(stamp, str):  # saved in a withdrawal claim as text
                row[column] = datetime.fromisoformat(stamp)
        self.write(
            "source_current",
            entity_id,
            public_id,
            state,
            row,
            {k: v for k, v in refs.items() if v is not None},
        )

    def _body_districts(self, body_id: UUID) -> list[UUID] | None:
        """The districts a local body is in today, from its live district links (None when
        it has no link at all: the row keeps what the loader wrote). A link that ended
        (`to_on` today or earlier), has not started yet (`from_on` after today) or was
        withdrawn is left out (the same rule as pap/api/places/helpers.body_districts)."""
        self.ledger.cursor.execute(
            "SELECT id, district_id, state_code FROM local_body_district "
            "WHERE local_body_id = %s ORDER BY created_at",
            (body_id,),
        )
        links = self.ledger.cursor.fetchall()
        if not links:
            return None
        today = timezone.localdate()
        out: list[UUID] = []
        for link_id, district_id, state in links:
            claims = shown_claims(self.ledger, UUID(str(link_id)), state)
            started = as_date(value(claims, "from_on"))
            ended = as_date(value(claims, "to_on"))
            if (
                is_withdrawn(claims)
                or (ended is not None and ended <= today)
                or (started is not None and started > today)
            ):
                continue
            if UUID(str(district_id)) not in out:
                out.append(UUID(str(district_id)))
        return out

    def _entity_of(self, public_id: Any) -> UUID | None:
        found = self.ledger.fetchone("SELECT id FROM entity WHERE public_id = %s", (public_id,))
        return UUID(str(found[0])) if found else None


SOURCE_COLUMNS = (
    "hash12",
    "record_type_code",
    "title",
    "issuer_name",
    "official_reference",
    "document_on",
    "original_url",
    "page_count",
    "language_tags",
    "licence_code",
    "public_copy_key",
    "sha256_hex",
    "media_type",
    "size_bytes",
    "issuer_org_id",
    "attribution",
    "collected_at",
    "last_unchanged_at",
    "has_searchable_text",
    "is_archived",
)
WORK_COLUMNS = (
    "title",
    "category_code",
    "scheme_id",
    "department_id",
    "implementing_org_id",
    "implementing_office_name",
    "proposed_by_person_id",
    "planned_start_on",
    "due_on",
    "is_multi_seat",
    "project_reference",
    "location_description",
    "sanction_financial_year_start",
)


PLACE_COLUMNS = (
    "place_type_code",
    "name",
    "slug",
    "lgd_code",
    "eci_number",
    "seat_type_code",
    "local_body_type_code",
    "ward_number",
    "delimitation_year",
    "reservation_code",
    "local_body_id",
    "district_ids",
    "parent_pc_id",
    "boundary_id",
    "effective_from",
    "effective_to",
)
_PANCHAYAT = " Grama Panchayat"


_STATE_ID = re.compile(r"ocd-division/country:in/state:[a-z]{2}")


def _place_slug(row: dict[str, Any]) -> str | None:
    """A ward's slug is its number. Another place keeps its slug while it still fits the
    name (the MP and MLA workbook drops " Grama Panchayat", the template does not); a new
    name gives a new slug (the ID resolves the page, so an old link still works)."""
    slug = row.get("slug")
    if row.get("place_type_code") == "ward":
        return f"ward-{row['ward_number']}" if row.get("ward_number") else slug
    name = (row.get("name") or {}).get("en")
    if not name:
        return slug
    fits = {text.slugify(name), text.slugify(name.removesuffix(_PANCHAYAT))}
    return slug if slug in fits else text.slugify(name)


def _jsonable(raw: Any) -> Any:
    """A column value as JSON, for a withdrawal claim to save."""
    if isinstance(raw, list | tuple):
        return [_jsonable(item) for item in raw]
    if isinstance(raw, UUID):
        return str(raw)
    if isinstance(raw, date):
        return raw.isoformat()
    if isinstance(raw, str) and raw[:1] in "{[":
        return _json_map(raw)
    return raw


def _json_map(raw: Any) -> dict[str, Any]:
    """A jsonb map column (the cursor may hand it over as text)."""
    if isinstance(raw, str):
        raw = json.loads(raw)
    return raw if isinstance(raw, dict) else {}


def as_date(raw: Any) -> date | None:
    """A date claim (stored as YYYY-MM-DD text) as a date."""
    if raw is None or isinstance(raw, date):
        return raw
    return date.fromisoformat(str(raw))


BUILDERS: dict[str, Target] = {
    "person": Target("person_current", Projector.person, ("photo_file",)),
    "source_record": Target("source_current", Projector.source, SOURCE_COLUMNS),
    "office_term": Target(
        "office_term_current", Projector.office_term, ("legislature_term_id", "party_id")
    ),
    "party": Target("party_current", Projector.party, ("symbol_image_id",)),
    "front": Target("party_current", Projector.party, ("symbol_image_id",)),
    **{
        kind: Target("place_current", Projector.place, PLACE_COLUMNS)
        for kind in ("constituency", "local_body", "ward", "district", "state")
    },
    "promise": Target("promise_current", Projector.promise),
    "work": Target("work_current", Projector.work, WORK_COLUMNS),
    "fund_scheme": Target("fund_scheme_current", Projector.fund_scheme, ("rules_source_id",)),
    "fund_position": Target("fund_position_current", Projector.fund_position),
    "organisation": Target("organisation_current", Projector.organisation, ("slug",)),
    "loan": Target("loan_current", Projector.loan),
    "affidavit": Target(
        "affidavit_current",
        Projector.affidavit,
        ("source_record_id", "father_name", "mother_name"),
    ),
    "election": Target(
        "election_current",
        Projector.election,
        ("name", "poll_from", "poll_to", "count_on", "election_year"),
    ),
}
