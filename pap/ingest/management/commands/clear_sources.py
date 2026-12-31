"""Record the owner's decision that facts from link-only sources may be shown.

    python manage.py clear_sources afc322dfed26 4f34485617ea --reason "..." --check
    python manage.py clear_sources afc322dfed26 4f34485617ea --reason "..."

A link-only source (`publishable` false) keeps its facts off every public page and out of the
open releases. Neither the loaders nor the staff console can lift that. This command can, for
the named sources only, after the project owner decided it. For each source it:

1. sets `publishable` on the source record and appends a `publishable` claim to the source with
   the reason, so the decision is on record and a later upload of a sheet that still says
   link-only does not undo it;
2. restates the claims now shown that cite it. `publishable` is part of a claim's hash, so a
   claim cannot be changed: the same value is appended again, publishable, with the reason;
3. rebuilds the public row of every record that cites it.

The stored file is not published: only facts and the link to the original page. Images are
refused (portrait permission is a separate decision, D1 in db_models.md). A restated claim is a
new claim, so one that a checker had verified needs verifying again; the command counts these.
Running it again changes nothing. A mistake is undone by marking the source link-only in the
staff console.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import DEFAULT_DB_ALIAS, connections, transaction
from django.utils import timezone

from pap.ingest.ledger import STAFF_ONLY_FIELDS, Ledger, SourceRow
from pap.ingest.projector import Projector
from pap.shared.constants import VERIFIED_EVENT

LATEST = (
    "SELECT c.id, c.value, c.valid_from, c.source_record_id, c.source_locator, "
    "c.source_kind_code, c.publishable, c.machine_translated, r.state_code, r.publishable, "
    "s.hash12 FROM claim c JOIN source_record r ON r.id = c.source_record_id "
    "LEFT JOIN source_current s ON s.entity_id = c.source_record_id "
    "WHERE c.state_code = %s AND c.entity_id = %s AND c.field_key = %s ORDER BY "
)
SHOWN = LATEST + "c.valid_from DESC, c.chain_seq DESC LIMIT 1"
NEWEST = LATEST + "c.chain_seq DESC LIMIT 1"


class _Rollback(Exception):
    pass


class Command(BaseCommand):
    help = "Let the facts of named link-only sources be shown (an owner decision)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("sources", nargs="+", help="12-character source IDs")
        parser.add_argument("--reason", required=True, help="who decided it, when and why")
        parser.add_argument("--check", action="store_true", help="report only; write nothing")
        parser.add_argument("--database", default=DEFAULT_DB_ALIAS)

    def handle(self, *args: Any, **options: Any) -> None:
        if not options["reason"].strip():
            raise CommandError("--reason cannot be empty")
        reason = {"en": options["reason"].strip()}
        using = options["database"]
        connection = connections[using]
        try:
            with transaction.atomic(using=using), connection.cursor() as cursor:
                ledger = Ledger(cursor, connection.connection)
                ledger.act_as("importer")
                found = [self.find(ledger, h) for h in dict.fromkeys(options["sources"])]
                for source in found:
                    self.clear(ledger, source, reason)
                # Every flag is set before any claim is restated: a field may cite two of them.
                restated = self.restate(ledger, {s.id for s in found}, reason)
                projector = Projector(ledger)
                rebuilt = sum(projector.rebuild_citing(s.id) for s in found)
                self.stdout.write(f"{restated} claim(s) restated, {rebuilt} record(s) rebuilt")
                if options["check"]:
                    raise _Rollback
        except _Rollback:
            self.stdout.write(self.style.WARNING("check only: nothing was written"))
            return
        self.stdout.write(self.style.SUCCESS(f"{len(found)} source(s) cleared"))

    def find(self, ledger: Ledger, hash12: str) -> SourceRow:
        ledger.cursor.execute(
            "SELECT r.id, r.state_code, r.publishable, r.record_type_code, "
            "(SELECT c.source_kind_code FROM claim c WHERE c.source_record_id = r.id LIMIT 1), "
            "EXISTS (SELECT 1 FROM entity_image i WHERE i.source_record_id = r.id), "
            "s.title ->> 'en', s.original_url "
            "FROM source_current s JOIN source_record r ON r.id = s.entity_id "
            "WHERE s.hash12 = %s",
            (hash12,),
        )
        rows = ledger.cursor.fetchall()
        if len(rows) != 1:
            raise CommandError(f"{hash12}: {len(rows)} sources have this ID, expected one")
        source_id, state, publishable, record_type, kind, is_image, title, link = rows[0]
        if record_type == "photo" or is_image:
            raise CommandError(f"{hash12} is an image: portrait permission is decided separately")
        self.stdout.write(
            f"  {hash12} {title} ({link}): {'already cleared' if publishable else 'link-only'}"
        )
        return SourceRow(UUID(str(source_id)), state, hash12, kind or "official_document", True)

    def clear(self, ledger: Ledger, source: SourceRow, reason: dict[str, str]) -> None:
        ledger.cursor.execute(
            "UPDATE source_record SET publishable = true "
            "WHERE id = %s AND state_code = %s AND NOT publishable",
            (source.id, source.state_code),
        )
        if not ledger.is_cleared(source.id, source.state_code):
            today = timezone.localdate()
            ledger.correct(
                source.id, source.state_code, "publishable", True, today, source, {}, reason
            )

    def restate(self, ledger: Ledger, cleared: set[UUID], reason: dict[str, str]) -> int:
        ledger.cursor.execute(
            "SELECT DISTINCT state_code, entity_id, field_key FROM claim "
            "WHERE source_record_id = ANY(%s) AND NOT publishable "
            "AND NOT (entity_id = source_record_id AND field_key = 'publishable') "
            "AND NOT field_key = ANY(%s) ORDER BY entity_id, field_key",
            (list(cleared), sorted(STAFF_ONLY_FIELDS)),
        )
        restated = verified = 0
        for state, entity_id, field_key in ledger.cursor.fetchall():
            field = (state, entity_id, field_key)
            shown = ledger.fetch_required(SHOWN, field)
            newest = ledger.fetch_required(NEWEST, field)
            # The claim shown is not always the newest one in its chain. Restating the shown
            # one puts it last, so the newest is then restated after it: which value is shown
            # and which is newest both stay as they were.
            again = []
            if _hidden(shown, cleared):
                again = [shown] if shown[0] == newest[0] else [shown, newest]
            elif _hidden(newest, cleared):
                again = [newest]
            for row in again:
                verified += self.was_verified(ledger, row[0])
                self.append(ledger, field, row, reason)
                restated += 1
        if verified:
            self.stdout.write(
                self.style.WARNING(f"{verified} restated claim(s) were verified: verify again")
            )
        return restated

    def was_verified(self, ledger: Ledger, claim_id: Any) -> bool:
        return (
            ledger.fetchone(
                "SELECT 1 FROM claim_event WHERE claim_id = %s AND event_type_code = %s",
                (claim_id, VERIFIED_EVENT),
            )
            is not None
        )

    def append(
        self,
        ledger: Ledger,
        field: tuple[str, Any, str],
        row: tuple[Any, ...],
        reason: dict[str, str],
    ) -> None:
        state, entity_id, field_key = field
        valid_from: date = row[2]
        source = SourceRow(UUID(str(row[3])), row[8], row[10] or "", row[5], bool(row[9]))
        ledger.correct(
            UUID(str(entity_id)),
            state,
            field_key,
            _json(row[1]),
            valid_from,
            source,
            _json(row[4]) or {},
            reason,
            machine_translated=bool(row[7]),
        )


def _hidden(row: tuple[Any, ...], cleared: set[UUID]) -> bool:
    return not row[6] and UUID(str(row[3])) in cleared


def _json(raw: Any) -> Any:
    return json.loads(raw) if isinstance(raw, str) else raw
