"""Idempotent writes: registry rows, identity rows, source records, claims, projections.

Every method is safe to call again with the same input: identity rows are found by their
natural key, and a claim is appended only when the field has no value yet or the value
differs from the latest one (the old claim is superseded, never changed).

Claim hash (version pap-claim-hash-v1): SHA-256 of the canonical JSON (sorted keys, no
spaces, UTF-8) of the object built in `claim_hash`, which includes the predecessor's hash.
`check_chain` and `verify_chain` recompute it with the same function.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from django.db.backends.utils import CursorWrapper
from django.utils import timezone
from psycopg import sql

from pap.ingest import birth_date, ids
from pap.ingest.constants import CHAIN_COLUMNS, HASH_VERSION, SCHEMA_VERSION
from pap.ingest.workbooks import SourceDef
from pap.shared.constants import VERIFIED_EVENT

# Fields only staff may see: their claims are never publishable, whatever the source allows.
STAFF_ONLY_FIELDS = frozenset({birth_date.FIELD})


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def claim_hash(
    *,
    claim_id: Any,
    state_code: str,
    entity_id: Any,
    field_key: str,
    value: Any,
    valid_from: Any,
    valid_to: Any,
    source_record_id: Any,
    source_locator: Any,
    source_kind_code: str,
    supersedes_claim_id: Any,
    schema_version: str,
    publishable: bool,
    chain_seq: int,
    prev_hash: bytes | None,
) -> bytes:
    """SHA-256 of one claim's canonical fields. Written at append time and recomputed by
    check_chain, so both must use this one function."""
    payload = {
        "v": HASH_VERSION,
        "id": str(claim_id),
        "state_code": state_code,
        "entity_id": str(entity_id),
        "field_key": field_key,
        "value": value,
        "valid_from": valid_from.isoformat(),
        "valid_to": valid_to.isoformat() if valid_to else None,
        "source_record_id": str(source_record_id),
        "source_locator": source_locator,
        "source_kind_code": source_kind_code,
        "supersedes_claim_id": str(supersedes_claim_id) if supersedes_claim_id else None,
        "schema_version": schema_version,
        "publishable": publishable,
        "chain_seq": chain_seq,
        "prev_hash": prev_hash.hex() if prev_hash else None,
    }
    return hashlib.sha256(_canonical(payload).encode()).digest()


def check_chain(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """Problems found in claims ordered by (state_code, entity_id, field_key, chain_seq).

    The database checks that prev_hash equals the predecessor's stored hash; it cannot
    recompute a hash. This does: a claim whose stored hash is not the hash of its own fields
    (a buggy writer, or an edit made around the append-only trigger) is reported."""
    problems: list[str] = []
    previous: Mapping[str, Any] | None = None
    for row in rows:
        label = f"claim {row['id']} ({row['field_key']} #{row['chain_seq']})"
        same_chain = previous is not None and (
            previous["state_code"],
            previous["entity_id"],
            previous["field_key"],
        ) == (row["state_code"], row["entity_id"], row["field_key"])
        expected_prev = bytes(previous["hash"]) if same_chain and previous else None
        stored_prev = bytes(row["prev_hash"]) if row["prev_hash"] else None
        if stored_prev != expected_prev:
            problems.append(f"{label}: prev_hash does not match the previous claim's hash")
        if bytes(row["hash"]) != claim_hash(
            claim_id=row["id"],
            state_code=row["state_code"],
            entity_id=row["entity_id"],
            field_key=row["field_key"],
            value=row["value"],
            valid_from=row["valid_from"],
            valid_to=row["valid_to"],
            source_record_id=row["source_record_id"],
            source_locator=row["source_locator"],
            source_kind_code=row["source_kind_code"],
            supersedes_claim_id=row["supersedes_claim_id"],
            schema_version=row["schema_version"],
            publishable=row["publishable"],
            chain_seq=row["chain_seq"],
            prev_hash=stored_prev,
        ):
            problems.append(f"{label}: stored hash is not the hash of its fields")
        previous = row
    return problems


def verify_chain(cursor: CursorWrapper) -> list[str]:
    """Check every claim in the ledger (run as a role that can read hash and prev_hash)."""
    # CHAIN_COLUMNS is a constant list of column names, no outside text.
    cursor.execute(
        f"SELECT {CHAIN_COLUMNS} FROM claim "  # noqa: S608
        "ORDER BY state_code, entity_id, field_key, chain_seq"
    )
    return check_chain(chain_rows(cursor))


def chain_rows(cursor: CursorWrapper) -> list[dict[str, Any]]:
    """The fetched CHAIN_COLUMNS rows as dicts, with the jsonb columns decoded.

    Django's psycopg cursor returns jsonb as JSON text; the hash was made over the
    decoded value, so recomputing it over the text would flag every claim."""
    names = [column.name for column in cursor.description or []]
    rows = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
    for row in rows:
        for key in ("value", "source_locator"):
            if isinstance(row[key], str):
                row[key] = json.loads(row[key])
    return rows


# True for a claim `c` that is the one shown for its field: the latest valid_from, then the
# latest in the chain (rule 7). The same order as projector.shown_claims and published_facts;
# the database uses it too (pap_check_verify_current, alter 0023). Not "no claim supersedes it":
# older loads marked a claim superseded by one with an earlier date, which is never shown.
IS_SHOWN = (
    "NOT EXISTS (SELECT 1 FROM claim n WHERE n.state_code = c.state_code "
    "AND n.entity_id = c.entity_id AND n.field_key = c.field_key "
    "AND (n.valid_from, n.chain_seq) > (c.valid_from, c.chain_seq))"
)


@dataclass(frozen=True)
class SourceRow:
    id: UUID
    state_code: str
    hash12: str
    kind: str
    publishable: bool = True
    # Earlier claims that cite this source as publishable, when this load made it link-only.
    tightened_claims: int | None = None


# Records whose values can change over time: a later valid_from is a newer value (a person
# renamed, a seat's name changed). Every other record states one event or one snapshot (an
# office term, a candidacy, a contest, a money step, a fund statement): a new value for it is
# a correction of the same fact, so it keeps the latest valid_from already recorded for the
# field and is the one shown (the display rule picks the latest valid_from; pap/staff/edits.py
# keeps the date of a corrected claim the same way).
TIME_VARYING_TYPES = frozenset(
    {
        "person",
        "party",
        "front",
        "organisation",
        "fund_scheme",
        "constituency",
        "local_body",
        "ward",
        "state",
        "boundary",
        "entity_image",
    }
)


class Ledger:
    def __init__(self, cursor: CursorWrapper, raw_connection: Any) -> None:
        self.cursor = cursor
        self.raw = raw_connection
        self.entity_cache: dict[str, UUID] = {}
        self.entity_types: dict[UUID, str] = {}
        self.stats: dict[str, int] = {}
        # When a list, every claim a write appends or finds unchanged is added to it (the
        # collection importer collects a row's claims to verify them).
        self.claims_seen: list[UUID] | None = None
        # When a list, every write that changed something is noted here, in order, as
        # (what, id, detail): the preview of a sheet is built from it (pap/staff/live/plan.py).
        self.journal: list[tuple[str, str, Any]] | None = None
        # True while a load runs: rows are built from every claim, so the loader can match
        # names that only a link-only source gives (projector.open_rows and close_rows).
        self.full_rows = False

    # ------------------------------------------------------------ helpers

    def _count(self, key: str) -> None:
        self.stats[key] = self.stats.get(key, 0) + 1

    def note(self, what: str, record: Any, detail: Any = None) -> None:
        if self.journal is not None:
            self.journal.append((what, str(record), detail))

    def _sql(self, query: sql.Composable) -> str:
        return query.as_string(self.raw)

    def fetchone(self, query: str, params: tuple[Any, ...] = ()) -> tuple[Any, ...] | None:
        self.cursor.execute(query, params)
        row = self.cursor.fetchone()
        return tuple(row) if row is not None else None

    def fetch_required(self, query: str, params: tuple[Any, ...] = ()) -> tuple[Any, ...]:
        row = self.fetchone(query, params)
        if row is None:
            raise RuntimeError(f"expected a row from: {query}")
        return row

    def act_as(self, service_key: str) -> None:
        row = self.fetchone('SELECT id FROM "user" WHERE service_key = %s', (service_key,))
        if row is None:
            raise RuntimeError(f"service account {service_key!r} missing: run bootstrap.sql")
        self.act_as_user(UUID(str(row[0])))

    def act_as_user(self, user_id: UUID) -> None:
        """Record the following writes of this transaction as made by `user_id`."""
        self.cursor.execute("SELECT set_config('pap.user_id', %s, true)", (str(user_id),))

    # ------------------------------------------------------------ registry and identity

    def entity(self, public_id: str, entity_type: str, state_code: str) -> UUID:
        cached = self.entity_cache.get(public_id)
        if cached:
            return cached
        row = self.fetchone(
            "SELECT id, entity_type_code, state_code FROM entity WHERE public_id = %s",
            (public_id,),
        )
        if row is None:
            row = self.fetch_required(
                "INSERT INTO entity (public_id, entity_type_code, state_code) "
                "VALUES (%s, %s, %s) RETURNING id, entity_type_code, state_code",
                (public_id, entity_type, state_code),
            )
            self._count(f"new {entity_type}")
            self.note("entity", row[0], entity_type)
        if row[1] != entity_type or row[2] != state_code:
            raise RuntimeError(f"{public_id} is registered as {row[1]}/{row[2]}")
        self.entity_cache[public_id] = row[0]
        self.entity_types[UUID(str(row[0]))] = str(row[1])
        return UUID(str(row[0]))

    def entity_type(self, entity_id: UUID) -> str:
        key = UUID(str(entity_id))
        if key not in self.entity_types:
            row = self.fetch_required(
                "SELECT entity_type_code FROM entity WHERE id = %s", (entity_id,)
            )
            self.entity_types[key] = str(row[0])
        return self.entity_types[key]

    def keeps_date(self, entity_id: UUID) -> bool:
        """Whether a new value for this record corrects the same fact (see TIME_VARYING_TYPES)."""
        return self.entity_type(entity_id) not in TIME_VARYING_TYPES

    def identity(self, table: str, entity_id: UUID, values: dict[str, Any]) -> None:
        """Insert the identity row for entity_id if it is not there yet."""
        columns = ["id", *values]
        query = sql.SQL(
            "INSERT INTO {table} ({columns}) VALUES ({params}) ON CONFLICT (id) DO NOTHING"
        ).format(
            table=sql.Identifier(table),
            columns=sql.SQL(", ").join(map(sql.Identifier, columns)),
            params=sql.SQL(", ").join(sql.Placeholder() * len(columns)),
        )
        self.cursor.execute(self._sql(query), (entity_id, *values.values()))

    def external_id(
        self, entity_id: UUID, state_code: str, system: str, key: str, scope: str = ""
    ) -> None:
        """Map an outside identifier to a record. A mapping staff retired (alter 0019) is
        not added again: an editor's decision survives a reload of the same sheet."""
        self.cursor.execute(
            "INSERT INTO external_id (state_code, entity_id, system_code, scope_key, "
            "external_key) SELECT %s, %s, %s, %s, %s WHERE NOT EXISTS ("
            " SELECT 1 FROM external_id WHERE state_code = %s AND entity_id = %s"
            " AND system_code = %s AND scope_key = %s AND external_key = %s) "
            "ON CONFLICT DO NOTHING",
            (state_code, entity_id, system, scope, key) * 2,
        )
        if self.cursor.rowcount:
            self.note("official_id", entity_id, (system, key))

    def find_external(self, state_code: str, system: str, key: str, scope: str = "") -> UUID | None:
        row = self.fetchone(
            "SELECT entity_id FROM external_id WHERE state_code = %s AND system_code = %s "
            "AND scope_key = %s AND external_key = %s AND retired_at IS NULL "
            "ORDER BY created_at LIMIT 1",
            (state_code, system, scope, key),
        )
        return UUID(str(row[0])) if row else None

    def find_external_everywhere(self, state_code: str, system: str, key: str) -> list[UUID]:
        """Every distinct entity holding this key in any scope (empty, one, or several)."""
        self.cursor.execute(
            "SELECT DISTINCT entity_id FROM external_id WHERE state_code = %s "
            "AND system_code = %s AND external_key = %s AND retired_at IS NULL",
            (state_code, system, key),
        )
        return [UUID(str(row[0])) for row in self.cursor.fetchall()]

    def mint_person(self, state_code: str) -> tuple[UUID, str]:
        row = self.fetch_required("SELECT pap_uuidv7()")
        public_id = ids.person(str(row[0]))
        entity_id = self.entity(public_id, "person", state_code)
        self.identity("person", entity_id, {"state_code": state_code})
        return entity_id, public_id

    # ------------------------------------------------------------ sources

    def source(self, definition: SourceDef, state_code: str) -> SourceRow:
        link_key = hashlib.sha256(f"{definition.url}#{definition.title}".encode()).digest()
        public_id = ids.link_source(link_key.hex())
        # The same document may already be on record in another place: a national source, or
        # one a state's record cited first. It is stored once (rule 2) and keeps the place it
        # was filed under, so whoever names it later cites that record (issue #132).
        known = self.fetchone(
            "SELECT state_code FROM entity WHERE public_id = %s "
            "AND entity_type_code = 'source_record'",
            (public_id,),
        )
        if known is not None:
            state_code = str(known[0])
        entity_id = self.entity(public_id, "source_record", state_code)
        self.cursor.execute(
            "INSERT INTO source_record (id, state_code, link_key, record_type_code, title, "
            "issuer_name, official_reference, document_on, original_url, licence_code, "
            "publishable, collected_at, acquired_via_code, internal_note, page_count) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now(), %s, %s, %s) "
            "ON CONFLICT (id, state_code) DO NOTHING",
            (
                entity_id,
                state_code,
                link_key,
                definition.record_type_code,
                _canonical(_title(definition)),
                _canonical({"en": definition.publisher}),
                definition.official_reference,
                definition.document_on,
                definition.url,
                definition.licence_code,
                definition.publishable,
                definition.acquired_via_code,
                definition.note,
                definition.page_count,
            ),
        )
        # A source recorded earlier keeps its first record, but the stricter licence flag
        # always wins (rule 10): once any definition says link-only, the source is link-only
        # and every new claim cited to it is unpublishable. A flag is never loosened here.
        # One exception: a source the owner cleared (manage.py clear_sources) stays cleared
        # when a sheet that still says link-only is loaded again.
        stored = self.fetch_required(
            "SELECT publishable FROM source_record WHERE id = %s AND state_code = %s",
            (entity_id, state_code),
        )
        tightened = None
        made_link_only = False
        if stored[0] and not definition.publishable and not self.is_cleared(entity_id, state_code):
            self.cursor.execute(
                "UPDATE source_record SET publishable = false WHERE id = %s AND state_code = %s",
                (entity_id, state_code),
            )
            cited = self.fetch_required(
                "SELECT count(*) FROM claim WHERE source_record_id = %s AND publishable",
                (entity_id,),
            )
            tightened = int(cited[0])
            self._count("sources made link-only")
            self.note("link_only", entity_id)
            made_link_only = True
            stored = (False,)
        hash12 = link_key.hex()[:12]
        self.upsert_current(
            "source_current",
            entity_id,
            public_id,
            state_code,
            {
                "hash12": hash12,
                "record_type_code": definition.record_type_code,
                "title": _title(definition),
                "issuer_name": {"en": definition.publisher},
                "page_count": definition.page_count,
                "official_reference": definition.official_reference,
                "document_on": definition.document_on,
                # Only a real web link is shown; a collected source names its batch with a
                # urn: (decision D34), which is no link to open.
                "original_url": definition.url if definition.url.startswith("http") else None,
                "licence_code": definition.licence_code,
                "language_tags": [],
                "is_archived": False,
                "has_searchable_text": False,
            },
            {},
        )
        self.cursor.execute(
            "UPDATE source_current c SET collected_at = r.collected_at FROM source_record r "
            "WHERE c.entity_id = %s AND r.id = c.entity_id AND c.collected_at IS DISTINCT FROM "
            "r.collected_at",
            (entity_id,),
        )
        if self.fetchone("SELECT 1 FROM claim WHERE entity_id = %s LIMIT 1", (entity_id,)):
            # An editor corrected (or withdrew) this source: the row shows the corrections.
            from pap.ingest.projector import Projector  # the projector imports the ledger

            Projector(self).rebuild(entity_id)
        if made_link_only:
            from pap.ingest.projector import Projector

            Projector(self).rebuild_citing(entity_id)  # its values leave the public rows
        return SourceRow(
            entity_id,
            state_code,
            hash12,
            definition.source_kind_code,
            bool(stored[0]),
            tightened,
        )

    def is_cleared(self, source_id: UUID, state_code: str) -> bool:
        """Whether the latest decision on record (the source's own `publishable` claim) says
        its facts may be shown."""
        found = self.fetchone(
            "SELECT value = 'true'::jsonb FROM claim WHERE state_code = %s AND entity_id = %s "
            "AND field_key = 'publishable' ORDER BY valid_from DESC, chain_seq DESC LIMIT 1",
            (state_code, source_id),
        )
        return bool(found and found[0])

    def photo_source(
        self, photo: Any, title: str, state_code: str, acquired_via: str = "collector_file"
    ) -> UUID:
        """A stored image file as a source record: licence unknown, not publishable."""
        public_id = ids.source(photo.sha256)
        entity_id = self.entity(public_id, "source_record", state_code)
        self.cursor.execute(
            "INSERT INTO source_record (id, state_code, sha256, archive_key, media_type, "
            "size_bytes, record_type_code, title, licence_code, publishable, collected_at, "
            "acquired_via_code) VALUES (%s, %s, %s, %s, %s, %s, 'photo', %s, 'unknown', "
            "false, now(), %s) ON CONFLICT (id, state_code) DO NOTHING",
            (
                entity_id,
                state_code,
                bytes.fromhex(photo.sha256),
                photo.archive_key,
                photo.media_type,
                photo.size_bytes,
                _canonical({"en": title}),
                acquired_via,
            ),
        )
        return entity_id

    def set_person_photo(self, person_id: UUID, state_code: str, archive_key: str) -> None:
        """Publish the portrait's media file name on the person (dev server, alter 0014)."""
        self.cursor.execute(
            "UPDATE person_current SET photo_file = %s WHERE entity_id = %s AND state_code = %s "
            "AND photo_file IS DISTINCT FROM %s",
            (archive_key, person_id, state_code, archive_key),
        )

    def entity_image(
        self,
        subject_id: UUID,
        subject_public_id: str,
        source_id: UUID,
        state_code: str,
        role_code: str,
        image_key: str = "primary",
    ) -> UUID:
        public_id = ids.image(subject_public_id, role_code, image_key)
        image_id = self.entity(public_id, "entity_image", state_code)
        self.cursor.execute(
            "INSERT INTO entity_image (id, state_code, subject_id, source_record_id, "
            "image_role_code, image_key) VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (id) DO NOTHING",
            (image_id, state_code, subject_id, source_id, role_code, image_key),
        )
        return image_id

    # ------------------------------------------------------------ claims

    def claim(
        self,
        entity_id: UUID,
        state_code: str,
        field_key: str,
        value: Any,
        valid_from: date,
        source: SourceRow,
        locator: dict[str, Any],
        scope_place_id: UUID | None = None,
        machine_translated: bool = False,
    ) -> dict[str, Any]:
        """Append a claim unless the latest one for this field already holds this value.

        A claim cited to a link-only source is not publishable (it stays out of releases).
        A new value for a fixed fact keeps the latest valid_from of its field, so it is shown.

        Returns the fact reference stored in the projection's fact_refs.
        """
        # Same value from the same source already recorded: nothing new to say. (Comparing
        # with every earlier claim, not only the latest, keeps re-runs from flip-flopping
        # when two documents spell a value differently.)
        same = self.fetchone(
            "SELECT id FROM claim WHERE state_code = %s AND entity_id = %s AND field_key = %s "
            "AND source_record_id = %s AND value = %s::jsonb ORDER BY chain_seq DESC LIMIT 1",
            (state_code, entity_id, field_key, source.id, _canonical(value)),
        )
        if same is not None:
            self._count("claims unchanged")
            self._seen(same[0])
            return {"claim": str(same[0]), "source": source.hash12}
        latest = self.fetchone(
            "SELECT id, value, chain_seq, hash, "
            "(SELECT max(valid_from) FROM claim m WHERE m.state_code = c.state_code "
            " AND m.entity_id = c.entity_id AND m.field_key = c.field_key) "
            "FROM claim c WHERE state_code = %s AND entity_id = %s AND field_key = %s "
            "ORDER BY chain_seq DESC LIMIT 1",
            (state_code, entity_id, field_key),
        )
        if (
            latest is not None
            and latest[4]
            and latest[4] > valid_from
            and self.keeps_date(entity_id)
        ):
            # A correction of a fixed fact with an earlier date (a term start moved earlier)
            # would never be shown: it keeps the date of the value it replaces.
            valid_from = latest[4]

        claim_id = self._append(
            entity_id,
            state_code,
            field_key,
            value,
            valid_from,
            source,
            locator,
            None if latest is None else (latest[0], int(latest[2]), bytes(latest[3])),
            {"en": "A newer source record gives a new value."},
            scope_place_id,
            machine_translated,
        )
        return {"claim": str(claim_id), "source": source.hash12}

    def correct(
        self,
        entity_id: UUID,
        state_code: str,
        field_key: str,
        value: Any,
        valid_from: date,
        source: SourceRow,
        locator: dict[str, Any],
        reason: dict[str, str],
        machine_translated: bool = False,
        scope_place_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Append a claim that replaces the latest one for this field, with an editor's reason.

        Unlike claim(), it always appends: the caller has already compared the new value with
        the value shown. (claim() treats a value as unchanged when any earlier claim from the
        same source held it, so putting back an older value would write nothing.) The new
        claim keeps the scope place of the claim it replaces, and always carries the editor's
        reason, also when it is the field's first claim (a withdrawal, a value added). A
        field's first claim takes `scope_place_id` (a new work's seat, as the loader gives).
        """
        latest = self.fetchone(
            "SELECT id, chain_seq, hash, scope_place_id FROM claim "
            "WHERE state_code = %s AND entity_id = %s AND field_key = %s "
            "ORDER BY chain_seq DESC LIMIT 1",
            (state_code, entity_id, field_key),
        )
        claim_id = self._append(
            entity_id,
            state_code,
            field_key,
            value,
            valid_from,
            source,
            locator,
            None if latest is None else (latest[0], int(latest[1]), bytes(latest[2])),
            reason,
            scope_place_id if latest is None else latest[3],
            machine_translated,
            always_reason=True,
        )
        return {"claim": str(claim_id), "source": source.hash12}

    def _append(
        self,
        entity_id: UUID,
        state_code: str,
        field_key: str,
        value: Any,
        valid_from: date,
        source: SourceRow,
        locator: dict[str, Any],
        latest: tuple[Any, int, bytes] | None,
        reason: dict[str, str],
        scope_place_id: UUID | None,
        machine_translated: bool,
        always_reason: bool = False,
    ) -> Any:
        """Write one claim after `latest` (id, chain_seq, hash) in its field's chain.

        It supersedes the claim shown until now, unless that one has a later valid_from: then
        the new claim only adds history, and the value shown stays. The reason is kept when the
        claim supersedes another, or always when asked.

        A claim is never dated after today: a page shows the latest-dated value, so a date in
        the future (a typing slip in a sheet) would hide every value recorded until that day."""
        valid_from = min(valid_from, timezone.localdate())
        publishable = source.publishable and field_key not in STAFF_ONLY_FIELDS
        chain_seq = 1 if latest is None else latest[1] + 1
        prev_hash = None if latest is None else latest[2]
        replaced = self.fetchone(
            "SELECT id FROM claim c WHERE c.state_code = %s AND c.entity_id = %s "  # noqa: S608 - constant SQL only
            f"AND c.field_key = %s AND c.valid_from <= %s AND {IS_SHOWN}",
            (state_code, entity_id, field_key, valid_from),
        )
        supersedes = replaced[0] if replaced else None
        why = reason if supersedes is not None or always_reason else None
        append_key = hashlib.sha256(
            _canonical([str(entity_id), field_key, chain_seq, value, str(source.id)]).encode()
        ).hexdigest()
        claim_row = self.fetch_required("SELECT pap_uuidv7()")
        claim_id = claim_row[0]
        digest = claim_hash(
            claim_id=claim_id,
            state_code=state_code,
            entity_id=entity_id,
            field_key=field_key,
            value=value,
            valid_from=valid_from,
            valid_to=None,
            source_record_id=source.id,
            source_locator=locator,
            source_kind_code=source.kind,
            supersedes_claim_id=supersedes,
            schema_version=SCHEMA_VERSION,
            publishable=publishable,
            chain_seq=chain_seq,
            prev_hash=prev_hash,
        )
        self.cursor.execute(
            "INSERT INTO claim (id, state_code, entity_id, scope_place_id, field_key, value, "
            "valid_from, source_record_id, source_locator, source_kind_code, "
            "supersedes_claim_id, supersession_reason, schema_version, publishable, "
            "machine_translated, append_key, chain_seq, prev_hash, hash) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                claim_id,
                state_code,
                entity_id,
                scope_place_id,
                field_key,
                _canonical(value),
                valid_from,
                source.id,
                _canonical(locator),
                source.kind,
                supersedes,
                _canonical(why) if why else None,
                SCHEMA_VERSION,
                publishable,
                machine_translated,
                append_key,
                chain_seq,
                prev_hash,
                digest,
            ),
        )
        self._count("claims added")
        self.note("claim", claim_id, str(entity_id))
        self._seen(claim_id)
        return claim_id

    def _seen(self, claim_id: Any) -> None:
        if self.claims_seen is not None:
            self.claims_seen.append(UUID(str(claim_id)))

    # ------------------------------------------------------------ verification

    def verify(self, state_code: str, claim_ids: list[UUID], reason: dict[str, str]) -> int:
        """Record a 'verified' event on each claim that is still current and not verified yet,
        as the user the transaction acts as (act_as_user). Returns how many were recorded.

        A claim that is not the one shown is left alone (the database refuses to verify it:
        the value shown is what a checker must look at). The event key is fixed per claim, so
        verifying again adds nothing."""
        recorded = 0
        for claim_id in dict.fromkeys(claim_ids):  # keep order, drop repeats
            current = self.fetchone(
                f"SELECT {IS_SHOWN} FROM claim c WHERE c.state_code = %s AND c.id = %s",  # noqa: S608
                (state_code, claim_id),
            )
            if not (current and current[0]):
                self._count("claims not verified: superseded")
                continue
            self.cursor.execute(
                "INSERT INTO claim_event "
                "(state_code, claim_id, event_type_code, reason, event_key) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (
                    state_code,
                    claim_id,
                    VERIFIED_EVENT,
                    _canonical(reason),
                    f"{VERIFIED_EVENT}:{claim_id}",
                ),
            )
            if self.cursor.rowcount:
                recorded += 1
                self._count("claims verified")
                self.note("verified", claim_id)
            else:
                self._count("claims already verified")
        return recorded

    # ------------------------------------------------------------ projections

    def upsert_current(
        self,
        table: str,
        entity_id: UUID,
        public_id: str,
        state_code: str,
        columns: dict[str, Any],
        fact_refs: dict[str, Any],
        merge_refs: bool = True,
    ) -> None:
        """Write the published projection row. fact_refs are merged with earlier ones, or
        replace them when merge_refs is False (a full rebuild from the claims)."""
        values = {k: _canonical(v) if isinstance(v, dict) else v for k, v in columns.items()}
        names = ["state_code", "entity_id", "public_id", "as_of_date", "fact_refs", *values]
        update = [sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c)) for c in values]
        refs_update = (
            "fact_refs = {t}.fact_refs || EXCLUDED.fact_refs"
            if merge_refs
            else "fact_refs = EXCLUDED.fact_refs"
        )
        update.append(
            sql.SQL("as_of_date = EXCLUDED.as_of_date, " + refs_update).format(
                t=sql.Identifier(table)
            )
        )
        query = sql.SQL(
            "INSERT INTO {table} ({columns}) VALUES ({params}) "
            "ON CONFLICT (entity_id, state_code) DO UPDATE SET {update}"
        ).format(
            table=sql.Identifier(table),
            columns=sql.SQL(", ").join(map(sql.Identifier, names)),
            params=sql.SQL(", ").join(sql.Placeholder() * len(names)),
            update=sql.SQL(", ").join(update),
        )
        self.cursor.execute(
            self._sql(query),
            (
                state_code,
                entity_id,
                public_id,
                date.today(),
                _canonical(fact_refs),
                *values.values(),
            ),
        )


def _title(definition: SourceDef) -> dict[str, str]:
    """The title map of a source: English, plus Malayalam where it was given."""
    title = {"en": definition.title}
    if definition.title_ml:
        title["ml"] = definition.title_ml
    return title
