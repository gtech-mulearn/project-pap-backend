"""One rule decides the value shown, and the ledger, the staff screens and the database agree."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.utils import timezone

from pap.api.works.tests.seed import Item, Seed
from pap.ingest.ledger import verify_chain
from pap.ingest.projector import shown_claims
from pap.staff.edits import Editor
from pap.staff.verify import waiting_ids

pytestmark = [pytest.mark.db, pytest.mark.django_db]

REASON = {"en": "Checked against the source."}


def _supersedes(claim_id: str) -> Any:
    with connection.cursor() as cursor:
        cursor.execute("SELECT supersedes_claim_id FROM claim WHERE id = %s", (claim_id,))
        return cursor.fetchone()[0]


def _name(seed: Seed, person: Item, name: str, day: date) -> str:
    return str(seed.claims(person, {"name.en": name}, valid_from=day)["name.en"]["claim"])


def test_an_older_value_loaded_later_replaces_nothing(client: Client) -> None:
    seed = Seed()
    person = seed.entity("pap-person:test-uma", "person")
    newer = _name(seed, person, "Uma Thomas", date(2026, 5, 21))
    older = _name(seed, person, "UMA THOMAS", date(2022, 6, 3))
    shown = shown_claims(seed.ledger, person.id, "kl")["name.en"]
    assert str(shown.claim_id) == newer
    assert _supersedes(older) is None
    # The next real change replaces the value shown, not the last one written.
    latest = _name(seed, person, "Uma T.", date(2026, 6, 1))
    assert str(_supersedes(latest)) == newer
    assert verify_chain(seed.cursor) == []
    changes = client.get("/api/v1/changes").json()["data"]
    assert [(c["old_value"], c["new_value"]) for c in changes if c["id"] == person.public_id] == [
        (None, "Uma Thomas"),
        (None, "UMA THOMAS"),
        ("Uma Thomas", "Uma T."),
    ]


def test_the_value_shown_can_be_verified_even_if_marked_superseded() -> None:
    """The claims of earlier loads: an older-dated claim that names the shown one as replaced."""
    seed = Seed()
    person = seed.entity("pap-person:test-uma", "person")
    newer = _name(seed, person, "Uma Thomas", date(2026, 5, 21))
    older = _name(seed, person, "UMA THOMAS", date(2022, 6, 3))
    seed.cursor.execute("SET LOCAL session_replication_role = replica")  # write the old mark
    seed.cursor.execute(
        "UPDATE claim SET supersedes_claim_id = %s, supersession_reason = %s WHERE id = %s",
        (newer, '{"en": "A newer source record gives a new value."}', older),
    )
    seed.cursor.execute("SET LOCAL session_replication_role = DEFAULT")
    editor = Editor(connection.cursor(), connection.connection)
    assert waiting_ids(editor, "person", 10)[0] == [person.public_id]
    assert seed.ledger.verify("kl", [UUID(older)], REASON) == 0
    with pytest.raises(IntegrityError), transaction.atomic():
        seed.cursor.execute(
            "INSERT INTO claim_event (state_code, claim_id, event_type_code, reason, event_key) "
            "VALUES ('kl', %s, 'verified', %s, 'direct')",
            (older, '{"en": "x"}'),
        )
    assert seed.ledger.verify("kl", [UUID(newer)], REASON) == 1
    assert waiting_ids(editor, "person", 10)[0] == []


def test_a_value_is_never_dated_after_the_day_it_is_recorded() -> None:
    """A future date in a sheet must not hide the values recorded until that day."""
    seed = Seed()
    today = timezone.localdate()
    person = seed.entity("pap-person:test-uma", "person")
    _name(seed, person, "Uma Tomas", today + timedelta(days=400))
    assert shown_claims(seed.ledger, person.id, "kl")["name.en"].valid_from == today
    corrected = _name(seed, person, "Uma Thomas", today)
    shown = shown_claims(seed.ledger, person.id, "kl")["name.en"]
    assert str(shown.claim_id) == corrected
    assert verify_chain(seed.cursor) == []
