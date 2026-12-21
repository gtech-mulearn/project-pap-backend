"""Show corrections that the display rule hid (run once after the ledger fix of 21 Dec 2026).

    python manage.py repair_hidden_corrections --check      # list, write nothing
    python manage.py repair_hidden_corrections              # repair
    python manage.py repair_hidden_corrections --database importer

A page shows, for each field, the claim with the latest valid_from. Before 21 Dec 2026 the
loaders gave a correction the date of its own row, so a correction that moved a fixed fact to
an earlier date (an office term's start corrected from 21 May to 5 May) superseded the old
claim but was never shown. The ledger now keeps the date of the value a correction replaces
(pap/ingest/ledger.py, TIME_VARYING_TYPES).

For every field of a fixed-fact record (anything not in TIME_VARYING_TYPES) whose shown claim
differs from the newest claim in its chain, this appends the newest value once more with the
shown claim's valid_from, citing the same source, and rebuilds the record's projection.
Nothing is changed or deleted (rule 7); running it again finds nothing to do.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandParser
from django.db import DEFAULT_DB_ALIAS, connections, transaction

from pap.ingest.ledger import TIME_VARYING_TYPES, Ledger, SourceRow
from pap.ingest.projector import Projector

REASON = {
    "en": "The newest value for this field was hidden behind an older value with a later "
    "date; it is restated with that date so it is shown (repair of 21 Dec 2026)."
}

HIDDEN = """
WITH shown AS (
    SELECT DISTINCT ON (c.entity_id, c.field_key)
        c.id, c.entity_id, c.state_code, c.field_key, c.value, c.valid_from, c.chain_seq
    FROM claim c
    ORDER BY c.entity_id, c.field_key, c.valid_from DESC, c.chain_seq DESC
), newest AS (
    SELECT DISTINCT ON (c.entity_id, c.field_key)
        c.entity_id, c.field_key, c.value, c.chain_seq, c.source_record_id, c.source_locator,
        c.source_kind_code, c.publishable, c.machine_translated
    FROM claim c
    ORDER BY c.entity_id, c.field_key, c.chain_seq DESC
)
SELECT s.entity_id, s.state_code, s.field_key, s.value, s.valid_from, n.value,
       n.source_record_id, n.source_locator, n.source_kind_code, n.publishable,
       n.machine_translated, e.public_id, e.entity_type_code, src.hash12
FROM shown s
JOIN newest n ON n.entity_id = s.entity_id AND n.field_key = s.field_key
JOIN entity e ON e.id = s.entity_id
LEFT JOIN source_current src ON src.entity_id = n.source_record_id
WHERE n.chain_seq > s.chain_seq AND n.value <> s.value
  AND NOT (e.entity_type_code = ANY(%s))
ORDER BY e.public_id, s.field_key
"""


class _Rollback(Exception):
    pass


class Command(BaseCommand):
    help = "Restate corrections that an older value with a later date kept from being shown."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--check", action="store_true", help="list only; write nothing")
        parser.add_argument("--database", default=DEFAULT_DB_ALIAS)

    def handle(self, *args: Any, **options: Any) -> None:
        using = options["database"]
        connection = connections[using]
        repaired = 0
        try:
            with transaction.atomic(using=using), connection.cursor() as cursor:
                ledger = Ledger(cursor, connection.connection)
                ledger.act_as("importer")
                cursor.execute(HIDDEN, (sorted(TIME_VARYING_TYPES),))
                rows = cursor.fetchall()
                touched: set[UUID] = set()
                for (
                    entity_id,
                    state,
                    field_key,
                    shown,
                    valid_from,
                    newest,
                    source_id,
                    locator,
                    kind,
                    publishable,
                    translated,
                    public_id,
                    entity_type,
                    hash12,
                ) in rows:
                    self.stdout.write(
                        f"  {entity_type} {public_id} {field_key}: shown {_text(shown)}, "
                        f"newest {_text(newest)}"
                    )
                    source = SourceRow(
                        UUID(str(source_id)), state, hash12 or "", kind, bool(publishable)
                    )
                    ledger.correct(
                        UUID(str(entity_id)),
                        state,
                        field_key,
                        _value(newest),
                        valid_from,
                        source,
                        _value(locator) or {},
                        REASON,
                        machine_translated=bool(translated),
                    )
                    touched.add(UUID(str(entity_id)))
                    repaired += 1
                projector = Projector(ledger)
                for entity_id in touched:
                    projector.rebuild(entity_id)
                if options["check"]:
                    raise _Rollback
        except _Rollback:
            self.stdout.write(
                self.style.WARNING(f"check only: {repaired} field(s) would be restated")
            )
            return
        self.stdout.write(self.style.SUCCESS(f"{repaired} field(s) restated"))


def _value(raw: Any) -> Any:
    return json.loads(raw) if isinstance(raw, str) else raw


def _text(raw: Any) -> str:
    return json.dumps(_value(raw), ensure_ascii=False)[:80]
