"""Rebuild a record's published projection row (`*_current`) from its claims.

The claims ledger is the record; a projection row is a copy of the value shown for each field,
kept so pages can be read with one query. Every writer (the loaders and the staff edit API)
rebuilds the row through here, so the page shows exactly what the claims say: the claim shown
for a field is the one with the latest valid_from, then the latest in ledger order (the same
order as pap/api/common/facts.py).

A withdrawn record (its `withdrawn` claim says true) has no projection row: the row is a copy,
and the ledger keeps every claim. Restoring the record rebuilds the row.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from psycopg import sql

from pap.ingest import text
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


def shown_claims(ledger: Ledger, entity_id: UUID, state_code: str) -> dict[str, Shown]:
    """The claim shown for every field of one record."""
    ledger.cursor.execute(
        "SELECT DISTINCT ON (c.field_key) c.id, c.field_key, c.value, c.valid_from, "
        "c.chain_seq, c.source_record_id, s.hash12, c.source_kind_code, c.publishable "
        "FROM claim c LEFT JOIN source_current s ON s.entity_id = c.source_record_id "
        "WHERE c.state_code = %s AND c.entity_id = %s "
        "ORDER BY c.field_key, c.valid_from DESC, c.chain_seq DESC",
        (state_code, entity_id),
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


Builder = Callable[["Projector", UUID, str, str, dict[str, Shown]], None]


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
        builder = BUILDERS.get(kind)
        if builder is None:
            return
        table, build = builder
        claims = shown_claims(self.ledger, entity_id, state)
        if is_withdrawn(claims):
            self.remove(table, entity_id, state)
            return
        build(self, entity_id, public_id, state, claims)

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

    def person(self, entity_id: UUID, public_id: str, state: str, claims: dict[str, Shown]) -> None:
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
                "slug": text.slugify(name.get("en", "person")),
                "search_key": names.search_key(name.get("en")),
                "gender_code": gender,
                "links": json.dumps(links) if links else None,
            },
            refs,
        )


BUILDERS: dict[str, tuple[str, Builder]] = {
    "person": ("person_current", Projector.person),
}
