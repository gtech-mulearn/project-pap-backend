"""Synthetic works, promises, funds and loans for the tests (dev uses synthetic data only).

The real database has none of these yet, so a test writes them the way the importer does:
registry rows, identity rows, claims in the ledger and the `*_current` projection rows.
Call `Seed()` inside a test that has the database (pytest.mark.django_db).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from django.db import connection

from pap.ingest.ledger import Ledger, SourceRow
from pap.ingest.workbooks import SourceDef

STATE = "kl"
KERALA = "ocd-division/country:in/state:kl"
LONG_AGO = date(2020, 1, 1)


@dataclass(frozen=True)
class Item:
    """A record the seed wrote: its registry ID and its public ID."""

    id: UUID
    public_id: str


class Seed:
    def __init__(self) -> None:
        self.today = date.today()
        self.cursor = connection.cursor()
        self.ledger = Ledger(self.cursor, connection.connection)
        self.ledger.act_as("importer")
        self.source = self._source("official-order", "https://example.test/order.pdf")
        self.hidden_source = self._source("link-only", "https://example.test/link-only.pdf")
        self.cursor.execute(
            "UPDATE source_record SET publishable = false WHERE id = %s", (self.hidden_source.id,)
        )
        self.places = self._places()

    # ------------------------------------------------------------ plumbing

    def _source(self, key: str, url: str) -> SourceRow:
        return self.ledger.source(
            SourceDef(key, f"Test {key}", "Test department", url, "government_order"), STATE
        )

    def claims(
        self,
        item: Item,
        values: dict[str, Any],
        source: SourceRow | None = None,
        valid_from: date = LONG_AGO,
    ) -> dict[str, Any]:
        """Append one claim per field; returns the citation of each (for fact_refs)."""
        return {
            key: self.ledger.claim(
                item.id, STATE, key, value, valid_from, source or self.source, {}
            )
            for key, value in values.items()
        }

    def entity(self, public_id: str, kind: str, state: str = STATE) -> Item:
        return Item(self.ledger.entity(public_id, kind, state), public_id)

    def current(
        self, table: str, item: Item, columns: dict[str, Any], refs: dict[str, Any] | None = None
    ) -> None:
        self.ledger.upsert_current(table, item.id, item.public_id, STATE, columns, refs or {})

    # ------------------------------------------------------------ places

    def _seat(self, kind: str, number: int, parent: Item | None = None) -> Item:
        item = self.entity(f"{KERALA}/delimitation:2008/{kind}:{number}", "constituency")
        self.ledger.identity(
            "constituency",
            item.id,
            {
                "state_code": STATE,
                "seat_type_code": kind,
                "eci_number": number,
                "delimitation_year": 2008,
            },
        )
        self.current(
            "place_current",
            item,
            {
                "place_type_code": "lok_sabha_constituency"
                if kind == "pc"
                else "assembly_constituency",
                "name": {"en": f"Seat {kind.upper()} {number}"},
                "slug": f"seat-{kind}-{number}",
                "eci_number": number,
                "seat_type_code": kind,
                "delimitation_year": 2008,
                "parent_pc_id": parent.id if parent else None,
            },
        )
        return item

    def _places(self) -> dict[str, Item]:
        pc = self._seat("pc", 12)
        ac = self._seat("ac", 77, pc)
        other_ac = self._seat("ac", 78, pc)
        body = self.entity(f"{KERALA}/gp:G1", "local_body")
        self.ledger.identity(
            "local_body", body.id, {"state_code": STATE, "type_code": "gp", "lgd_code": "G1"}
        )
        self.current(
            "place_current",
            body,
            {
                "place_type_code": "local_body",
                "name": {"en": "Test Grama Panchayat"},
                "slug": "test",
                "lgd_code": "G1",
                "local_body_type_code": "gp",
            },
        )
        overlap = self.entity(f"pap-overlap:{body.public_id}@{ac.public_id}", "place_overlap")
        self.ledger.identity(
            "place_overlap",
            overlap.id,
            {
                "state_code": STATE,
                "place_id": body.id,
                "assembly_seat_id": ac.id,
                "mapping_key": "delimitation-2008",
            },
        )
        self.body_overlap = overlap
        places = {"pc": pc, "ac": ac, "other_ac": other_ac, "body": body}
        for number in (1, 2):
            ward = self.entity(f"{body.public_id}/delimitation:2025/ward:{number}", "ward")
            self.ledger.identity(
                "ward",
                ward.id,
                {
                    "state_code": STATE,
                    "local_body_id": body.id,
                    "delimitation_year": 2025,
                    "ward_number": number,
                },
            )
            self.current(
                "place_current",
                ward,
                {
                    "place_type_code": "ward",
                    "ward_number": number,
                    "delimitation_year": 2025,
                    "local_body_id": body.id,
                    "local_body_type_code": "gp",
                    "slug": f"ward-{number}",
                },
            )
            places[f"ward{number}"] = ward
        return places

    def overlap(self, place: str, seat: str, electors: int | None = None) -> Item:
        """Map a body or ward to one more Assembly seat, with the electors of that part."""
        a, b = self.places[place], self.places[seat]
        overlap = self.entity(f"pap-overlap:{a.public_id}@{b.public_id}", "place_overlap")
        self.ledger.identity(
            "place_overlap",
            overlap.id,
            {
                "state_code": STATE,
                "place_id": a.id,
                "assembly_seat_id": b.id,
                "mapping_key": "split",
            },
        )
        if electors is not None:
            self.claims(overlap, {"electors_in_part": electors})
        return overlap

    # ------------------------------------------------------------ works

    def work(
        self,
        slug: str,
        places: tuple[str, ...] = ("ward1",),
        title: str | None = None,
        due_on: date | None = None,
        multi_seat: bool | None = False,
        category: str = "road",
        scheme: Item | None = None,
        year: int | None = 2025,
        **extra: Any,
    ) -> Item:
        work = self.entity(f"pap-work:test/{slug}", "work")
        self.ledger.identity("work", work.id, {"state_code": STATE})
        refs = self.claims(work, {"title.en": title or f"Work {slug}"})
        self.current(
            "work_current",
            work,
            {
                "title": {"en": title or f"Work {slug}"},
                "category_code": category,
                "due_on": due_on,
                "is_multi_seat": multi_seat,
                "scheme_id": scheme.id if scheme else None,
                "sanction_financial_year_start": year,
                **extra,
            },
            {"title": refs["title.en"]},
        )
        for place in places:
            link = self.entity(f"pap-workplace:test/{slug}/{place}", "work_place")
            self.ledger.identity(
                "work_place",
                link.id,
                {"state_code": STATE, "work_id": work.id, "place_id": self.places[place].id},
            )
        return work

    def event(
        self,
        work: Item,
        key: str,
        kind: str | None,
        on: date | None = None,
        amount: int | None = None,
        basis: str | None = None,
        source: SourceRow | None = None,
    ) -> Item:
        """One money event of a work: a sanction, release, bill, certificate and so on."""
        event = self.entity(f"{work.public_id}/event/{key}", "money_event")
        self.ledger.identity(
            "money_event",
            event.id,
            {"state_code": STATE, "work_id": work.id, "event_key": key},
        )
        values: dict[str, Any] = {
            "event_type_code": kind,
            "event_on": on.isoformat() if on else None,
            "amount_paise": amount,
            "amount_basis_code": basis,
            "order_reference": f"GO {key}",
        }
        self.claims(event, {k: v for k, v in values.items() if v is not None}, source)
        return event

    def ago(self, days: int) -> date:
        return self.today - timedelta(days=days)

    # ------------------------------------------------------------ promises

    def topic(self, code: str, label: str) -> None:
        self.cursor.execute(
            "INSERT INTO topic (code, label) VALUES (%s, %s::jsonb) ON CONFLICT DO NOTHING",
            (code, f'{{"en": "{label}"}}'),
        )

    def manifesto(self, key: str = "m1", source: SourceRow | None = None) -> Item:
        party = self.entity("pap-party:in/aaa", "party", "in")
        self.ledger.identity("party", party.id, {"state_code": "in"})
        # A party is a national record: its projection carries the registry's state_code "in".
        self.ledger.upsert_current(
            "party_current",
            party.id,
            party.public_id,
            "in",
            {"name": {"en": "AAA"}, "short_name": {"en": "AAA"}, "slug": "aaa"},
            {},
        )
        election = self.entity("pap-election:test/kl/2026-04/ac-general", "election")
        manifesto = self.entity(f"pap-manifesto:test/{key}", "manifesto")
        self.ledger.identity(
            "manifesto",
            manifesto.id,
            {
                "state_code": STATE,
                "election_id": election.id,
                "issuer_id": party.id,
                "manifesto_key": key,
            },
        )
        self.claims(manifesto, {"title.en": f"Manifesto {key}"}, source)
        return manifesto

    def promise(
        self,
        manifesto: Item,
        number: int,
        places: tuple[str, ...] = ("ward1",),
        topic: str | None = None,
        quantity: int | None = None,
        unit: str | None = None,
    ) -> Item:
        promise = self.entity(f"pap-promise:test/{manifesto.public_id[-2:]}/{number}", "promise")
        self.ledger.identity(
            "promise",
            promise.id,
            {"state_code": STATE, "manifesto_id": manifesto.id, "sequence_no": number},
        )
        refs = self.claims(promise, {"promise_text.en": f"Promise {number}"})
        self.current(
            "promise_current",
            promise,
            {
                "manifesto_id": manifesto.id,
                "promise_text": {"en": f"Promise {number}"},
                "topic_code": topic,
                "target_quantity": quantity,
                "target_unit_code": unit,
            },
            {"promise_text": refs["promise_text.en"]},
        )
        for place in places:
            link = self.entity(f"pap-promiseplace:{promise.public_id}/{place}", "promise_place")
            self.ledger.identity(
                "promise_place",
                link.id,
                {"state_code": STATE, "promise_id": promise.id, "place_id": self.places[place].id},
            )
        return promise

    def evidence(
        self,
        promise: Item,
        key: str,
        work: Item | None = None,
        kind: str | None = None,
    ) -> Item:
        """A document or work linked to a promise (the kind of evidence is a claim)."""
        link = self.entity(f"pap-evidence:{promise.public_id}/{key}", "evidence_link")
        self.ledger.identity(
            "evidence_link",
            link.id,
            {
                "state_code": STATE,
                "promise_id": promise.id,
                "work_id": work.id if work else None,
                "evidence_source_id": self.source.id,
                "evidence_key": key,
            },
        )
        if kind:
            self.claims(link, {"evidence_kind_code": kind})
        return link

    # ------------------------------------------------------------ funds and loans

    def scheme(self, code: str, name: str, group: str = "mla_fund") -> Item:
        scheme = self.entity(f"pap-scheme:test/{code}", "fund_scheme")
        self.ledger.identity("fund_scheme", scheme.id, {"state_code": STATE, "scheme_code": code})
        self.current(
            "fund_scheme_current",
            scheme,
            {"scheme_code": code, "name": {"en": name}, "fund_group_code": group},
        )
        return scheme

    def position(
        self,
        scheme: Item,
        place: str,
        year: int,
        allocated: int | None = None,
        sanctioned: int | None = None,
        released: int | None = None,
        spent: int | None = None,
        days_ago: int = 30,
        statement_key: str = "s1",
    ) -> Item:
        recipient = self.places[place]
        suffix = "" if statement_key == "s1" else f"/{statement_key}"
        position = self.entity(
            f"pap-fundposition:test/{scheme.public_id[-8:]}/{place}/{year}{suffix}",
            "fund_position",
        )
        statement = self.ago(days_ago)
        self.ledger.identity(
            "fund_position",
            position.id,
            {
                "state_code": STATE,
                "scheme_id": scheme.id,
                "recipient_id": recipient.id,
                "financial_year_start": year,
                "statement_as_of": statement,
                "statement_key": statement_key,
            },
        )
        amounts = {
            "allocated_paise": allocated,
            "sanctioned_paise": sanctioned,
            "released_paise": released,
            "spent_paise": spent,
        }
        refs = self.claims(position, {k: v for k, v in amounts.items() if v is not None})
        self.current(
            "fund_position_current",
            position,
            {
                "scheme_id": scheme.id,
                "recipient_id": recipient.id,
                "financial_year_start": year,
                "statement_as_of": statement,
                **amounts,
            },
            refs,
        )
        return position

    def loan(
        self,
        key: str,
        lender: str,
        outstanding: int | None,
        borrowed: int | None = None,
        balance_on: date | None = None,
        rate: float | None = None,
    ) -> Item:
        body = self.places["body"]
        loan = self.entity(f"pap-loan:test/{key}", "loan")
        self.ledger.identity(
            "loan",
            loan.id,
            {"state_code": STATE, "borrower_local_body_id": body.id, "loan_key": key},
        )
        amounts = {"outstanding_paise": outstanding, "borrowed_paise": borrowed}
        refs = self.claims(loan, {k: v for k, v in amounts.items() if v is not None})
        self.current(
            "loan_current",
            loan,
            {
                "borrower_local_body_id": body.id,
                "lender_name": {"en": lender},
                "purpose": {"en": "Test purpose"},
                "balance_as_of": balance_on or self.ago(10),
                "interest_rate_pct": rate,
                "last_repayment_year": 2025,
                **amounts,
            },
            refs,
        )
        return loan
