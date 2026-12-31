"""Write a checked collection workbook: identities, claims and projections.

Every write goes through the Ledger, which finds an identity row by its natural key before
making one and appends a claim only when the value is new, so loading the same file again
adds nothing. Each row is written inside its own savepoint: a row that cannot be stored is
reported and skipped, the rest of the file still loads.

Only this module decides identity (rule: adapters never mint IDs). People:
- a candidate is found again by contest and name as printed (as the older loader did), else
  by the same name holding or contesting the same seat, else minted;
- an office holder is the person already recorded in that post for that term, else the
  person of the same name with a candidacy or office at the same place, else minted;
- a name that matches more than one person, or one person only by name, goes to the merge
  queue for an editor instead of being merged.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

from django.db import DEFAULT_DB_ALIAS, DatabaseError, transaction

from pap.ingest import birth_date, ids, photos, text
from pap.ingest.collection.constants import (
    AMOUNT_BASIS,
    BIRTH_SOURCE,
    ELECTION_TYPES,
    LOCAL_NAME,
    LOCAL_SOURCE,
    NOT_STORED_TABS,
    OWN_SOURCE_NAMES,
    OWN_SOURCES,
    PRIVATE_TABS,
    RTI_ORDER,
    RTI_STATES,
    SEAT_POSTS,
    START_KINDS,
    STATE_POSTS,
    TEMPLATE_ID,
    VERIFY_AT,
    VERIFY_BY,
    VERIFY_TICK,
    WARD_POST_CODES,
)
from pap.ingest.collection.reader import Collection, Row, is_another_case
from pap.ingest.collection.resolve import HeldTerm, Ref, Resolver, name_key
from pap.ingest.constants import CURRENCY, FUND_STAGE_FIELDS, SCHEMA_VERSION
from pap.ingest.ledger import Ledger, SourceRow
from pap.ingest.photos import PhotoFile, find_photo
from pap.ingest.projector import Projector
from pap.ingest.workbooks import SourceDef
from pap.shared.constants import (
    CHECKER_ROLE,
    INDEPENDENT,
    PLACE_ASSEMBLY,
    PLACE_LOCAL_BODY,
    PLACE_LOK_SABHA,
    PLACE_NOT_STATED,
    PLACE_WARD,
    WITHDRAWN,
)
from pap.util.emails import email_sha256

Refs = dict[str, Any]
_LATIN = re.compile(r"[A-Za-z]")


class RowSkip(Exception):
    """The row cannot be stored; the message says why."""


@dataclass
class Done:
    """What a loaded row became, for rows on other tabs that point at it."""

    entity_id: UUID
    public_id: str
    extra: dict[str, Any] = field(default_factory=dict)
    # False for rows of private working tables (RTI, coverage): their id is not a record
    # in the entity registry, so it is neither audited as one nor chain-checked.
    is_entity: bool = True


@dataclass
class LoadResult:
    loaded: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    stats: dict[str, int] = field(default_factory=dict)
    touched: set[UUID] = field(default_factory=set)
    batch_id: UUID | None = None
    # (tab, row key) -> what the row wrote (Ledger.journal), when the ledger keeps a journal.
    wrote: dict[tuple[str, str], list[tuple[str, str, Any]]] = field(default_factory=dict)


class CollectionImporter:
    def __init__(
        self,
        ledger: Ledger,
        found: Collection,
        today: date | None = None,
        photo_files: dict[str, PhotoFile] | None = None,
        media_dir: Path | None = None,
        audit: bool = True,
        using: str = DEFAULT_DB_ALIAS,
        progress: Callable[[int, int, str], None] | None = None,
    ) -> None:
        if found.state_code is None or found.language is None:
            raise ValueError("the workbook names no state or language")
        self.ledger = ledger
        self.found = found
        self.state = found.state_code
        self.lang = found.language
        self.today = today or date.today()
        self.resolve = Resolver(ledger, self.state)
        self.photo_files = photo_files or {}
        self.media_dir = media_dir
        self.audit = audit
        # The connection the ledger writes through: each row's savepoint must be on it.
        self.using = using
        self.progress = progress  # told (rows done, rows in all, tab) as the load goes on
        self.sources: dict[str, SourceRow] = {}
        self.source_dates: dict[str, date | None] = {}
        self.done: dict[tuple[str, str], Done] = {}
        self.result = LoadResult()
        self._sheet_ids: dict[str, UUID] = {}
        self._checkers: dict[str, UUID | None] = {}
        # The row that keeps an ID several rows would share (_shared_id): ID -> row key.
        self._owners: dict[str, str | None] = {}
        self._alike: dict[str, dict[tuple[Any, ...], list[Row]]] = {}  # _rows_alike
        self._loaded_as: dict[str, dict[str, tuple[UUID, UUID | None]]] = {}  # _was
        # The row that first used each money step's key in this run (w_money).
        self._steps: dict[str, str] = {}
        self._cases: dict[tuple[str, str], Row] = {}
        self._source_titles = {r.key: r.get("title") for r in found.ok("Sources")}

    # ------------------------------------------------------------ entry point

    ORDER: tuple[str, ...] = (
        "Sources",
        "Organisations",
        "Parties",
        "Alliances",
        "Alliance members",
        "Fund schemes",
        "Seats",
        "Local bodies",
        "Wards",
        "Seat and ward overlap",
        "Elections",
        "House terms",
        "Seat results",
        "Candidates",
        "Representatives",
        "Committee roles",
        "Profile links",
        "Affidavits",
        "Education",
        "Assets",
        "Liabilities",
        "Criminal cases",
        "Case status checks",
        "Works",
        "Work money",
        "Site checks",
        "Ward sabha visits",
        "Fund totals",
        "Loans",
        "Manifestos",
        "Promises",
        "Promise places",
        "Evidence links",
        "Government claims",
        "RTI requests",
        "RTI replies",
        "Coverage",
        "Photos",
    )

    def run(self) -> LoadResult:
        self.ledger.act_as("importer")
        self._check_partition()
        if self.audit:
            self._open_batch()
        writers: dict[str, Callable[[Row], Done | None]] = {
            "Sources": self.w_source,
            "Organisations": self.w_organisation,
            "Parties": self.w_party,
            "Alliances": self.w_front,
            "Alliance members": self.w_front_member,
            "Fund schemes": self.w_fund_scheme,
            "Seats": self.w_seat,
            "Local bodies": self.w_local_body,
            "Wards": self.w_ward,
            "Seat and ward overlap": self.w_overlap,
            "Elections": self.w_election,
            "House terms": self.w_house_term,
            "Seat results": self.w_seat_result,
            "Candidates": self.w_candidate,
            "Representatives": self.w_representative,
            "Committee roles": self.w_committee_role,
            "Profile links": self.w_profile_link,
            "Affidavits": self.w_affidavit,
            "Education": self.w_education,
            "Assets": self.w_asset,
            "Liabilities": self.w_liability,
            "Criminal cases": self.w_case,
            "Case status checks": self.w_case_check,
            "Works": self.w_work,
            "Work money": self.w_money,
            "Site checks": self.w_site_check,
            "Ward sabha visits": self.w_ward_visit,
            "Fund totals": self.w_fund_total,
            "Loans": self.w_loan,
            "Manifestos": self.w_manifesto,
            "Promises": self.w_promise,
            "Promise places": self.w_promise_place,
            "Evidence links": self.w_evidence,
            "Government claims": self.w_government_claim,
            "RTI requests": self.w_rti_request,
            "RTI replies": self.w_rti_reply,
            "Coverage": self.w_coverage,
            "Photos": self.w_photo,
        }
        total = sum(len(self.found.ok(tab)) for tab in self.ORDER)
        count = 0
        for tab in self.ORDER:
            rows = self.found.ok(tab)
            if tab == "Seats":  # Lok Sabha seats first: Assembly seats point at them
                rows = sorted(rows, key=lambda r: r.get("seat_type") != "pc")
            if tab == "Representatives":  # seat posts first: ministers reuse the person
                rows = sorted(rows, key=lambda r: r.get("post") not in SEAT_POSTS)
            for row in rows:
                if self.progress is not None:
                    self.progress(count, total, tab)
                self._write(tab, row, writers[tab])
                count += 1
        for tab in NOT_STORED_TABS:
            self.result.skipped[tab] = len(self.found.ok(tab))
        if self.audit:
            self._close_batch()
        self.result.stats = dict(self.ledger.stats)
        return self.result

    def _write(self, tab: str, row: Row, writer: Callable[[Row], Done | None]) -> None:
        """Write one row in its own savepoint.

        A row the data cannot support (RowSkip) or the database refuses (DatabaseError) is
        skipped and reported; the rest of the file still loads (owner decision, 14 Dec 2026:
        report bad rows, do not reject the file). Any other error is a bug in the loader and
        stops the whole upload, so it is never hidden as a skipped row."""
        for column, cited in OWN_SOURCES.items():
            if row.get(cited) and row.get(column) not in (None, *self.sources):
                # Never credit the value to the row's own source instead (rule 1).
                self.warn(
                    row,
                    f"source {row.get(column)} was not stored; {OWN_SOURCE_NAMES[column]} left out",
                    column,
                )
                row.values[cited] = None
        memory = self._memory()
        journal = self.ledger.journal
        mark = len(journal) if journal is not None else 0
        self.ledger.claims_seen = []
        try:
            with transaction.atomic(using=self.using):
                done = writer(row)
        except RowSkip as exc:
            self._skipped(tab, row, str(exc), memory)
            return
        except DatabaseError as exc:
            message = f"could not be stored: {type(exc).__name__}: {str(exc).splitlines()[0]}"
            self._skipped(tab, row, message, memory)
            return
        finally:
            claims, self.ledger.claims_seen = self.ledger.claims_seen, None
        if row.get(VERIFY_TICK) is True and claims:
            self._verify(tab, row, claims)
        if journal is not None and len(journal) > mark:
            self.result.wrote[(tab, row.key)] = journal[mark:]
        if done is not None:
            self.done[(tab, row.key)] = done
            if done.is_entity:
                self.result.touched.add(done.entity_id)
        self.result.loaded[tab] = self.result.loaded.get(tab, 0) + 1
        if self.audit:
            self._audit_row(tab, row, done, "loaded")

    def _memory(self) -> tuple[Any, ...]:
        """Copies of every in-memory cache a row can add to, to restore if it is skipped."""
        return (
            dict(self.ledger.entity_cache),
            dict(self.ledger.stats),
            dict(self.sources),
            dict(self.source_dates),
            len(self.ledger.journal or ()),
        )

    def _skipped(self, tab: str, row: Row, message: str, memory: tuple[Any, ...]) -> None:
        # The savepoint rolled the row back: forget the IDs, counts and sources it had made.
        cache, stats, sources, source_dates, noted = memory
        if self.ledger.journal is not None:
            del self.ledger.journal[noted:]
        self.ledger.entity_cache = cache
        self.ledger.stats = stats
        self.sources = sources
        self.source_dates = source_dates
        self.found.skip(row, message)
        self.result.skipped[tab] = self.result.skipped.get(tab, 0) + 1
        if self.audit:
            self._audit_row(tab, row, None, "skipped")

    # ------------------------------------------------------------ verification in the sheet

    def _verify(self, tab: str, row: Row, claims: list[UUID]) -> None:
        """The row was ticked in the sheet: record 'verified' on its claims in the checker's
        name. The row stays loaded whatever happens here; it only stays unverified (and goes to
        the review console) when the email is not a checker's or the event cannot be stored."""
        checker = self._checker(str(row.get(VERIFY_BY) or ""))
        if checker is None:
            self.found.add(
                "warn",
                tab,
                row.number,
                "'Verified by' is not an active checker for this state on the platform; "
                "loaded unverified",
                VERIFY_BY,
            )
            return
        when = row.get(VERIFY_AT)
        reason = {
            "en": "Checked against its source in the collection sheet"
            + (f" at {when.isoformat()}." if when else ".")
        }
        noted = len(self.ledger.journal or ())
        try:
            with transaction.atomic(using=self.using):
                self.ledger.act_as_user(checker)
                self.ledger.verify(self.state, claims, reason)
        except DatabaseError as exc:
            if self.ledger.journal is not None:
                del self.ledger.journal[noted:]
            self.found.add(
                "warn",
                tab,
                row.number,
                "loaded, but the verification could not be recorded: "
                f"{type(exc).__name__}: {str(exc).splitlines()[0]}",
                VERIFY_TICK,
            )
        finally:
            self.ledger.act_as("importer")

    def _checker(self, email: str) -> UUID | None:
        """The active human account whose email hash matches and that holds the checker role
        for the whole state of this upload (a district-only checker is not matched: a sheet row
        is not tied to one district). The email itself is never sent to the database."""
        if email not in self._checkers:
            found = self.ledger.fetchone(
                'SELECT u.id FROM "user" u WHERE u.email_sha256 = %s '
                "AND u.account_kind_code = 'human' AND u.is_active AND EXISTS ("
                " SELECT 1 FROM user_link_role l JOIN roles r ON r.id = l.role_id"
                " WHERE l.user_id = u.id AND r.code = %s AND l.state_code = %s"
                " AND l.district_id IS NULL AND l.revoked_at IS NULL AND l.starts_at <= now()"
                " AND (l.expires_at IS NULL OR l.expires_at > now()))",
                (email_sha256(email), CHECKER_ROLE, self.state),
            )
            self._checkers[email] = UUID(str(found[0])) if found else None
        return self._checkers[email]

    def _check_partition(self) -> None:
        row = self.ledger.fetchone("SELECT to_regclass(%s)", (f"public.claim_{self.state}",))
        if row is None or row[0] is None:
            raise RuntimeError(
                f"the database has no partition for state {self.state!r}: ask the database "
                f"manager to run SELECT pap_create_state_partition('{self.state}')"
            )
        self.resolve.state_place()

    # ------------------------------------------------------------ audit trail

    def _open_batch(self) -> None:
        key = f"{TEMPLATE_ID}:{self.found.sha256}"
        row = self.ledger.fetchone("SELECT id FROM import_batch WHERE batch_key = %s", (key,))
        if row is None:
            row = self.ledger.fetch_required(
                "INSERT INTO import_batch (batch_key, schema_version, workflow_state_code, "
                "validated_at, open_data_consent_at) VALUES (%s, %s, 'received', now(), now()) "
                "RETURNING id",
                (key, SCHEMA_VERSION),
            )
        self.result.batch_id = UUID(str(row[0]))
        for position, tab in enumerate(self.found.spec.tabs):
            rows = self.found.rows.get(tab, [])
            sheet = self.ledger.fetch_required(
                "INSERT INTO import_sheet (batch_id, sheet_name, sheet_kind_code, sheet_position, "
                "data_row_count, skipped_row_count, workflow_state_code) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'received') "
                "ON CONFLICT (batch_id, sheet_name) DO UPDATE SET "
                "data_row_count = EXCLUDED.data_row_count RETURNING id",
                (self.result.batch_id, tab, text.code(tab), position, len(rows), 0),
            )
            self._sheet_ids[tab] = UUID(str(sheet[0]))

    def _audit_row(self, tab: str, row: Row, done: Done | None, state: str) -> None:
        columns = self.found.spec.tabs[tab].columns
        private = {c.key for c in columns if c.private}
        mapped = {
            k: (v.isoformat() if isinstance(v, date) else v)
            for k, v in row.values.items()
            if k not in private and v is not None
        }
        source = self.sources.get(row.get("source_ref") or "")
        self.ledger.cursor.execute(
            "INSERT INTO import_row (batch_id, sheet_id, row_key, input_locator, "
            "source_record_id, source_file_name, matched_entity_id, mapped_values, "
            "workflow_state_code) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (batch_id, row_key) DO UPDATE SET matched_entity_id = "
            "EXCLUDED.matched_entity_id, mapped_values = EXCLUDED.mapped_values, "
            "workflow_state_code = EXCLUDED.workflow_state_code",
            (
                self.result.batch_id,
                self._sheet_ids.get(tab),
                f"{tab}!{row.key}",
                json.dumps(row.locator),
                source.id if source else None,
                self.found.path.name,
                done.entity_id if done and done.is_entity else None,
                json.dumps(mapped, ensure_ascii=False, default=str),
                state,
            ),
        )

    def _close_batch(self) -> None:
        for tab, sheet_id in self._sheet_ids.items():
            self.ledger.cursor.execute(
                "UPDATE import_sheet SET skipped_row_count = %s, workflow_state_code = 'accepted' "
                "WHERE id = %s",
                (sum(1 for r in self.found.rows.get(tab, []) if r.skipped), sheet_id),
            )
        self.ledger.cursor.execute(
            "UPDATE import_batch SET workflow_state_code = 'accepted' WHERE id = %s",
            (self.result.batch_id,),
        )

    # ------------------------------------------------------------ shared helpers

    def src(self, row: Row, kind: str | None = None) -> SourceRow:
        source = self.sources.get(row.get("source_ref") or "")
        if source is None:
            raise RowSkip(f"source {row.get('source_ref')} was not stored")
        return replace(source, kind=kind) if kind else source

    def when(self, row: Row, *keys: str) -> date:
        """valid_from: the row's own date, else the document's date, else today."""
        for key in keys:
            value = row.get(key)
            if isinstance(value, date):
                return value
        return self.source_dates.get(row.get("source_ref") or "") or self.today

    def claims(
        self,
        entity_id: UUID,
        state: str,
        values: dict[str, Any],
        valid_from: date,
        row: Row,
        scope: UUID | None = None,
        kind: str | None = None,
        machine_translated: Iterable[str] = (),
    ) -> Refs:
        source = self.src(row, kind)
        refs: Refs = {}
        translated = set(machine_translated)
        # The local name cites its own document, but keeps the row's valid_from on purpose. The
        # claim with the latest valid_from is the one shown: dated by an older document, the
        # name would stay behind the same name loaded earlier under the wrong source.
        local_source = (
            self.sources.get(row.get(LOCAL_SOURCE) or "") if row.get(LOCAL_NAME) else None
        )
        for key, value in values.items():
            if value is None or value == "" or value == []:
                continue
            if isinstance(value, date):
                value = value.isoformat()
            locator = row.local_locator
            own = local_source if key == f"name.{self.lang}" else None
            if key == birth_date.FIELD:
                own = self.sources.get(row.get(BIRTH_SOURCE) or "")
                locator = {k: v for k, v in row.locator.items() if k != "page"}
            refs[key] = self.ledger.claim(
                entity_id,
                state,
                key,
                value,
                valid_from,
                own or source,
                locator if own else row.locator,
                scope,
                machine_translated=key in translated,
            )
        self.result.touched.add(entity_id)
        return refs

    def names(
        self, row: Row, en: str = "name_en", local: str = "name_local", field_name: str = "name"
    ) -> dict[str, Any]:
        found = {f"{field_name}.en": row.get(en)}
        if row.get(local):
            found[f"{field_name}.{self.lang}"] = row.get(local)
        if field_name == "name":  # a work's title stays as printed
            found = {k: text.tidy_name(v) if isinstance(v, str) else v for k, v in found.items()}
        return found

    def lang_map(self, refs_values: dict[str, Any], field_name: str = "name") -> dict[str, str]:
        prefix = f"{field_name}."
        return {k[len(prefix) :]: v for k, v in refs_values.items() if k.startswith(prefix) and v}

    def text_lang(self, value: str) -> str:
        """The language of free text written by the team: English, or the local language."""
        return "en" if _LATIN.search(value) else self.lang

    def place(self, label: Any, ward_number: int | None = None) -> Ref:
        found, problem = self.resolve.place(label, ward_number)
        if found is None:
            raise RowSkip(problem or f"place {label!r} is not known")
        if problem:
            self.found.add("warn", None, None, problem)
        return found

    def seat(self, row: Row, column: str, types: tuple[str, ...]) -> Ref:
        found, problem = self.resolve.seat(row.get(column), types)
        if found is None:
            raise RowSkip(problem or "unknown seat")
        if problem:
            self.found.add("warn", row.tab, row.number, problem, column)
        return found

    def local_body(self, row: Row, column: str = "local_body") -> Ref:
        found = self.resolve.local_body(row.get(column))
        if found is None:
            raise RowSkip(
                f"local body {row.get(column)!r} is not known yet: add it on the Local bodies tab"
            )
        return found

    def ref_row(self, tab: str, key: Any) -> Done:
        done = self.done.get((tab, str(key)))
        if done is None:
            raise RowSkip(f"{key} on the {tab} tab was not stored")
        return done

    def entity(
        self, public_id: str, entity_type: str, state: str, table: str, identity: dict[str, Any]
    ) -> UUID:
        entity_id = self.ledger.entity(public_id, entity_type, state)
        self.ledger.identity(table, entity_id, {"state_code": state, **identity})
        return entity_id

    def project(
        self,
        table: str,
        entity_id: UUID,
        public_id: str,
        state: str,
        columns: dict[str, Any],
        refs: Refs,
    ) -> None:
        """Write the row, then rebuild it from the claims when the projector knows the kind:
        the page then shows the claim shown (a staff correction survives a reload), and the
        row keeps the columns no claim backs (written here first)."""
        self.ledger.upsert_current(table, entity_id, public_id, state, columns, refs)
        Projector(self.ledger).rebuild(entity_id)

    def warn(self, row: Row, message: str, column: str | None = None) -> None:
        self.found.add("warn", row.tab, row.number, message, column)

    # ------------------------------------------------------------ sources and reference tabs

    def w_source(self, row: Row) -> Done:
        definition = SourceDef(
            key=row.key,
            title=row.get("title"),
            publisher=row.get("issued_by"),
            url=row.get("url"),
            record_type_code=row.get("document_type") or "other",
            document_on=row.get("document_on"),
            publishable=not row.get("link_only") if row.get("link_only") is not None else True,
            acquired_via_code=row.get("how_obtained") or "link_cited",
            note=row.get("note"),
        )
        stored = self.ledger.source(definition, self.state)
        if stored.tightened_claims is not None:
            self.warn(
                row,
                "this source was recorded as republishable and is now link-only; new claims "
                f"citing it are unpublishable, but {stored.tightened_claims} earlier claim(s) "
                "were stored as publishable: an editor must supersede them before the next "
                "release",
                "link_only",
            )
        self.sources[row.key] = stored
        self.source_dates[row.key] = row.get("document_on")
        return Done(stored.id, stored.hash12)

    def w_organisation(self, row: Row) -> Done:
        state = "in" if row.get("gov_level") == "national" else self.state
        public_id = ids.organisation(state, text.slugify(row.get("name_en"))[:80])
        entity_id = self.entity(
            public_id, "organisation", state, "organisation", {"org_kind_code": row.get("kind")}
        )
        parent = self.resolve.organisation(row.get("parent")) if row.get("parent") else None
        if row.get("parent") and parent is None:
            self.warn(row, f"parent {row.get('parent')!r} is not known; left out", "parent")
        values = {
            **self.names(row),
            "short_name.en": row.get("short_name"),
            "org_kind_code": row.get("kind"),
            "parent_org_id": parent.public_id if parent else None,
            "government_level_code": row.get("gov_level"),
        }
        refs = self.claims(entity_id, state, values, self.when(row), row)
        self.project(
            "organisation_current",
            entity_id,
            public_id,
            state,
            {
                "org_kind_code": row.get("kind"),
                "name": self.lang_map(values),
                "short_name": {"en": row.get("short_name")} if row.get("short_name") else None,
                "parent_org_id": parent.id if parent else None,
                "government_level_code": row.get("gov_level"),
                "slug": text.slug_of(row.get("name_en"), public_id),
            },
            {"name": refs.get("name.en")},
        )
        return Done(entity_id, public_id)

    def _party_like(self, row: Row, kind: str) -> Done:
        short = row.get("short_name")
        found = self.resolve.party(short) if kind == "party" else self.resolve.front(short)
        if found is None:
            public_id = (
                ids.party(text.code(short)) if kind == "party" else ids.front(text.code(short))
            )
        else:
            public_id = found.public_id
        entity_id = self.entity(public_id, kind, "in", kind, {})
        values: dict[str, Any] = {**self.names(row), "short_name.en": short}
        if kind == "party":
            values |= {
                "recognition_code": row.get("recognition"),
                "colour_hex": _colour(row.get("colour")),
                "symbol.en": row.get("symbol_en"),
                f"symbol.{self.lang}": row.get("symbol_local"),
                "other_spellings": _split(row.get("other_spellings")),
            }
            if row.get("eci_abbreviation"):
                self.ledger.external_id(
                    entity_id, "in", "eci_party_abbreviation", row.get("eci_abbreviation")
                )
        refs = self.claims(entity_id, "in", values, self.when(row), row)
        columns: dict[str, Any] = {
            "name": self.lang_map(values),
            "short_name": {"en": short},
            "slug": text.slug_of(short, public_id),
        }
        if kind == "party":
            columns |= {
                "colour_hex": values["colour_hex"],
                "recognition_code": row.get("recognition"),
                "symbol": self.lang_map(values, "symbol") or None,
            }
        self.project(
            "party_current",
            entity_id,
            public_id,
            "in",
            columns,
            {"name": refs.get("name.en"), "short_name": refs.get("short_name.en")},
        )
        return Done(entity_id, public_id)

    def w_party(self, row: Row) -> Done:
        return self._party_like(row, "party")

    def w_front(self, row: Row) -> Done:
        return self._party_like(row, "front")

    def party_of(self, row: Row, column: str = "party") -> Ref | None:
        """None for an independent or a blank cell. An abbreviation not yet known is recorded
        as printed."""
        label = row.get(column)
        if label is None or name_key(label) in ("independent", "ind", "none"):
            return None
        found = self.resolve.party(label)
        if found is not None:
            return found
        public_id = ids.party(text.code(label))
        entity_id = self.entity(public_id, "party", "in", "party", {})
        refs = self.claims(entity_id, "in", {"short_name.en": label}, self.when(row), row)
        self.project(
            "party_current",
            entity_id,
            public_id,
            "in",
            {
                "name": {"en": label},
                "short_name": {"en": label},
                "slug": text.slug_of(label, public_id),
            },
            {"short_name": refs.get("short_name.en"), "name": refs.get("short_name.en")},
        )
        self.found.add(
            "info",
            row.tab,
            row.number,
            f"party {label!r} recorded from its abbreviation; add it on the Parties tab",
            column,
        )
        return Ref(entity_id, public_id, "party", label)

    def party_value(self, row: Row, party: Ref | None) -> str | None:
        """The party claim of a candidacy or term. A blank cell writes none: the party is then
        not on record, which is not the same as independent."""
        if party is not None:
            return party.public_id
        return None if row.get("party") is None else INDEPENDENT

    def w_front_member(self, row: Row) -> Done:
        front = self.resolve.front(row.get("front"))
        party = self.resolve.party(row.get("party"))
        if front is None or party is None:
            raise RowSkip(
                f"alliance {row.get('front')!r} or party {row.get('party')!r} is not known"
            )
        from_on = row.get("from_on").isoformat()
        public_id = ids.front_membership(front.public_id, party.public_id, from_on)
        entity_id = self.entity(
            public_id,
            "front_membership",
            "in",
            "front_membership",
            {"front_id": front.id, "party_id": party.id, "membership_key": from_on},
        )
        self.claims(
            entity_id,
            "in",
            {"from_on": row.get("from_on"), "to_on": row.get("to_on")},
            row.get("from_on"),
            row,
        )
        return Done(entity_id, public_id)

    def w_fund_scheme(self, row: Row) -> Done:
        code = text.code(str(row.get("scheme_code")))  # fund_scheme_current allows [a-z][a-z0-9_]*
        state = "in" if row.get("gov_level") == "national" else self.state
        public_id = ids.fund_scheme(state, code)
        entity_id = self.entity(
            public_id, "fund_scheme", state, "fund_scheme", {"scheme_code": code}
        )
        body = (
            self.resolve.organisation(row.get("administering_body"))
            if row.get("administering_body")
            else None
        )
        rules = self.sources.get(row.get("rules_source_ref") or "")
        values = {
            **self.names(row),
            "fund_group_code": row.get("fund_group"),
            "government_level_code": row.get("gov_level"),
            "administering_org_id": body.public_id if body else None,
            "administering_body_name.en": None if body else row.get("administering_body"),
        }
        refs = self.claims(entity_id, state, values, self.when(row), row)
        self.project(
            "fund_scheme_current",
            entity_id,
            public_id,
            state,
            {
                "scheme_code": code,
                "name": self.lang_map(values),
                "fund_group_code": row.get("fund_group"),
                "government_level_code": row.get("gov_level"),
                "administering_org_id": body.id if body else None,
                "rules_source_id": rules.id if rules else None,
            },
            {"name": refs.get("name.en"), "fund_group_code": refs.get("fund_group_code")},
        )
        return Done(entity_id, public_id, {"code": code})

    # ------------------------------------------------------------ places

    def w_seat(self, row: Row) -> Done:
        seat_type, number, year = (
            row.get("seat_type"),
            row.get("eci_number"),
            row.get("delimitation_year"),
        )
        public_id = ids.constituency(self.state, seat_type, year, number)
        entity_id = self.entity(
            public_id,
            "constituency",
            self.state,
            "constituency",
            {"seat_type_code": seat_type, "eci_number": number, "delimitation_year": year},
        )
        parent = None
        if seat_type == "ac" and row.get("parent_pc"):
            parent = self.seat(row, "parent_pc", ("pc",))
        districts = []
        for label in _split(row.get("districts")):
            found = self.resolve.district(label)
            if found is None:
                self.found.add(
                    "info",
                    row.tab,
                    row.number,
                    f"district {label!r} is not in the database yet; not linked",
                    "districts",
                )
            else:
                districts.append(found)
        values = {
            **self.names(row),
            "reservation_code": row.get("reservation"),
            "parent_pc_id": parent.public_id if parent else None,
            "district_ids": [d.public_id for d in districts],
        }
        refs = self.claims(entity_id, self.state, values, self.when(row), row)
        self.project(
            "place_current",
            entity_id,
            public_id,
            self.state,
            {
                "place_type_code": PLACE_ASSEMBLY if seat_type == "ac" else PLACE_LOK_SABHA,
                "name": self.lang_map(values),
                "slug": text.slug_of(row.get("name_en"), public_id),
                "eci_number": number,
                "seat_type_code": seat_type,
                "delimitation_year": year,
                "reservation_code": row.get("reservation"),
                "parent_pc_id": parent.id if parent else None,
                "district_ids": [d.id for d in districts] or None,
            },
            {"name": refs.get("name.en"), "reservation_code": refs.get("reservation_code")},
        )
        return Done(entity_id, public_id)

    def w_local_body(self, row: Row) -> Done:
        type_code, lgd = row.get("body_type"), str(row.get("lgd_code"))
        public_id = ids.local_body(self.state, type_code, lgd)
        entity_id = self.entity(
            public_id,
            "local_body",
            self.state,
            "local_body",
            {"type_code": type_code, "lgd_code": lgd},
        )
        if row.get("sec_code"):
            self.ledger.external_id(
                entity_id, self.state, "sec_local_body", str(row.get("sec_code"))
            )
        block = None
        if row.get("block_panchayat"):
            block = self.resolve.local_body(row.get("block_panchayat"))
            if block is None:
                self.warn(
                    row,
                    f"block panchayat {row.get('block_panchayat')!r} is not known; left out",
                    "block_panchayat",
                )
        values = {
            **self.names(row),
            "lgd_code": lgd,
            "block_panchayat_id": block.public_id if block else None,
        }
        refs = self.claims(entity_id, self.state, values, self.when(row), row)
        district = self.resolve.district(row.get("district"))
        if district is None:
            self.found.add(
                "info",
                row.tab,
                row.number,
                f"district {row.get('district')!r} is not in the database yet; not linked",
                "district",
            )
        else:
            link_public = ids.body_district(public_id, district.public_id)
            self.entity(
                link_public,
                "local_body_district",
                self.state,
                "local_body_district",
                {
                    "local_body_id": entity_id,
                    "district_id": district.id,
                    "assignment_key": "current",
                },
            )
        self.project(
            "place_current",
            entity_id,
            public_id,
            self.state,
            {
                "place_type_code": PLACE_LOCAL_BODY,
                "name": self.lang_map(values),
                "slug": text.slug_of(row.get("name_en"), public_id),
                "lgd_code": lgd,
                "local_body_type_code": type_code,
                "district_ids": [district.id] if district else None,
            },
            {"name": refs.get("name.en"), "lgd_code": refs.get("lgd_code")},
        )
        return Done(entity_id, public_id)

    def w_ward(self, row: Row) -> Done:
        body = self.local_body(row)
        year, number = row.get("delimitation_year"), row.get("ward_number")
        public_id = ids.ward(body.public_id, year, number)
        entity_id = self.entity(
            public_id,
            "ward",
            self.state,
            "ward",
            {"local_body_id": body.id, "delimitation_year": year, "ward_number": number},
        )
        values = {
            **self.names(row),
            "ward_number": number,
            "reservation_code": row.get("reservation"),
            "effective_from": row.get("effective_from"),
        }
        refs = self.claims(entity_id, self.state, values, self.when(row, "effective_from"), row)
        body_type = self.ledger.fetchone(
            "SELECT local_body_type_code FROM place_current WHERE entity_id = %s", (body.id,)
        )
        self.project(
            "place_current",
            entity_id,
            public_id,
            self.state,
            {
                "place_type_code": PLACE_WARD,
                "name": self.lang_map(values),
                "slug": f"ward-{number}",
                "ward_number": number,
                "delimitation_year": year,
                "local_body_id": body.id,
                "local_body_type_code": body_type[0] if body_type else None,
                "reservation_code": row.get("reservation"),
                "effective_from": row.get("effective_from"),
            },
            {"name": refs.get("name.en"), "ward_number": refs.get("ward_number")},
        )
        return Done(entity_id, public_id)

    def w_overlap(self, row: Row) -> Done:
        body = self.local_body(row)
        place = body
        if row.get("ward_number") is not None:
            ward, problem = self.resolve.ward(body, row.get("ward_number"))
            if ward is None:
                raise RowSkip(problem or "ward not known")
            place = ward
        seat = self.seat(row, "assembly_seat", ("ac",))
        public_id = ids.overlap(place.public_id, seat.public_id)
        entity_id = self.entity(
            public_id,
            "place_overlap",
            self.state,
            "place_overlap",
            {
                "place_id": place.id,
                "assembly_seat_id": seat.id,
                "mapping_key": f"delimitation-{seat.extra}",
            },
        )
        self.claims(
            entity_id,
            self.state,
            {
                "overlap_kind_code": row.get("overlap_kind"),
                "electors_in_part": row.get("electors_in_part"),
            },
            self.when(row),
            row,
            seat.id,
        )
        return Done(entity_id, public_id)

    # ------------------------------------------------------------ elections and terms

    def w_election(self, row: Row) -> Done:
        label, type_code = row.get("election"), row.get("election_type")
        stored_type, kind, seat_type = ELECTION_TYPES[type_code]
        if type_code.endswith("_bye"):
            seat = re.search(r"(?:AC|PC|ward)\s*(\d+)", label, re.IGNORECASE)
            kind = (
                f"{kind}-{seat.group(1)}" if seat else f"{kind}-{ids.key_hash(name_key(label))[:8]}"
            )
        state = "in" if type_code.startswith("lok_sabha") else self.state
        poll_on, count_on = row.get("poll_on"), row.get("count_on")
        public_id = ids.election(row.get("authority"), state, poll_on.strftime("%Y-%m"), kind)
        found = self.resolve.election(label)
        if found is not None and found.public_id != public_id:
            raise RowSkip(
                f"{label!r} is already recorded as {found.public_id}, with another poll month or "
                "type"
            )
        entity_id = self.entity(
            public_id,
            "election",
            state,
            "election",
            {"authority_code": row.get("authority"), "election_type_code": stored_type},
        )
        names = self.names(row, "election")
        refs = self.claims(
            entity_id,
            state,
            {**names, "poll_on": poll_on, "count_on": count_on},
            self.when(row, "count_on", "poll_on"),
            row,
        )
        self.project(
            "election_current",
            entity_id,
            public_id,
            state,
            {
                "name": self.lang_map(names),
                "authority_code": row.get("authority"),
                "election_type_code": stored_type,
                "election_year": poll_on.year,
                "poll_from": poll_on,
                "poll_to": poll_on,
                "count_on": count_on,
            },
            {"name": refs.get("name.en"), "count_on": refs.get("count_on")},
        )
        return Done(
            entity_id,
            public_id,
            {"seat_type": seat_type, "count_on": count_on, "year": poll_on.year},
        )

    def election(self, row: Row, column: str = "election") -> Ref:
        found = self.resolve.election(row.get(column))
        if found is None:
            raise RowSkip(f"election {row.get(column)!r} is not known: add it on the Elections tab")
        return found

    def w_house_term(self, row: Row) -> Done:
        body = row.get("body")
        if body == "local_council":
            place = self.local_body(row)
            state = self.state
        elif body == "lok_sabha":
            state = "in"
            public = ids.state("in")
            place = Ref(self.resolve.entity(public) or _missing(public), public, "state")
        else:
            state = self.state
            place = self.resolve.state_place()
        start, end = row.get("start_on"), row.get("end_on")
        election = self.election(row) if row.get("election") else None
        existing = self.ledger.fetchone(
            "SELECT term_key FROM legislature_term WHERE state_code = %s AND body_code = %s "
            "AND body_place_id = %s AND (term_key = %s OR term_key LIKE %s) ORDER BY term_key "
            "LIMIT 1",
            (
                state,
                body,
                place.id,
                str(election.extra[5]) if election else str(start.year),
                f"{start.year}-%",
            ),
        )
        if existing:
            term_key = str(existing[0])
        elif election is not None:
            term_key = str(election.extra[5])
        elif body == "local_council" and end is not None:
            term_key = f"{start.year}-{end.year}"
        else:
            term_key = str(start.year)
        public_id = ids.legislature_term(place.public_id, body, term_key)
        entity_id = self.entity(
            public_id,
            "legislature_term",
            state,
            "legislature_term",
            {"body_code": body, "body_place_id": place.id, "term_key": term_key},
        )
        front = self.resolve.front(row.get("ruling_front")) if row.get("ruling_front") else None
        values = {
            "name.en": row.get("term_label"),
            "start_on": start,
            "end_on": end,
            "seat_count": row.get("seat_count"),
            "election_id": election.public_id if election else None,
            "ruling_front_id": front.public_id if front else None,
        }
        self.claims(entity_id, state, values, start, row)
        return Done(entity_id, public_id, {"term_key": term_key, "election": election})

    def w_seat_result(self, row: Row) -> Done:
        election = self.election(row)
        etype = election.extra[4]
        if etype.startswith("lb"):
            place = self.place(row.get("seat"), row.get("ward_number"))
        else:
            place = self.seat(row, "seat", ("pc",) if etype.startswith("pc") else ("ac",))
        public_id = ids.contest(election.public_id, place.public_id)
        entity_id = self.entity(
            public_id,
            "contest",
            self.state,
            "contest",
            {"election_id": election.id, "seat_id": place.id},
        )
        values = {
            "electors": row.get("electors"),
            "nota_votes": row.get("nota_votes"),
            "rejected_votes": row.get("rejected_votes"),
            "tendered_votes": row.get("tendered_votes"),
            "total_votes_polled": row.get("stated_total_polled"),
        }
        self.claims(
            entity_id, self.state, values, election.extra[6] or self.when(row), row, place.id
        )
        return Done(entity_id, public_id, {"election": election, "place": place})

    def w_candidate(self, row: Row) -> Done:
        contest = self.ref_row("Seat results", row.get("contest_ref"))
        election: Ref = contest.extra["election"]
        place: Ref = contest.extra["place"]
        when = election.extra[6] or self.when(row)
        person_id, person_public = self._candidate_person(row, contest, place)
        public_id = ids.candidacy(contest.public_id, person_public)
        entity_id = self.entity(
            public_id,
            "candidacy",
            self.state,
            "candidacy",
            {"contest_id": contest.entity_id, "person_id": person_id},
        )
        party = self.party_of(row)
        values = {
            "name_on_ballot": row.get("ballot_name_en"),
            "honorific": row.get("title"),
            "party_id": self.party_value(row, party),
            "symbol.en": row.get("symbol"),
            "age_at_election": row.get("age"),
            "category": row.get("category"),
            "votes_evm": row.get("votes_evm"),
            "votes_postal": row.get("votes_postal"),
            "votes_total": row.get("stated_votes_total"),
        }
        self.claims(entity_id, self.state, values, when, row, place.id)
        person = {**self.names(row, "ballot_name_en"), "gender_code": row.get("gender")}
        person["name.en"] = text.person_name(row.get("ballot_name_en"))
        self.claims(person_id, self.state, person, when, row)
        self.person_projection(person_id, person_public)
        return Done(entity_id, public_id, {"person": (person_id, person_public)})

    def _candidate_person(self, row: Row, contest: Done, place: Ref) -> tuple[UUID, str]:
        name = row.get("ballot_name_en")
        seat = f"{place.kind}-{place.public_id.rsplit(':', 1)[-1]}"
        key = f"{seat}:{name_key(text.person_name(name))}"
        raw_key = f"{seat}:{name_key(name)}"
        found = self.ledger.find_external(
            self.state, "eci_result_row", key, scope=contest.public_id
        ) or self.ledger.find_external(
            self.state, "eci_result_row", raw_key, scope=contest.public_id
        )
        if found is None and self._one_candidate_named(row, name):
            # The same candidacy loaded earlier under another key, such as a key that kept a
            # title in the name ("Advocate A.m.ariff"): the one candidate of this name on this
            # same ballot. Two of one name on the ballot (namesakes) never match this way.
            same = self.resolve.candidacy_named(contest.entity_id, name)
            found = same[2] if same else None
            if found is None and self._one_candidate_named(row, name, dropped=True):
                found = self._elected_holder(contest, place, name)
        # A candidacy row carries no father's name, so it is never matched to a person
        # recorded elsewhere (CLAUDE.md: name + father's name + age + district, else the merge
        # queue). The steps above only find this same candidacy again, or the member whose own
        # term this contest filled.
        if found is None:
            found = self._mint_or_queue(row, name, place.id)[0]
        self.ledger.external_id(found, self.state, "eci_result_row", key, scope=contest.public_id)
        return found, self._public(found)

    def _elected_holder(self, contest: Done, place: Ref, name: str) -> UUID | None:
        """The member of this name whose term this contest filled, when the member was loaded
        before the results: the same rule as _elected_candidate, the other way round."""
        by_election = str(contest.extra["election"].extra[4]).endswith("_bye")
        self.ledger.cursor.execute(
            "SELECT DISTINCT c.person_id, c.start_on FROM office_term_current c "
            "JOIN post p ON p.id = c.post_id WHERE p.place_id = %s "
            "AND p.role_code IN ('mla', 'mp', 'ward_member', 'councillor') "
            "AND c.start_kind_code = %s",
            (place.id, "by_election" if by_election else "elected"),
        )
        held = [(UUID(str(person)), start) for person, start in self.ledger.cursor.fetchall()]
        key = name_key(text.person_name(name))
        found = {
            self.resolve.kept_person(person)
            for person, start in held
            if start is not None
            and self._named(person, key)
            and self._filled_by(place, start) == contest.entity_id
        }
        return found.pop() if len(found) == 1 else None

    def _one_candidate_named(self, row: Row, name: str, dropped: bool = False) -> bool:
        """True when no other Candidates row of this contest has the same name. With
        `dropped`, a row left out of this load counts too: it can be a namesake."""
        key = name_key(text.person_name(name))
        return (
            sum(
                1
                for other in self.found.rows.get("Candidates", [])
                if (dropped or not other.skipped)
                and other.get("contest_ref") == row.get("contest_ref")
                and name_key(text.person_name(other.get("ballot_name_en") or "")) == key
            )
            == 1
        )

    def _public(self, entity_id: UUID) -> str:
        return str(
            self.ledger.fetch_required("SELECT public_id FROM entity WHERE id = %s", (entity_id,))[
                0
            ]
        )

    def _at_place(self, ids_: list[UUID], place_id: UUID) -> list[UUID]:
        """Those of these people who contested or held a post at this place already. Only a
        signal for the merge queue: a name and a place never decide who someone is."""
        self.ledger.cursor.execute(
            "SELECT DISTINCT person_id FROM ("
            " SELECT cd.person_id FROM candidacy cd JOIN contest c ON c.id = cd.contest_id "
            " WHERE c.seat_id = %s AND cd.person_id = ANY(%s) "
            " UNION SELECT t.person_id FROM office_term t JOIN post p ON p.id = t.post_id "
            " WHERE p.place_id = %s AND t.person_id = ANY(%s)) x",
            (place_id, ids_, place_id, ids_),
        )
        return [UUID(str(r[0])) for r in self.ledger.cursor.fetchall()]

    def _mint_or_queue(self, row: Row, name: str, place_id: UUID | None) -> tuple[UUID, str]:
        person_id, public_id = self.ledger.mint_person(self.state)
        named = [p[0] for p in self.resolve.people_named(name)]
        locally = [
            p[0] for p in self.resolve.people_named_locally(row.get("name_local"), self.lang)
        ]
        same = [p for p in dict.fromkeys([*named, *locally]) if p != person_id]
        if same:
            here = self._at_place(same, place_id) if place_id else []
            signals = [
                *(["same_name"] if named else []),
                *(["same_local_name"] if locally else []),
                *(["same_place"] if here else []),
            ]
            self.warn(
                row,
                f"{name!r} has the same name as {len(same)} person(s) already recorded"
                + (" at this place" if here else "")
                + "; kept apart and sent to the merge queue for an editor",
            )
            self._queue_merge(row, [person_id, *same], signals)
        return person_id, public_id

    def _queue_merge(self, row: Row, people: list[UUID], signals: list[str]) -> None:
        if not self.audit or self.result.batch_id is None:
            return
        self._audit_row(row.tab, row, None, "matching")
        import_row = self.ledger.fetch_required(
            "SELECT id FROM import_row WHERE batch_id = %s AND row_key = %s",
            (self.result.batch_id, f"{row.tab}!{row.key}"),
        )
        exists = self.ledger.fetchone(
            "SELECT 1 FROM merge_queue_item WHERE import_row_id = %s AND workflow_state_code = "
            "'open'",
            (import_row[0],),
        )
        if exists is None:
            self.ledger.cursor.execute(
                "INSERT INTO merge_queue_item (import_row_id, candidate_person_ids, "
                "match_signal_codes, workflow_state_code) VALUES (%s, %s, %s, 'open')",
                (import_row[0], people, signals),
            )
            self.ledger.note("possible_duplicate", people[0], [str(p) for p in people[1:]])

    def w_representative(self, row: Row) -> Done:
        post = row.get("post")
        if post in SEAT_POSTS:
            place = self.seat(row, "place", (SEAT_POSTS[post],))
        elif post in STATE_POSTS:
            place = self.resolve.state_place()
        else:
            place = self.place(
                row.get("place"), row.get("ward_number") if post in WARD_POST_CODES else None
            )
        term = self.done.get(("House terms", str(row.get("legislature_term_ref"))))
        start = row.get("start_on")
        term_key = term.extra["term_key"] if term else str(start.year)
        if START_KINDS.get(row.get("start_kind") or "") == "by_election":
            # A by-election fills the seat for the rest of the House term: a second holder in
            # the same House term, keyed by the year they took the seat (as load_workbook does).
            term_key = str(start.year)
        name = row.get("name_en")
        post_key = (
            text.slugify(row.get("portfolio"))[:80]
            if post == "minister" and row.get("portfolio")
            else ""
        )
        person_id, person_public = self._office_person(row, place, post, post_key, term_key, start)
        if post in STATE_POSTS:
            existing_post = self.ledger.fetchone(
                "SELECT p.id, e.public_id FROM office_term t JOIN post p ON p.id = t.post_id "
                "JOIN entity e ON e.id = p.id WHERE p.place_id = %s AND p.role_code = %s "
                "AND t.person_id = %s AND t.term_key = %s LIMIT 1",
                (place.id, post, person_id, term_key),
            )
        else:
            existing_post = None
        if existing_post:
            post_id, post_public = UUID(str(existing_post[0])), str(existing_post[1])
        else:
            post_public = ids.post(place.public_id, post, post_key)
            post_id = self.entity(
                post_public,
                "post",
                self.state,
                "post",
                {"place_id": place.id, "role_code": post, "post_key": post_key},
            )
        terms = self.resolve.office_terms(post_id)
        held = self._own_term(terms, term_key, start, {self.resolve.kept_person(person_id)})
        if held is not None:
            term_public, term_key = held.public_id, held.term_key
            person_id, person_public = held.person_id, self._public(held.person_id)
        else:
            sitting = next(
                (t for t in terms if self._still_held(t, term_key, start, row.get("end_on"))), None
            )
            if sitting is not None:
                raise RowSkip(
                    f"this post is already held by {self.resolve.person_name(sitting.kept_id)!r} "
                    f"in term {term_key}; the row names {name!r} (check the term start, or "
                    "correct the earlier record)"
                )
            # A successor in the same term is keyed by the day they took over; the first
            # holder keeps the term's own key.
            taken = {t.term_key for t in terms}
            free = [term_key, f"{term_key}@{start.isoformat()}"]
            free += [f"{free[1]}-{n}" for n in range(2, len(taken) + 3)]
            term_key = next(k for k in free if k not in taken)
            term_public = ids.office_term(post_public, term_key)
        term_id = self.entity(
            term_public,
            "office_term",
            self.state,
            "office_term",
            {"post_id": post_id, "person_id": person_id, "term_key": term_key},
        )
        party = self.party_of(row)
        portfolio = row.get("portfolio")
        if post in SEAT_POSTS and text.government_role(portfolio):
            self.warn(
                row,
                f"{portfolio!r} is a government office, not part of the seat: left out here; "
                "add a row for that post",
                "portfolio",
            )
            portfolio = None
        start_kind = START_KINDS.get(row.get("start_kind") or "") if row.get("start_kind") else None
        values = {
            "person_id": person_public,
            "party_id": self.party_value(row, party),
            "start_on": start,
            "end_on": row.get("end_on"),
            "start_kind_code": start_kind,
            "end_kind_code": row.get("end_kind"),
            "portfolio.en": portfolio,
            "age_at_start": row.get("age"),
        }
        refs = self.claims(term_id, self.state, values, start, row, place.id)
        self.claims(
            person_id,
            self.state,
            {**self.names(row), "honorific": row.get("title"), "gender_code": row.get("gender")},
            start,
            row,
        )
        self.person_projection(person_id, person_public)
        legislature = term.entity_id if term else None
        self.project(
            "office_term_current",
            term_id,
            term_public,
            self.state,
            {
                "post_id": post_id,
                "person_id": person_id,
                "place_id": place.id,
                "party_id": party.id if party else None,
                "start_on": start,
                "end_on": row.get("end_on"),
                "start_kind_code": start_kind,
                "end_kind_code": row.get("end_kind"),
                "portfolio": {"en": portfolio} if portfolio else None,
                "legislature_term_id": legislature,
            },
            {
                "person": refs.get("person_id"),
                "party": refs.get("party_id"),
                "start_on": refs.get("start_on"),
                "portfolio": refs.get("portfolio.en"),
            },
        )
        if post in SEAT_POSTS and start_kind in ("elected", "by_election"):
            self._declare_winner(row, place, person_id, term)
        return Done(person_id, person_public, {"term": term_id, "place": place})

    def _office_person(
        self, row: Row, place: Ref, post: str, post_key: str, term_key: str, start: date
    ) -> tuple[UUID, str]:
        """Who a Representatives row names. Never by name and place alone (CLAUDE.md person
        matching): only by an office record that already names them, or the full rule."""
        name = row.get("name_en")
        key = name_key(text.person_name(name))
        # 1. This post's holder in this term: the same office term, found again on a re-upload.
        post_id = self.resolve.entity(ids.post(place.public_id, post, post_key))
        terms = self.resolve.office_terms(post_id) if post_id else []
        named = {t.kept_id for t in terms if self._named(t.kept_id, key)}
        holder = self._own_term(terms, term_key, start, named)
        found = holder.person_id if holder else None
        seat = place
        if found is None and post in STATE_POSTS:
            # 2. A minister: the member who holds the seat in the place column on that date
            # (one holder at a time), when the names agree.
            seat_ref, _ = self.resolve.seat(row.get("place"), ("ac", "pc"))
            if seat_ref is not None:
                seat = seat_ref
                found = self._seat_holder(seat, start, key)
        elif found is None and START_KINDS.get(row.get("start_kind") or "") in (
            "elected",
            "by_election",
        ):
            # 3. Elected: the candidate of this name in the contest that filled the seat.
            found = self._elected_candidate(place, start, name)
        if found is None:
            # 4. The full rule: name + father's name + age within 2 years + district.
            found = self._match_by_rule(row, key, seat, start)
        person = (found, self._public(found)) if found else self._mint_or_queue(row, name, seat.id)
        self._keep_match_input(row, person[0], seat, start, None)
        return person

    def _own_term(
        self, terms: list[HeldTerm], term_key: str, start: date, people: set[UUID]
    ) -> HeldTerm | None:
        """The term of one of these people that a row is about: the one starting that day, else
        theirs in the same House term, unless it had ended by then (they left and came back).
        A term staff withdrew is still theirs: a reload never brings it back as a new one."""
        same = [t for t in terms if t.kept_id in people and t.same_term(term_key, start)]
        same.sort(key=lambda t: (t.withdrawn, t.start_on != start))
        return next((t for t in same if t.start_on == start or not t.ended_by(start)), None)

    @staticmethod
    def _still_held(term: HeldTerm, term_key: str, start: date, end: date | None) -> bool:
        """Whether someone else's term leaves no room for one from `start` to `end`."""
        before = end is not None and term.start_on is not None and end <= term.start_on
        return (
            not term.withdrawn
            and term.same_term(term_key, start)
            and not term.ended_by(start)
            and not before
        )

    def _named(self, person_id: UUID, key: str) -> bool:
        return key in self.resolve.person_name_keys(person_id)

    def _seat_holder(self, seat: Ref, on: date, key: str) -> UUID | None:
        rows = self.ledger.cursor
        rows.execute(
            "SELECT DISTINCT c.person_id FROM office_term_current c "
            "JOIN post p ON p.id = c.post_id "
            "WHERE p.place_id = %s AND p.role_code IN ('mla', 'mp') AND c.start_on <= %s "
            "AND (c.end_on IS NULL OR c.end_on >= %s)",
            (seat.id, on, on),
        )
        holders = [UUID(str(r[0])) for r in rows.fetchall()]
        named = [h for h in holders if self._named(h, key)]
        return named[0] if len(named) == 1 else None

    def _elected_candidate(self, seat: Ref, start: date, name: str) -> UUID | None:
        """The one candidate of this name in the latest contest at this seat counted on or
        before the start date. Two namesakes in that contest: none (an editor decides)."""
        contest = self._filled_by(seat, start)
        found = self.resolve.candidacy_named(contest, name) if contest else None
        return found[2] if found else None

    def _filled_by(self, seat: Ref, start: date) -> UUID | None:
        """The contest that filled a seat: the latest one counted on or before the term start."""
        contest = self.ledger.fetchone(
            "SELECT c.id FROM contest c JOIN election_current e ON e.entity_id = c.election_id "
            "WHERE c.seat_id = %s AND (e.count_on IS NULL OR e.count_on <= %s) "
            "ORDER BY e.count_on DESC NULLS LAST LIMIT 1",
            (seat.id, start),
        )
        return UUID(str(contest[0])) if contest else None

    def _match_by_rule(self, row: Row, key: str, place: Ref, on: date) -> UUID | None:
        relative, age = row.get("relative_name"), row.get("age")
        district = self._district_of(place)
        if not relative or age is None or district is None:
            return None
        same = [p[0] for p in self.resolve.people_named(row.get("name_en"))]
        if not same:
            return None
        self.ledger.cursor.execute(
            "SELECT person_id, age_value, age_as_of FROM person_match_input "
            "WHERE person_id = ANY(%s) AND relative_name_normalised = %s AND district_id = %s",
            (same, name_key(relative), district),
        )
        matched = {
            UUID(str(person))
            for person, then_age, then_on in self.ledger.cursor.fetchall()
            if abs(then_age + (on - then_on).days / 365.25 - age) <= 2
        }
        return matched.pop() if len(matched) == 1 else None

    def _district_of(self, place: Ref) -> UUID | None:
        found = self.ledger.fetchone(
            "SELECT district_ids[1] FROM place_current WHERE entity_id = %s", (place.id,)
        )
        return UUID(str(found[0])) if found and found[0] else None

    def _keep_match_input(
        self, row: Row, person_id: UUID, place: Ref, on: date, affidavit_id: UUID | None
    ) -> None:
        """The relative's name and age, kept only to tell people apart later; never
        published. Needs a district (the matching rule is name + father's name + age +
        district)."""
        relative, age = row.get("relative_name"), row.get("age")
        if not relative or age is None:
            return
        district = self._district_of(place)
        if district is None:
            self.found.add(
                "info",
                row.tab,
                row.number,
                "relative's name not kept: the place has no district on record",
                "relative_name",
            )
            return
        self.ledger.cursor.execute(
            "INSERT INTO person_match_input (person_id, affidavit_id, relation_kind_code, "
            "relative_name, relative_name_normalised, age_value, age_as_of, district_id, "
            "source_record_id, source_locator) "
            "SELECT %s, %s, 'relative', %s, %s, %s, %s, %s, %s, %s "
            "WHERE NOT EXISTS (SELECT 1 FROM person_match_input WHERE person_id = %s "
            "AND relative_name_normalised = %s AND age_as_of = %s)",
            (
                person_id,
                affidavit_id,
                relative,
                name_key(relative),
                age,
                on,
                district,
                self.src(row).id,
                json.dumps(row.locator),
                person_id,
                name_key(relative),
                on,
            ),
        )

    def _declare_winner(self, row: Row, place: Ref, person_id: UUID, term: Done | None) -> None:
        """The official member list names who holds the seat after an election: record that
        candidacy's result as won, cited to that list (the winner is never typed or
        worked out from votes)."""
        election = term.extra.get("election") if term else None
        # A House term names the general election that formed it. A by-election winner stood in
        # the seat's by-election instead, so that is the only kind of contest to look in.
        by_election = START_KINDS.get(row.get("start_kind") or "") == "by_election"
        if by_election:
            election = None
        self.ledger.cursor.execute(
            "SELECT cd.id, e.count_on FROM candidacy cd JOIN contest c ON c.id = cd.contest_id "
            "JOIN election_current e ON e.entity_id = c.election_id "
            "WHERE c.seat_id = %s AND cd.person_id = %s AND (%s::uuid IS NULL OR c.election_id = "
            "%s::uuid) AND (NOT %s OR e.election_type_code = ANY(%s)) "
            "AND (e.count_on IS NULL OR e.count_on <= %s) ORDER BY e.count_on DESC NULLS LAST "
            "LIMIT 1",
            (
                place.id,
                person_id,
                election.id if election else None,
                election.id if election else None,
                by_election,
                ["ac_bye", "pc_bye"],
                row.get("start_on"),
            ),
        )
        found = self.ledger.cursor.fetchone()
        if found is None:
            self.found.add(
                "info",
                row.tab,
                row.number,
                "no candidate row for this member in the election; the result is not marked won",
            )
            return
        self.claims(
            UUID(str(found[0])),
            self.state,
            {"result": "won"},
            found[1] or row.get("start_on"),
            row,
            place.id,
        )

    def w_committee_role(self, row: Row) -> Done:
        holder = self.ref_row("Representatives", row.get("office_holder_ref"))
        body = self.local_body(row)
        role = f"standing_committee_{row.get('role')}"
        post_public = ids.post(body.public_id, role, row.get("committee"))
        post_id = self.entity(
            post_public,
            "post",
            self.state,
            "post",
            {"place_id": body.id, "role_code": role, "post_key": row.get("committee")},
        )
        start = row.get("start_on")
        term_key = (
            start.isoformat()
            if row.get("role") == "chairperson"
            else f"{start.isoformat()}#{holder.public_id.rsplit(':', 1)[-1]}"
        )
        term_public = ids.office_term(post_public, term_key)
        term_id = self.entity(
            term_public,
            "office_term",
            self.state,
            "office_term",
            {"post_id": post_id, "person_id": holder.entity_id, "term_key": term_key},
        )
        refs = self.claims(
            term_id,
            self.state,
            {"person_id": holder.public_id, "start_on": start, "end_on": row.get("end_on")},
            start,
            row,
            body.id,
        )
        self.project(
            "office_term_current",
            term_id,
            term_public,
            self.state,
            {
                "post_id": post_id,
                "person_id": holder.entity_id,
                "place_id": body.id,
                "start_on": start,
                "end_on": row.get("end_on"),
            },
            {"person": refs.get("person_id"), "start_on": refs.get("start_on")},
        )
        return Done(term_id, term_public)

    def w_profile_link(self, row: Row) -> Done:
        holder = self.ref_row("Representatives", row.get("office_holder_ref"))
        link_key = ids.key_hash(row.get("url"))[:12]
        public_id = ids.person_link(holder.public_id, row.get("link_type"), link_key)
        entity_id = self.entity(
            public_id,
            "person_link",
            self.state,
            "person_link",
            {
                "person_id": holder.entity_id,
                "link_kind_code": row.get("link_type"),
                "link_key": link_key,
            },
        )
        self.claims(
            entity_id,
            self.state,
            {"url": row.get("url"), "link_kind_code": row.get("link_type")},
            self.when(row),
            row,
        )
        self.person_projection(holder.entity_id, holder.public_id)
        return Done(entity_id, public_id)

    def person_projection(self, person_id: UUID, public_id: str) -> None:
        """person_current from the claims shown (the shared projector)."""
        Projector(self.ledger).rebuild(person_id)

    # ------------------------------------------------------------ affidavits

    def w_affidavit(self, row: Row) -> Done:
        election = self.election(row)
        etype = election.extra[4]
        if etype.startswith("lb"):
            place = self.place(row.get("seat"), row.get("ward_number"))
        else:
            place = self.seat(row, "seat", ("pc",) if etype.startswith("pc") else ("ac",))
        contest = self.resolve.entity(ids.contest(election.public_id, place.public_id))
        if contest is None:
            raise RowSkip(
                "no result is recorded for this seat in this election: add it on Seat results"
            )
        candidacy = self.resolve.candidacy_declared(
            contest, row.get("name_in_declaration"), row.get("age")
        ) or self.resolve.candidacy_titled(
            contest, self._source_titles.get(row.get("source_ref") or ""), row.get("age")
        )
        if candidacy is None:
            raise RowSkip(
                f"no single candidate named {row.get('name_in_declaration')!r} in this contest"
            )
        filing_key = row.get("filed_on").isoformat() if row.get("filed_on") else "undated"
        public_id = ids.affidavit(candidacy[1], filing_key)
        entity_id = self.entity(
            public_id,
            "affidavit",
            self.state,
            "affidavit",
            {"candidacy_id": candidacy[0], "filing_key": filing_key},
        )
        values = {
            "name_in_affidavit": row.get("name_in_declaration"),
            "filed_on": row.get("filed_on"),
            "age_at_filing": row.get("age"),
            "occupation.en": row.get("occupation"),
            "highest_education_code": row.get("highest_education"),
            "declared_case_count": row.get("pending_cases_stated"),
            "declared_conviction_count": row.get("convictions_stated"),
        }
        refs = self.claims(entity_id, self.state, values, self.when(row, "filed_on"), row, place.id)
        if row.get("relative_name"):
            self._keep_match_input(
                row, candidacy[2], place, row.get("filed_on") or self.today, entity_id
            )
        self._keep_birth_date(row, self.resolve.kept_person(candidacy[2]))
        source = self.src(row)
        self.project(
            "affidavit_current",
            entity_id,
            public_id,
            self.state,
            {
                "candidacy_id": candidacy[0],
                "filed_on": row.get("filed_on"),
                "source_record_id": source.id,
                "age_at_filing": row.get("age"),
                "occupation": {"en": row.get("occupation")} if row.get("occupation") else None,
                "name_in_affidavit": row.get("name_in_declaration"),
                "declared_case_count": row.get("pending_cases_stated"),
                "declared_conviction_count": row.get("convictions_stated"),
            },
            {
                k: refs.get(k)
                for k in ("filed_on", "declared_case_count", "declared_conviction_count")
                if k in refs
            },
        )
        return Done(entity_id, public_id, {"place": place})

    def _keep_birth_date(self, row: Row, person_id: UUID) -> None:
        """An MP's or MLA's date of birth: a staff-only claim on the person, cited to the
        official profile the row names, else to the affidavit (pap/ingest/birth_date.py)."""
        born = row.get(birth_date.FIELD)
        if born is None:
            return
        if not birth_date.holds_seat(self.ledger, person_id):
            message = "a date of birth is kept only for MPs and MLAs; left out"
            self.warn(row, message, birth_date.FIELD)
            return
        source = self.sources.get(row.get(BIRTH_SOURCE) or "") or self.src(row)
        if not birth_date.accepts(self.ledger, person_id, source.id):
            message = (
                "a date of birth is kept only from the person's affidavit (Form 26) or a member "
                "profile on sansad.in or niyamasabha.org; left out"
            )
            self.warn(row, message, birth_date.FIELD)
            return
        when = self.when(row, "filed_on")
        self.claims(person_id, self.state, {birth_date.FIELD: born}, when, row)

    def _affidavit_line(
        self, row: Row, part: str, table: str, line_key: str, values: dict[str, Any]
    ) -> Done:
        affidavit = self.ref_row("Affidavits", row.get("declaration_ref"))
        public_id = ids.affidavit_line(affidavit.public_id, part, line_key)
        entity_id = self.entity(
            public_id,
            table,
            self.state,
            table,
            {"affidavit_id": affidavit.entity_id, "line_key": line_key},
        )
        place = affidavit.extra["place"]
        self.claims(entity_id, self.state, values, self.when(row), row, place.id)
        return Done(entity_id, public_id)

    def w_education(self, row: Row) -> Done:
        key = ids.key_hash(
            name_key(row.get("qualification")), name_key(row.get("institution")), row.get("year")
        )[:12]
        return self._affidavit_line(
            row,
            "education",
            "affidavit_education",
            key,
            {
                "qualification.en": row.get("qualification"),
                "institution.en": row.get("institution"),
                "year": row.get("year"),
            },
        )

    def w_asset(self, row: Row) -> Done:
        key = f"{text.slugify(row.get('line_key'))}:{row.get('owner')}"
        return self._affidavit_line(
            row,
            "asset",
            "affidavit_asset",
            key,
            {
                "asset_kind_code": row.get("asset_kind"),
                "asset_type_code": row.get("asset_type"),
                "owner_code": row.get("owner"),
                "amount_paise": row.get("amount"),
                "description.en": row.get("description"),
                "is_subtotal": row.get("is_subtotal"),
            },
        )

    def w_liability(self, row: Row) -> Done:
        key = f"{text.slugify(row.get('line_key'))}:{row.get('owner')}"
        return self._affidavit_line(
            row,
            "liability",
            "affidavit_liability",
            key,
            {
                "liability_type_code": row.get("liability_type"),
                "owner_code": row.get("owner"),
                "amount_paise": row.get("amount"),
                "description.en": row.get("description"),
            },
        )

    def _case_key(self, row: Row, affidavit_id: str) -> str:
        """The key of a numbered case inside one declaration. A second case with the same
        number (another police station or court) has that place in its key."""
        number = text.slugify(row.get("case_number"))[:80]
        where = [text.slugify(row.get(f)) for f in ("police_station", "court") if row.get(f)]
        if not where:
            return number
        own_key = "-".join([number[:40], *where])[:80]
        if self.resolve.entity(ids.affidavit_line(affidavit_id, "case", own_key)) is not None:
            return own_key
        first = self._cases.setdefault((affidavit_id, number), row)
        return own_key if is_another_case(row, first) else number

    def _renumbered_case(self, row: Row, affidavit_id: str) -> str | None:
        """The key of the case this row loaded before, when only its number was corrected on
        the sheet: that record takes the new number, so the person does not get a second case.

        Another sheet may use the same row key, so the source and the sections must be the
        same too, and the police station and court must not differ. A case that another row of
        the file still names keeps its own record."""
        was = self._was(row)
        if was is None or was[1] != self.src(row).id:
            return None
        prefix = ids.affidavit_line(affidavit_id, "case", "")
        public_id = self._public(was[0])
        if not public_id.startswith(prefix) or self._shown(was[0], WITHDRAWN) == "true":
            return None
        number = self._shown(was[0], "case_number")
        kept = any(
            other is not row
            and other.get("declaration_ref") == row.get("declaration_ref")
            and text.slugify(other.get("case_number")) == text.slugify(number)
            for other in self.found.ok("Criminal cases")
            if number and other.get("case_number")
        )
        moved = any(
            row.get(column) and shown and name_key(row.get(column)) != name_key(shown)
            for column, shown in (
                ("police_station", self._shown(was[0], "police_station.en")),
                ("court", self._shown(was[0], "court.en")),
            )
        )
        sections = self._shown(was[0], "sections")
        same = bool(sections) and name_key(sections) == name_key(row.get("sections"))
        if same and not kept and not moved:
            return public_id.removeprefix(prefix)
        if not kept:
            self.warn(
                row,
                f"this row was loaded before as case {number!r} and other details changed too; "
                "added as a new case: withdraw the old one if it is the same case",
                "case_number",
            )
        return None

    def w_case(self, row: Row) -> Done:
        # A case whose number could not be read is known by its row, and stays that record
        # when the number is filled in later.
        affidavit = self.ref_row("Affidavits", row.get("declaration_ref"))
        line_key = f"row-{text.slugify(row.key)}"
        if row.get("case_number") and (
            self.resolve.entity(ids.affidavit_line(affidavit.public_id, "case", line_key)) is None
        ):
            line_key = self._case_key(row, affidavit.public_id)
            known = ids.affidavit_line(affidavit.public_id, "case", line_key)
            if self.resolve.entity(known) is None:
                line_key = self._renumbered_case(row, affidavit.public_id) or line_key
        return self._affidavit_line(
            row,
            "case",
            "affidavit_case",
            line_key,
            {
                "case_number": row.get("case_number"),
                "court.en": row.get("court"),
                "police_station.en": row.get("police_station"),
                "sections": row.get("sections"),
                "declared_status_code": row.get("declared_status"),
                "convicted": row.get("convicted"),
                "sentence.en": row.get("sentence"),
            },
        )

    def w_case_check(self, row: Row) -> Done:
        case = self.ref_row("Criminal cases", row.get("case_ref"))
        values = {
            "court_status_code": row.get("current_status"),
            "status_checked_on": row.get("checked_on"),
            "next_hearing_on": row.get("next_hearing_on"),
            "judgment_on": row.get("judgment_on"),
        }
        self.claims(case.entity_id, self.state, values, row.get("checked_on"), row)
        return Done(case.entity_id, case.public_id)

    # ------------------------------------------------------------ works and money

    def scheme(self, row: Row, column: str = "fund_scheme") -> Ref:
        found = self.resolve.fund_scheme(row.get(column))
        if found is None:
            raise RowSkip(
                f"fund scheme {row.get(column)!r} is not known: add it on the Fund schemes tab"
            )
        return found

    def w_work(self, row: Row) -> Done:
        scheme = self.scheme(row)
        seat = self.seat(row, "assembly_seat", ("ac",)) if row.get("assembly_seat") else None
        order = row.get("order_reference")
        # Identity from keys a correction never changes: the official order number, else the
        # row's own key (never reused on the sheet). A corrected title, year or amount then
        # supersedes the old value on the same work instead of making a second work.
        # A work first recorded without a seat keeps that key when its seat is filled in later,
        # and one whose seat is corrected is found by the row that loaded it before.
        # Works sanctioned by one order each have a row: the first keeps the order's own ID.
        by_row = [
            ids.work(self.state, str(scheme.extra), f"row-{ids.key_hash(place, row.key)}")
            for place in ([seat.public_id] if seat else []) + ["no-seat"]
        ]
        known = next((key for key in by_row if self.resolve.entity(key) is not None), None)
        if known is not None:  # the work was first recorded before it had an order number
            public_id = known
        elif order:
            public_id = self._ordered_work(row, scheme, str(order))
        else:
            public_id = self._work_of_row(row, scheme) or by_row[0]
        entity_id = self.entity(public_id, "work", self.state, "work", {})
        if order:
            self.ledger.external_id(
                entity_id, self.state, "work_order_reference", str(order), scope=scheme.public_id
            )
        values = {
            **self.names(row, "title_en", "title_local", "title"),
            "scheme_id": scheme.public_id,
            "sanction_financial_year_start": row.get("sanction_fy"),
            "location_description.en": row.get("location"),
            "project_reference": order,
            "implementing_office_name.en": row.get("implementing_office"),
            "proposed_by_name": row.get("proposed_by"),
            "proposed_by_person_id": self._proposer(row, entity_id),
            "recommended_on": row.get("recommended_on"),
            "category_code": row.get("work_category"),
            "is_multi_seat": row.get("is_multi_seat"),
        }
        refs = self.claims(
            entity_id, self.state, values, self.when(row), row, seat.id if seat else None
        )
        places = [seat] if seat else []
        unknown = False
        if row.get("local_body"):
            body = self.resolve.local_body(row.get("local_body"))
            if body is None:
                unknown = True
                self.warn(
                    row,
                    f"local body {row.get('local_body')!r} is not known; not linked",
                    "local_body",
                )
            else:
                places.append(body)
                for number in row.get("ward_numbers") or []:
                    ward, problem = self.resolve.ward(body, number)
                    if ward is None:
                        unknown = True
                        self.warn(row, f"{problem}; not linked", "ward_numbers")
                    else:
                        places.append(ward)
        self._drop_old_places(row, entity_id, {p.id for p in places}, bodies_known=not unknown)
        self._place_not_stated(row, entity_id, placed=bool(places))
        for place in places:
            link = ids.work_place(public_id, place.public_id)
            self.entity(
                link,
                "work_place",
                self.state,
                "work_place",
                {"work_id": entity_id, "place_id": place.id},
            )
        self.project(
            "work_current",
            entity_id,
            public_id,
            self.state,
            {
                "title": self.lang_map(values, "title"),
                "scheme_id": scheme.id,
                "implementing_office_name": {"en": row.get("implementing_office")}
                if row.get("implementing_office")
                else None,
                "is_multi_seat": row.get("is_multi_seat"),
                "project_reference": order,
                "location_description": {"en": row.get("location")}
                if row.get("location")
                else None,
                "sanction_financial_year_start": row.get("sanction_fy"),
            },
            {"title": refs.get("title.en"), "scheme": refs.get("scheme_id")},
        )
        return Done(entity_id, public_id, {"seat": seat})

    def _place_not_stated(self, row: Row, work: UUID, *, placed: bool) -> None:
        """Record that the official record names no place for the work, which takes it off the
        list of works waiting for one. It can only explain an empty place: beside a place it is
        reported and not stored, and a place filled in later takes the statement back."""
        said = row.get(PLACE_NOT_STATED)
        if said and (row.get("local_body") or placed or self._has_place(work)):
            self.warn(row, "this work has a place; not stored", PLACE_NOT_STATED)
            said = None
        if placed and not said:
            found = self.ledger.fetchone(
                "SELECT value = 'true'::jsonb, valid_from FROM claim WHERE entity_id = %s "
                "AND field_key = %s ORDER BY valid_from DESC, chain_seq DESC LIMIT 1",
                (work, PLACE_NOT_STATED),
            )
            if found and found[0]:
                self.ledger.correct(
                    work,
                    self.state,
                    PLACE_NOT_STATED,
                    False,
                    max(self.today, found[1]),
                    self.src(row),
                    row.locator,
                    {"en": "The collection sheet now names a place for this work."},
                )
                self.result.touched.add(work)
            return
        self.claims(work, self.state, {PLACE_NOT_STATED: said}, self.when(row), row)

    def _has_place(self, work: UUID) -> bool:
        """The work has a place link that is not withdrawn."""
        self.ledger.cursor.execute("SELECT id FROM work_place WHERE work_id = %s", (work,))
        links = [UUID(str(found)) for (found,) in self.ledger.cursor.fetchall()]
        return any(self._shown(link, WITHDRAWN) != "true" for link in links)

    def _proposer(self, row: Row, work_id: UUID) -> str | None:
        """The person the document names as recommending the work, when exactly one fits: an
        office holder of that name on the day, or in the year, of the work. Otherwise the name
        stays as written and is reported. Never worked out from the order number."""
        name = row.get("proposed_by")
        if not name:
            return None
        period: tuple[date, date] | None = None
        if row.get("recommended_on"):
            period = (row.get("recommended_on"), row.get("recommended_on"))
        elif row.get("sanction_fy"):
            year = int(row.get("sanction_fy"))
            period = (date(year, 4, 1), date(year + 1, 3, 31))
        found = self.resolve.office_holders_named(str(name), period)
        if len(found) == 1:
            return found[0][1]
        problem = (
            f"{len(found)} office holders are called {name!r}"
            if found
            else f"no office holder called {name!r} is on record"
        )
        if period:
            problem += " for that date" if row.get("recommended_on") else " for that year"
        linked = self._shown(work_id, "proposed_by_person_id")
        kept = "the person linked before stays" if linked else "not linked to a person"
        self.warn(row, f"{problem}; {kept}", "proposed_by")
        return None

    def _was(self, row: Row) -> tuple[UUID, UUID | None] | None:
        """The record this row was last loaded as, and the source it cited (the audit trail)."""
        if row.tab not in self._loaded_as:
            self.ledger.cursor.execute(
                "SELECT DISTINCT ON (r.row_key) r.row_key, r.matched_entity_id, "
                "r.source_record_id FROM import_row r JOIN entity e ON e.id = r.matched_entity_id "
                "WHERE starts_with(r.row_key, %s) AND e.state_code = %s "
                "ORDER BY r.row_key, r.created_at DESC, r.id DESC",
                (f"{row.tab}!", self.state),
            )
            self._loaded_as[row.tab] = {
                key: (UUID(str(entity)), UUID(str(source)) if source else None)
                for key, entity, source in self.ledger.cursor.fetchall()
            }
        return self._loaded_as[row.tab].get(f"{row.tab}!{row.key}")

    def _rows_alike(self, row: Row, key_of: Callable[[Row], tuple[Any, ...]]) -> list[Row]:
        """The rows of this row's tab with the same key, itself included, in sheet order."""
        if row.tab not in self._alike:
            groups = self._alike[row.tab] = {}
            for each in self.found.rows.get(row.tab, []):
                if not each.skipped:
                    groups.setdefault(key_of(each), []).append(each)
        return self._alike[row.tab].get(key_of(row), [row])

    def _shown(self, entity_id: UUID, field_key: str) -> Any:
        found = self.ledger.fetchone(
            "SELECT value #>> '{}' FROM claim WHERE entity_id = %s AND field_key = %s "
            "ORDER BY valid_from DESC, chain_seq DESC LIMIT 1",
            (entity_id, field_key),
        )
        return found[0] if found else None

    def _shared_id(
        self,
        row: Row,
        rows: list[Row],
        base: str,
        own: Callable[[Row], str],
        shows: Callable[[Row, UUID], bool],
    ) -> str:
        """The ID of a row when several `rows` of the file would share the ID `base`.

        One keeps it: the row it was loaded from before, best the one whose value it shows
        (`shows`); on a first load, the first. Each other row has an ID of its own, which it
        keeps from then on, also when the file no longer holds the row it shared with."""
        if self.resolve.entity(own(row)) is not None:
            return own(row)
        if len(rows) < 2:
            return base
        if base not in self._owners:
            waiting = [r for r in rows if self.resolve.entity(own(r)) is None]
            there = self.resolve.entity(base)
            if there is not None:
                linked = [r for r in waiting if (self._was(r) or (None,))[0] == there]
                showing = [r for r in linked or waiting if shows(r, there)]
                waiting = showing or linked
            self._owners[base] = waiting[0].key if waiting else None
        return base if self._owners[base] == row.key else own(row)

    def _ordered_work(self, row: Row, scheme: Ref, order: str) -> str:
        """The ID of a work that has an official order number."""
        slug = text.slugify(order)[:80]
        rows = self._rows_alike(
            row,
            lambda r: (
                name_key(r.get("fund_scheme")),
                text.slugify(str(r.get("order_reference") or ""))[:80],
            ),
        )

        def own(r: Row) -> str:
            key = f"{slug[:60]}-{ids.key_hash(slug, r.key)[:10]}"
            return ids.work(self.state, str(scheme.extra), key)

        def shows(r: Row, work: UUID) -> bool:
            return name_key(self._shown(work, "title.en")) == name_key(r.get("title_en"))

        return self._shared_id(row, rows, ids.work(self.state, str(scheme.extra), slug), own, shows)

    def _work_of_row(self, row: Row, scheme: Ref) -> str | None:
        """A work without an order number whose seat was corrected on the sheet: the one this
        row loaded before. Another sheet may use the same row key, so the scheme, the title and
        the source must be the same too."""
        was = self._was(row)
        if was is None or was[1] != self.src(row).id:
            return None
        work = self._public(was[0])
        same = self._shown(was[0], "scheme_id") == scheme.public_id and name_key(
            self._shown(was[0], "title.en")
        ) == name_key(row.get("title_en"))
        return work if same and self.ledger.entity_type(was[0]) == "work" else None

    def _drop_old_places(
        self, row: Row, work: UUID, named: set[UUID], *, bodies_known: bool
    ) -> None:
        """Withdraw the place links an earlier load made that the row names no longer (a
        corrected seat, local body or ward), and bring back one it names again. A link staff
        added or withdrew is theirs. An empty cell says nothing, so it withdraws nothing."""
        self.ledger.cursor.execute(
            "SELECT l.id, l.place_id, e.entity_type_code, w.value = 'true'::jsonb, w.valid_from, "
            "w.created_by = pap_current_user_id() FROM work_place l "
            "JOIN entity e ON e.id = l.place_id JOIN entity x ON x.id = l.id "
            "LEFT JOIN LATERAL (SELECT value, valid_from, created_by FROM claim c "
            " WHERE c.state_code = l.state_code AND c.entity_id = l.id AND c.field_key = %s "
            " ORDER BY c.valid_from DESC, c.chain_seq DESC LIMIT 1) w ON true "
            "WHERE l.work_id = %s AND x.created_by = pap_current_user_id()",
            (WITHDRAWN, work),
        )
        for link, place, kind, gone, since, ours in self.ledger.cursor.fetchall():
            if UUID(str(place)) in named:
                change = False if gone and ours else None
            elif gone:
                change = None
            elif kind == "constituency":
                change = True if row.get("assembly_seat") else None
            elif kind == "ward":
                change = True if bodies_known and row.get("ward_numbers") else None
            else:
                change = True if bodies_known and row.get("local_body") else None
            if change is not None:
                self.ledger.correct(
                    UUID(str(link)),
                    self.state,
                    WITHDRAWN,
                    change,
                    max(self.today, since) if since else self.today,
                    self.src(row),
                    row.locator,
                    {"en": "The collection sheet names another place for this work."}
                    if change
                    else {"en": "The collection sheet names this place again."},
                )
                self.result.touched.add(UUID(str(link)))

    def w_money(self, row: Row) -> Done:
        work = self.ref_row("Works", row.get("project_ref"))
        when = row.get("event_on")
        # Identity: the kind of step, its date and the order that made it (else the row's own
        # key). Never the amount: a corrected amount supersedes, it is not a second step.
        anchor = name_key(row.get("order_reference")) or f"row:{row.key}"
        key = f"{row.get('event_type')}@{when.isoformat()}#{ids.key_hash(anchor)[:8]}"
        public_id = ids.money_event(work.public_id, key)
        # A second payment under the same order on the same day is its own step.
        if self._steps.setdefault(public_id, row.key) != row.key:
            key = f"{row.get('event_type')}@{when.isoformat()}#"
            key += ids.key_hash(f"{anchor}|row:{row.key}")[:8]
            public_id = ids.money_event(work.public_id, key)
        entity_id = self.entity(
            public_id,
            "money_event",
            self.state,
            "money_event",
            {"work_id": work.entity_id, "event_key": key},
        )
        values = {
            "event_type_code": row.get("event_type"),
            "event_on": when,
            "amount_paise": row.get("amount"),
            "amount_basis_code": AMOUNT_BASIS.get(row.get("amount_basis") or "", None),
            "order_reference": row.get("order_reference"),
            "stage_in_record_code": row.get("stage_in_record"),
        }
        seat = work.extra["seat"]
        self.claims(entity_id, self.state, values, when, row, seat.id if seat else None)
        return Done(entity_id, public_id)

    def _observation(
        self,
        row: Row,
        kind: str,
        subject: Ref | Done,
        when: date,
        values: dict[str, Any],
        identity: dict[str, Any],
    ) -> Done:
        observation = row.get("observation")
        key = f"{when.isoformat()}#{ids.key_hash(name_key(observation))[:8]}"
        public_id = ids.observation(subject.public_id, key)
        entity_id = self.entity(
            public_id,
            "field_observation",
            self.state,
            "field_observation",
            {"visit_kind_code": kind, "observation_key": key, **identity},
        )
        source = self.src(row)
        self.ledger.cursor.execute(
            "INSERT INTO field_observation_source (observation_id, source_record_id, "
            "source_locators) "
            "VALUES (%s, %s, %s) ON CONFLICT (observation_id, source_record_id) DO NOTHING",
            (entity_id, source.id, json.dumps([row.locator])),
        )
        values = {
            **values,
            f"observation.{self.text_lang(observation)}": observation,
            "photo_files": _split(row.get("photo_files")),
        }
        self.claims(entity_id, self.state, values, when, row, kind="observation")
        return Done(entity_id, public_id)

    def w_site_check(self, row: Row) -> Done:
        work = self.ref_row("Works", row.get("project_ref"))
        return self._observation(
            row,
            "work_site_check",
            work,
            row.get("checked_on"),
            {
                "observed_on": row.get("checked_on"),
                "how_known_code": row.get("how_known"),
                "stage_seen_code": row.get("stage_seen"),
                "work_done_pct": row.get("work_done_pct"),
                "amount_spent_stated_paise": row.get("amount_spent_stated"),
                "expected_on": row.get("expected_on"),
            },
            {"work_id": work.entity_id},
        )

    def w_ward_visit(self, row: Row) -> Done:
        body = self.local_body(row)
        ward, problem = self.resolve.ward(body, row.get("ward_number"))
        if ward is None:
            raise RowSkip(problem or "ward not known")
        return self._observation(
            row,
            "ward_sabha_visit",
            ward,
            row.get("visited_on"),
            {"observed_on": row.get("visited_on"), "how_known_code": row.get("how_known")},
            {"ward_id": ward.id},
        )

    def w_fund_total(self, row: Row) -> Done:
        recipient = self.place(row.get("recipient"))
        scheme = self.scheme(row)
        year, as_of = row.get("fy"), row.get("as_of")
        if year is None:
            # A figure for the whole tenure (the MPLADS portal gives no financial year) is
            # filed under the financial year of "as of", as load_workbook files the mp fund
            # sheet.
            year = as_of.year if as_of.month >= 4 else as_of.year - 1  # April to March
        source = self.src(row)
        statement_key = f"collection/{source.hash12}"
        earlier = self.ledger.fetchone(
            "SELECT f.id, e.public_id, f.statement_key FROM fund_position f "
            "JOIN entity e ON e.id = f.id WHERE f.scheme_id = %s AND f.recipient_id = %s "
            "AND f.statement_as_of = %s AND f.statement_key <> %s ORDER BY f.created_at LIMIT 1",
            (scheme.id, recipient.id, as_of, statement_key),
        )
        if earlier:
            # The same snapshot (scheme, recipient, date) was stored from another statement,
            # such as the mp fund sheet: one snapshot is one record, never a second copy.
            self.found.add(
                "info",
                row.tab,
                row.number,
                f"this snapshot is already recorded (statement {earlier[2]}); not added again",
            )
            return Done(UUID(str(earlier[0])), str(earlier[1]))
        public_id = ids.fund_position(
            scheme.public_id, recipient.public_id, year, as_of.isoformat(), statement_key
        )
        entity_id = self.entity(
            public_id,
            "fund_position",
            self.state,
            "fund_position",
            {
                "scheme_id": scheme.id,
                "recipient_id": recipient.id,
                "financial_year_start": year,
                "statement_as_of": as_of,
                "statement_key": statement_key,
            },
        )
        values = {
            "currency_code": CURRENCY,
            "allocated_paise": row.get("allocated"),
            "sanctioned_paise": row.get("sanctioned"),
            "released_paise": row.get("released"),
            "spent_paise": row.get("spent"),
        }
        refs = self.claims(entity_id, self.state, values, as_of, row, recipient.id)
        self.project(
            "fund_position_current",
            entity_id,
            public_id,
            self.state,
            {
                "scheme_id": scheme.id,
                "recipient_id": recipient.id,
                "financial_year_start": year,
                "statement_as_of": as_of,
                "statement_key": statement_key,
                **values,
            },
            {f: refs[f] for f in ("currency_code", *FUND_STAGE_FIELDS) if f in refs},
        )
        return Done(entity_id, public_id)

    def w_loan(self, row: Row) -> Done:
        body = self.local_body(row)
        reference = row.get("agreement_reference")
        key = (
            text.slugify(reference)[:80]
            if reference
            else ids.key_hash(
                name_key(row.get("lender")), name_key(row.get("purpose")), row.get("start_on")
            )
        )
        public_id = ids.loan(body.public_id, key)
        entity_id = self.entity(
            public_id,
            "loan",
            self.state,
            "loan",
            {"borrower_local_body_id": body.id, "loan_key": key},
        )
        lender = self.resolve.organisation(row.get("lender"))
        values = {
            "lender_name.en": row.get("lender"),
            "lender_org_id": lender.public_id if lender else None,
            "agreement_reference": reference,
            "purpose.en": row.get("purpose"),
            "currency_code": CURRENCY,
            "sanctioned_paise": row.get("sanctioned"),
            "borrowed_paise": row.get("borrowed"),
            "outstanding_paise": row.get("outstanding"),
            "interest_rate_pct": row.get("interest_pct"),
            "start_on": row.get("start_on"),
            "last_repayment_year": row.get("last_repayment_year"),
            "balance_as_of": row.get("as_of"),
        }
        refs = self.claims(entity_id, self.state, values, row.get("as_of"), row, body.id)
        self.project(
            "loan_current",
            entity_id,
            public_id,
            self.state,
            {
                "borrower_local_body_id": body.id,
                "lender_name": {"en": row.get("lender")},
                "lender_org_id": lender.id if lender else None,
                "agreement_reference": reference,
                "purpose": {"en": row.get("purpose")},
                "currency_code": CURRENCY,
                "sanctioned_paise": row.get("sanctioned"),
                "borrowed_paise": row.get("borrowed"),
                "outstanding_paise": row.get("outstanding"),
                "balance_as_of": row.get("as_of"),
                "interest_rate_pct": row.get("interest_pct"),
                "start_on": row.get("start_on"),
                "last_repayment_year": row.get("last_repayment_year"),
            },
            {
                "outstanding_paise": refs.get("outstanding_paise"),
                "borrowed_paise": refs.get("borrowed_paise"),
            },
        )
        return Done(entity_id, public_id)

    # ------------------------------------------------------------ manifestos and promises

    def w_manifesto(self, row: Row) -> Done:
        election = self.election(row)
        issuer_type, label = row.get("issuer_type"), row.get("issuer")
        issuer: Ref | None
        if issuer_type == "party":
            issuer = self.resolve.party(label)
        elif issuer_type == "front":
            issuer = self.resolve.front(label)
        else:
            people = self.resolve.people_named(label)
            issuer = Ref(people[0][0], people[0][1], "person") if len(people) == 1 else None
        if issuer is None:
            raise RowSkip(f"{issuer_type} {label!r} is not known (or names more than one)")
        scope = None
        if row.get("scope_place"):
            scope = self.place(row.get("scope_place"))
            if scope.kind not in ("local_body", "ward"):
                self.warn(
                    row,
                    "only a local body or ward can be a manifesto's scope; left out",
                    "scope_place",
                )
                scope = None
        language = row.get("language")
        # Identity: election, issuer, scope and language (the title is a value: a corrected
        # title supersedes it on the same manifesto).
        manifesto_key = language or "main"
        public_id = ids.manifesto(
            election.public_id,
            issuer.public_id,
            manifesto_key + (f"@{scope.public_id}" if scope else ""),
        )
        entity_id = self.entity(
            public_id,
            "manifesto",
            self.state,
            "manifesto",
            {
                "election_id": election.id,
                "issuer_id": issuer.id,
                "scope_place_id": scope.id if scope else None,
                "manifesto_key": manifesto_key,
            },
        )
        values = {
            f"title.{language}": row.get("title"),
            "issued_on": row.get("issued_on"),
            "language_tag": language,
            "page_count": row.get("page_count"),
            "how_obtained_code": row.get("how_obtained"),
        }
        self.claims(
            entity_id,
            self.state,
            values,
            self.when(row, "issued_on"),
            row,
            scope.id if scope else None,
        )
        return Done(entity_id, public_id, {"language": language})

    def w_promise(self, row: Row) -> Done:
        manifesto = self.ref_row("Manifestos", row.get("manifesto_ref"))
        number = row.get("sequence_no")
        if not number:
            raise RowSkip("the promise number must be 1 or more")
        public_id = ids.promise(manifesto.public_id, number)
        entity_id = self.entity(
            public_id,
            "promise",
            self.state,
            "promise",
            {"manifesto_id": manifesto.entity_id, "sequence_no": number},
        )
        original = manifesto.extra["language"]
        texts = {f"promise_text.{original}": row.get("text_original")}
        if row.get("text_en") and original != "en":
            texts["promise_text.en"] = row.get("text_en")
        if row.get("text_local") and original != self.lang:
            texts[f"promise_text.{self.lang}"] = row.get("text_local")
        machine = (
            [k for k in texts if not k.endswith(f".{original}")]
            if row.get("translation_method") == "machine_unreviewed"
            else []
        )
        department = (
            self.resolve.organisation(row.get("department")) if row.get("department") else None
        )
        values = {
            **texts,
            "translation_method_code": row.get("translation_method"),
            "topic_code": row.get("topic"),
            "department_id": department.public_id if department else None,
            "department_name.en": None if department else row.get("department"),
            "target_quantity": row.get("target_quantity"),
            "target_unit_code": row.get("target_unit"),
            "due_on": row.get("due_on"),
        }
        refs = self.claims(
            entity_id, self.state, values, self.when(row), row, machine_translated=machine
        )
        self.project(
            "promise_current",
            entity_id,
            public_id,
            self.state,
            {
                "manifesto_id": manifesto.entity_id,
                "promise_text": self.lang_map(texts, "promise_text"),
                "topic_code": row.get("topic"),
                "department_id": department.id if department else None,
                "target_quantity": row.get("target_quantity"),
                "target_unit_code": row.get("target_unit"),
                "due_on": row.get("due_on"),
            },
            {
                "promise_text": refs.get(f"promise_text.{original}"),
                "topic_code": refs.get("topic_code"),
            },
        )
        return Done(entity_id, public_id)

    def w_promise_place(self, row: Row) -> Done:
        promise = self.ref_row("Promises", row.get("promise_ref"))
        place = self.place(row.get("place"))
        public_id = ids.promise_place(promise.public_id, place.public_id)
        entity_id = self.entity(
            public_id,
            "promise_place",
            self.state,
            "promise_place",
            {"promise_id": promise.entity_id, "place_id": place.id},
        )
        self.claims(
            entity_id, self.state, {"place_id": place.public_id}, self.when(row), row, place.id
        )
        return Done(entity_id, public_id)

    def w_evidence(self, row: Row) -> Done:
        promise = self.ref_row("Promises", row.get("promise_ref"))
        work, named, several = None, [], False
        if row.get("project"):
            work = self.done.get(("Works", str(row.get("project"))))
            if work is None:
                named = self.ledger.find_external_everywhere(
                    self.state, "work_order_reference", str(row.get("project"))
                )
                work = Done(named[0], self._public(named[0])) if len(named) == 1 else None
                several = len(named) > 1
            if several:
                self.warn(
                    row,
                    f"order {row.get('project')!r} sanctioned {len(named)} works; name the Works "
                    "row key instead; not linked",
                    "project",
                )
            elif work is None:
                self.warn(
                    row,
                    f"project {row.get('project')!r} is not a Works row key or order number; not "
                    "linked",
                    "project",
                )
        source = self.src(row)
        key = f"{row.get('event_type')}@{row.get('event_on').isoformat()}#{source.hash12}"
        # One document may tell of several works of a promise: each row is its own link.
        same = ("promise_ref", "event_type", "event_on", "source_ref")
        rows = self._rows_alike(row, lambda r: tuple(r.get(k) for k in same))

        def own_key(r: Row) -> str:
            return f"{key}-{ids.key_hash(key, r.key)[:8]}"

        def shows(r: Row, link: UUID) -> bool:
            ref = self.done.get(("Works", str(r.get("project"))))
            return bool(self._shown(link, "work_id") == (ref.public_id if ref else None))

        public_id = self._shared_id(
            row,
            rows,
            ids.evidence(promise.public_id, key),
            lambda r: ids.evidence(promise.public_id, own_key(r)),
            shows,
        )
        if public_id != ids.evidence(promise.public_id, key):
            key = own_key(row)
        entity_id = self.entity(
            public_id,
            "evidence_link",
            self.state,
            "evidence_link",
            {
                "promise_id": promise.entity_id,
                "work_id": work.entity_id if work else None,
                "evidence_source_id": source.id,
                "evidence_key": key,
            },
        )
        values = {
            "event_type_code": row.get("event_type"),
            "event_on": row.get("event_on"),
            "documented_quantity": row.get("documented_quantity"),
            "order_target": row.get("order_target"),
            "is_cumulative": row.get("is_cumulative"),
            "work_id": work.public_id if work else None,
        }
        self.claims(entity_id, self.state, values, row.get("event_on"), row)
        return Done(entity_id, public_id)

    def w_government_claim(self, row: Row) -> Done:
        subject_type, subject = row.get("subject_type"), row.get("subject")
        if subject_type == "promise":
            target: Ref | Done = self.ref_row("Promises", subject)
        elif subject_type == "place":
            target = self.place(subject)
        else:
            raise RowSkip(
                "a government claim about a whole manifesto cannot be stored yet; name a promise "
                "or a place"
            )
        source = self.src(row)
        statement = row.get("statement_original")
        key = ids.key_hash(name_key(statement), row.get("issued_on"))[:12]
        public_id = ids.government_claim(target.public_id, key)
        entity_id = self.entity(
            public_id,
            "government_claim",
            self.state,
            "government_claim",
            {
                "source_record_id": source.id,
                "subject_id": target.entity_id if isinstance(target, Done) else target.id,
                "statement_key": key,
            },
        )
        values = {
            "issued_by.en": row.get("issued_by"),
            f"statement.{self.text_lang(statement)}": statement,
            "issued_on": row.get("issued_on"),
            "period_from": row.get("period_from"),
            "period_to": row.get("period_to"),
            "stated_figure": row.get("stated_figure"),
            "stated_total": row.get("stated_total"),
        }
        self.claims(entity_id, self.state, values, row.get("issued_on"), row)
        return Done(entity_id, public_id)

    # ------------------------------------------------------------ private working tabs

    def w_rti_request(self, row: Row) -> Done:
        place = self.place(row.get("place"))
        stated = RTI_STATES.get(row.get("state"))
        # The office and request text are language maps (jsonb), like every text field.
        office = json.dumps({"en": row.get("office")}, ensure_ascii=False)
        params = (place.id, row.get("topic"), office, row.get("filed_on"))
        found = self.ledger.fetchone(
            "SELECT id FROM rti_request WHERE target_entity_id = %s "
            "AND topic_code IS NOT DISTINCT FROM %s "
            "AND receiving_office_name IS NOT DISTINCT FROM %s::jsonb "
            "AND filed_on IS NOT DISTINCT FROM %s ORDER BY created_at LIMIT 1",
            params,
        )
        letter = row.get("rti_letter")
        dataset = text.code(str(letter)) if letter else None
        if found is None:
            found = self.ledger.fetch_required(
                "INSERT INTO rti_request (target_entity_id, topic_code, receiving_office_name, "
                "filed_on, dataset_code, request_reference, request_text, appeal_filed_on, "
                "workflow_state_code) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (
                    *params,
                    dataset,
                    row.get("our_reference"),
                    json.dumps({"en": f"RTI letter {letter}" if letter else "RTI request"}),
                    row.get("appeal_on"),
                    stated or "filed",
                ),
            )
            self.ledger.note("row_added", found[0], "RTI request")
        else:
            # The staff console works on the same request: an empty cell clears nothing, the
            # request's text stays, and the state only moves forward.
            self.ledger.cursor.execute(
                "UPDATE rti_request q SET dataset_code = n.dataset, request_reference = "
                "n.reference, appeal_filed_on = n.appeal, workflow_state_code = n.state "
                "FROM (SELECT id, coalesce(%s, dataset_code) AS dataset, "
                " coalesce(%s, request_reference) AS reference, "
                " coalesce(%s::date, appeal_filed_on) AS appeal, "
                " CASE WHEN array_position(%s::text[], %s) > "
                "  array_position(%s::text[], workflow_state_code) THEN %s "
                "  ELSE workflow_state_code END AS state FROM rti_request WHERE id = %s) n "
                "WHERE q.id = n.id AND (q.dataset_code, q.request_reference, q.appeal_filed_on, "
                "q.workflow_state_code) IS DISTINCT FROM (n.dataset, n.reference, n.appeal, "
                "n.state)",
                (
                    dataset,
                    row.get("our_reference"),
                    row.get("appeal_on"),
                    list(RTI_ORDER),
                    stated,
                    list(RTI_ORDER),
                    stated,
                    found[0],
                ),
            )
            if self.ledger.cursor.rowcount:
                self.ledger.note("row_changed", found[0], "RTI request")
        return Done(UUID(str(found[0])), f"rti:{found[0]}", is_entity=False)

    def w_rti_reply(self, row: Row) -> Done | None:
        request = self.ref_row("RTI requests", row.get("request_ref"))
        source = self.src(row)
        self.ledger.cursor.execute(
            "INSERT INTO rti_reply (rti_request_id, source_record_id, received_on) "
            "VALUES (%s, %s, %s) ON CONFLICT (rti_request_id, source_record_id) DO NOTHING",
            (request.entity_id, source.id, row.get("received_on")),
        )
        if self.ledger.cursor.rowcount:
            self.ledger.note("row_added", request.entity_id, "RTI reply")
        self.ledger.cursor.execute(
            "UPDATE rti_request SET workflow_state_code = %s WHERE id = %s "
            "AND workflow_state_code <> 'closed' AND workflow_state_code <> %s",
            (
                "closed" if row.get("outcome") == "refused" else "replied",
                request.entity_id,
                "closed" if row.get("outcome") == "refused" else "replied",
            ),
        )
        return None

    def w_coverage(self, row: Row) -> Done:
        place = self.place(row.get("place"))
        rti = (
            self.done.get(("RTI requests", str(row.get("rti_request_ref"))))
            if row.get("rti_request_ref")
            else None
        )
        checked = row.get("checked_on") or self.today
        before = self.ledger.fetchone(
            "SELECT coverage_state_code, rti_request_id, last_checked_at FROM coverage_entry "
            "WHERE place_id = %s AND dataset_code = %s AND coverage_key = 'collection'",
            (place.id, row.get("dataset")),
        )
        found = self.ledger.fetch_required(
            "INSERT INTO coverage_entry (place_id, dataset_code, coverage_key, "
            "coverage_state_code, rti_request_id, last_checked_at) "
            "VALUES (%s, %s, 'collection', %s, %s, %s) "
            "ON CONFLICT (place_id, dataset_code, coverage_key) DO UPDATE SET "
            "coverage_state_code = EXCLUDED.coverage_state_code, rti_request_id = "
            "EXCLUDED.rti_request_id, last_checked_at = GREATEST(coverage_entry.last_checked_at, "
            "EXCLUDED.last_checked_at) "
            "RETURNING id, coverage_state_code, rti_request_id, last_checked_at",
            (
                place.id,
                row.get("dataset"),
                row.get("state"),
                rti.entity_id if rti else None,
                checked,
            ),
        )
        if before is None:
            self.ledger.note("row_added", found[0], "Coverage entry")
        elif tuple(before) != tuple(found[1:]):
            self.ledger.note("row_changed", found[0], "Coverage entry")
        return Done(UUID(str(found[0])), f"coverage:{found[0]}", is_entity=False)

    def w_photo(self, row: Row) -> Done:
        photo = find_photo(self.photo_files, row.get("file_name")) or self.photo_files.get(
            str(row.get("file_name"))
        )
        if photo is None:
            raise RowSkip(
                f"photo file {row.get('file_name')!r} was not supplied (use --photos <folder>)"
            )
        subject_type, subject = row.get("subject_type"), row.get("subject")
        target: Ref | Done
        if subject_type == "person":
            target = self.ref_row("Representatives", subject)
        elif subject_type == "project":
            target = self.ref_row("Works", subject)
        elif subject_type == "party":
            party = self.resolve.party(subject)
            if party is None:
                raise RowSkip(f"party {subject!r} is not known")
            target = party
        else:
            target = self.place(subject)
        subject_id = target.entity_id if isinstance(target, Done) else target.id
        if self.media_dir is not None:
            # Copied only when the upload commits: a check run, the second pass or a
            # rolled-back row leaves no file behind.
            media_dir = self.media_dir
            transaction.on_commit(lambda: photos.store(photo, media_dir), using=self.using)
        state = "in" if subject_type == "party" else self.state
        source_id = self.ledger.photo_source(
            photo, row.get("alt_en") or row.get("file_name"), state
        )
        image_id = self.ledger.entity_image(
            subject_id, target.public_id, source_id, state, row.get("image_role")
        )
        self.claims(
            image_id,
            state,
            {
                "alt.en": row.get("alt_en"),
                f"alt.{self.lang}": row.get("alt_local"),
                "credit": row.get("credit"),
                "licence_code": row.get("licence"),
            },
            self.when(row),
            row,
        )
        if subject_type == "person" and row.get("image_role") == "portrait":
            self.ledger.set_person_photo(subject_id, self.state, photo.archive_key)
        return Done(image_id, target.public_id)


def _split(value: Any) -> list[str]:
    return [p.strip() for p in re.split(r"[;,]", str(value or "")) if p.strip()]


def _colour(value: Any) -> str | None:
    if value is None:
        return None
    found = re.fullmatch(r"#?([0-9A-Fa-f]{6})", str(value).strip())
    return f"#{found.group(1).lower()}" if found else None


def _missing(public_id: str) -> UUID:
    raise RuntimeError(f"{public_id} is not in the registry: run bootstrap.sql")


__all__ = ["PRIVATE_TABS", "CollectionImporter", "LoadResult"]
