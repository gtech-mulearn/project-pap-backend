"""Work status and money, worked out when asked from official events (no database views).

A work's money events (orders, releases, bills, certificates) are claims on `money_event`
records. Rules (the old work_status and work_finance views):

Status, first match wins:
    dropped      a cancellation order;
    completed    a completion or utilisation certificate;
    stalled      a stop order, or a due date more than 12 months ago with the last money
                 event more than 12 months ago. This needs evidence: at least one event, and
                 a date on every event (an undated one may be recent, so it proves nothing);
    modified     a revised order;
    in_progress  any other money event (sanction, work order, release, bill, payment);
    no_record    nothing yet ("No official record yet", never "Not started"), even when the
                 due date is long past.

Promises use the same order (pap/api/promises/helpers.py).

Money:
    sanctioned   the amount of the latest sanction or revised order;
    released     the latest cumulative release if there is one, else the sum of releases;
    spent        the latest cumulative bill or payment if there is one, else their sum.

The plain rules come first so they can be tested without a database. Works located in
several seats (statewide KIIFB projects) are left out of every money total, and the money of
a work in a place split between Assembly seats is shared between them (see shares.py). A work
whose `is_multi_seat` flag is not set counts as lying in one seat.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any
from uuid import UUID

from django.db.models import OuterRef, Q, QuerySet, Subquery
from django.utils import timezone

from pap.api.common.constants import (
    STATUS_COMPLETED,
    STATUS_DROPPED,
    STATUS_IN_PROGRESS,
    STATUS_MODIFIED,
    STATUS_NO_RECORD,
    STATUS_STALLED,
)
from pap.api.common.facts import live, published_facts, shown_claims
from pap.api.common.merged import kept_ids
from pap.api.elections.helpers import as_int
from pap.api.works.constants import (
    COMPLETION_EVENTS,
    RELEASE_EVENTS,
    SANCTION_EVENTS,
    SPEND_EVENTS,
    STALL_MONTHS,
    TENTH,
)
from pap.api.works.offices import district_names, readable
from pap.api.works.shares import split_shares, work_share
from pap.db.models import (
    Claim,
    FundSchemeCurrent,
    MoneyEvent,
    OrganisationCurrent,
    PersonCurrent,
    PlaceCurrent,
    WorkCurrent,
    WorkPlace,
)
from pap.shared.constants import PLACE_NOT_STATED

# ---------------------------------------------------------------- plain rules


@dataclass
class EventRow:
    """One official order, payment or certificate of a work."""

    event_id: UUID
    public_id: str
    event_type_code: str | None
    stage_code: str | None
    event_on: date | None
    order_reference: str | None
    amount_paise: int | None
    amount_basis_code: str
    fact_refs: dict[str, Any] = field(default_factory=dict)


def months_before(day: date, months: int) -> date:
    """`day` minus whole months, the day clamped to the month's end (as PostgreSQL does)."""
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def as_date(value: Any) -> date | None:
    """A claim value as a date (claims hold ISO date text)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def work_status(due_on: date | None, events: Sequence[EventRow], today: date) -> str:
    """The status of a work from its official events (see the module note)."""
    kinds = {e.event_type_code for e in events}
    if "cancellation" in kinds:
        return STATUS_DROPPED
    if kinds & set(COMPLETION_EVENTS):
        return STATUS_COMPLETED
    cutoff = months_before(today, STALL_MONTHS)
    quiet = bool(events) and all(e.event_on is not None and e.event_on < cutoff for e in events)
    if "stop_order" in kinds or (due_on is not None and due_on < cutoff and quiet):
        return STATUS_STALLED
    if "revised_order" in kinds:
        return STATUS_MODIFIED
    if events:
        return STATUS_IN_PROGRESS
    return STATUS_NO_RECORD


def _latest(events: Iterable[EventRow], nulls_first: bool) -> list[EventRow]:
    """Newest event first; undated events last (or first, as SQL does for a plain DESC)."""
    return sorted(
        events,
        key=lambda e: (
            (e.event_on is not None) if nulls_first else (e.event_on is None),
            -(e.event_on.toordinal() if e.event_on else 0),
        ),
    )


def _running_total(events: Sequence[EventRow], types: tuple[str, ...]) -> int | None:
    rows = [e for e in events if e.event_type_code in types]
    cumulative = _latest((e for e in rows if e.amount_basis_code == "cumulative"), True)
    if cumulative and cumulative[0].amount_paise is not None:
        return cumulative[0].amount_paise
    amounts = [e.amount_paise for e in rows if e.amount_paise is not None]
    return sum(amounts) if amounts else None


@dataclass
class WorkMoney:
    sanctioned_paise: int | None
    released_paise: int | None
    spent_paise: int | None

    @property
    def spent_pct_of_released(self) -> Decimal | None:
        return pct_of(self.spent_paise, self.released_paise)


def pct_of(part: int | None, whole: int | None) -> Decimal | None:
    """part * 100 / whole to one decimal place (half up); None when it cannot be worked out."""
    if part is None or not whole:
        return None
    with localcontext() as ctx:
        ctx.prec = 40
        return (Decimal(part) * 100 / Decimal(whole)).quantize(TENTH, rounding=ROUND_HALF_UP)


def work_money(events: Sequence[EventRow]) -> WorkMoney:
    """Sanctioned, released and spent amounts from a work's events. The sanctioned amount is
    the latest one stated: a later order that names no amount does not erase it."""
    stated = (
        e for e in events if e.event_type_code in SANCTION_EVENTS and e.amount_paise is not None
    )
    sanctions = _latest(stated, False)
    return WorkMoney(
        sanctioned_paise=sanctions[0].amount_paise if sanctions else None,
        released_paise=_running_total(events, RELEASE_EVENTS),
        spent_paise=_running_total(events, SPEND_EVENTS),
    )


def sum_known(values: Iterable[int | None]) -> int | None:
    """Sum of the known amounts; None when there is none (SQL sum)."""
    known = [v for v in values if v is not None]
    return sum(known) if known else None


# ---------------------------------------------------------------- reading the records


@dataclass
class WorkRow:
    """A work as the API shows it: its record, fund, agency, status and money."""

    entity_id: UUID
    public_id: str
    title: Any
    category_code: str | None
    fund: dict[str, Any] | None
    financial_year_start: int | None
    project_reference: str | None
    carried_out_by: Any
    carried_out_by_in_source: Any
    proposed_by: dict[str, Any] | None
    status: str
    sanctioned_paise: int | None
    released_paise: int | None
    spent_paise: int | None
    spent_pct_of_released: Decimal | None
    due_on: date | None
    is_multi_seat: bool | None
    fact_refs: dict[str, Any]
    place_ids: list[UUID] = field(default_factory=list)
    events: list[EventRow] = field(default_factory=list)


def load_events(work_ids: Iterable[UUID]) -> dict[UUID, list[EventRow]]:
    """Published money events of the given works, oldest first (undated last)."""
    ids = list(work_ids)
    if not ids:
        return {}
    found = list(
        MoneyEvent.objects.filter(work_id__in=ids).values_list("id_id", "work_id", "id__public_id")
    )
    facts = published_facts(event_id for event_id, _, _ in found)
    out: dict[UUID, list[EventRow]] = defaultdict(list)
    for event_id, work_id, public_id in found:
        own = facts.get(event_id)
        if own is None:  # only events with a published field count
            continue
        f = own.facts
        out[work_id].append(
            EventRow(
                event_id=event_id,
                public_id=public_id,
                event_type_code=_text(f.get("event_type_code")),
                stage_code=_text(f.get("stage_in_record_code") or f.get("stage_code")),
                event_on=as_date(f.get("event_on")),
                order_reference=_text(f.get("order_reference")),
                amount_paise=as_int(f.get("amount_paise")),
                amount_basis_code=_text(f.get("amount_basis_code")) or "transaction",
                fact_refs=own.refs,
            )
        )
    for rows in out.values():
        rows.sort(key=_event_order)
    return out


def _event_order(event: EventRow) -> tuple[bool, date, str]:
    """Oldest first, undated last."""
    return event.event_on is None, event.event_on or date.min, event.public_id


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


def work_statuses(work_ids: Iterable[UUID]) -> dict[UUID, str]:
    """The status of each given work that is published (a work not published has none)."""
    due = dict(
        WorkCurrent.objects.filter(entity_id__in=list(work_ids)).values_list("entity_id", "due_on")
    )
    events = load_events(due)
    today = timezone.localdate()
    return {w: work_status(d, events.get(w, []), today) for w, d in due.items()}


def work_rows(works: Sequence[WorkCurrent]) -> list[WorkRow]:
    """Worked-out rows for the given works (in the given order)."""
    if not works:
        return []
    ids = [w.entity_id for w in works]
    events = load_events(ids)
    places: dict[UUID, list[UUID]] = defaultdict(list)
    for work_id, place_id in live(WorkPlace.objects.filter(work_id__in=ids)).values_list(
        "work_id", "place_id"
    ):
        places[work_id].append(place_id)
    schemes = {
        s.entity_id: s
        for s in FundSchemeCurrent.objects.filter(
            entity_id__in={w.scheme_id for w in works if w.scheme_id}
        )
    }
    orgs = {
        o.entity_id: o
        for o in OrganisationCurrent.objects.filter(
            entity_id__in={w.implementing_org_id for w in works if w.implementing_org_id}
        )
    }
    # A merged duplicate proposer reads as the person who was kept.
    proposers = {w.proposed_by_person_id for w in works if w.proposed_by_person_id}
    kept = kept_ids(proposers)
    found_people = {
        p.entity_id: p
        for p in PersonCurrent.objects.filter(
            entity_id__in={kept.get(pid, pid) for pid in proposers}
        )
    }
    people = {pid: found_people.get(kept.get(pid, pid)) for pid in proposers}
    districts = district_names(w.implementing_office_name for w in works)
    today = timezone.localdate()
    out: list[WorkRow] = []
    for w in works:
        own = events.get(w.entity_id, [])
        money = work_money(own)
        scheme = schemes.get(w.scheme_id) if w.scheme_id else None
        org = orgs.get(w.implementing_org_id) if w.implementing_org_id else None
        person = people.get(w.proposed_by_person_id) if w.proposed_by_person_id else None
        office = org.name if org and org.name is not None else w.implementing_office_name
        out.append(
            WorkRow(
                entity_id=w.entity_id,
                public_id=w.public_id,
                title=w.title,
                category_code=w.category_code,
                fund={
                    "id": scheme.public_id,
                    "name": scheme.name,
                    "group": scheme.fund_group_code,
                }
                if scheme
                else None,
                financial_year_start=w.sanction_financial_year_start,
                project_reference=w.project_reference,
                carried_out_by=readable(office, districts),
                carried_out_by_in_source=office,
                proposed_by={"id": person.public_id, "name": person.name} if person else None,
                status=work_status(w.due_on, own, today),
                sanctioned_paise=money.sanctioned_paise,
                released_paise=money.released_paise,
                spent_paise=money.spent_paise,
                spent_pct_of_released=money.spent_pct_of_released,
                due_on=w.due_on,
                is_multi_seat=w.is_multi_seat,
                fact_refs=w.fact_refs or {},
                place_ids=places.get(w.entity_id, []),
                events=own,
            )
        )
    return out


def works_in(place_ids: Iterable[UUID]) -> QuerySet[WorkCurrent]:
    """Published works located in any of the given places."""
    return WorkCurrent.objects.filter(
        entity_id__in=live(WorkPlace.objects.filter(place_id__in=list(place_ids))).values("work_id")
    )


RECOMMENDED_ON = "recommended_on"


def works_without_place(works: QuerySet[WorkCurrent]) -> QuerySet[WorkCurrent]:
    """The works still waiting for a place: no place on record that the API can show, and no
    published statement that the official record names none."""
    placed = live(WorkPlace.objects.filter(place_id__in=PlaceCurrent.objects.values("entity_id")))
    latest = (
        shown_claims()
        .filter(field_key=PLACE_NOT_STATED)
        .order_by("entity_id", "-valid_from", "-chain_seq")
        .distinct("entity_id")
        .values("id")
    )
    explained = Claim.objects.filter(Q(value=True) | Q(value="true"), id__in=latest)
    return works.exclude(entity_id__in=placed.values("work_id")).exclude(
        entity_id__in=explained.values("entity_id")
    )


def scope_work_summary(place_ids: Iterable[UUID]) -> dict[str, Any]:
    """Counts and money of the works located in any of the places, for place headers.

    Multi-seat works (for example statewide KIIFB projects) are left out so a total never
    counts one work twice. Returns work_count, completed_work_count and the money of
    money_totals().
    """
    ids = set(place_ids)
    rows = work_rows(list(works_in(ids)))
    counted = [r for r in rows if not r.is_multi_seat]
    return {
        "work_count": len(counted),
        "completed_work_count": sum(1 for r in counted if r.status == STATUS_COMPLETED),
        **money_totals(rows, ids),
    }


MONEY_FIELDS = ("sanctioned_paise", "released_paise", "spent_paise")


def money_totals(rows: Sequence[WorkRow], place_ids: set[UUID] | None) -> dict[str, int | None]:
    """The works' money summed for a scope (None: no place filter), None when none is known.

    Left out, and counted in `works_left_out` when they have an amount: multi-seat works, and
    works in a place split between seats whose share is not on record. Guessing a share, or
    counting the full amount in both seats, would state a figure no document supports.
    """
    shares = split_shares(place_ids) if place_ids is not None else {}
    amounts: dict[str, list[int | None]] = {name: [] for name in MONEY_FIELDS}
    left_out = 0
    for row in rows:
        known = any(getattr(row, name) is not None for name in MONEY_FIELDS)
        share = None if row.is_multi_seat else work_share(row.place_ids, place_ids, shares)
        if share is None:
            left_out += known
            continue
        for name in MONEY_FIELDS:
            amount = getattr(row, name)
            amounts[name].append(None if amount is None else round(amount * share))
    return {name: sum_known(found) for name, found in amounts.items()} | {
        "works_left_out": left_out
    }


def list_totals(works: QuerySet[WorkCurrent], place_ids: set[UUID] | None) -> dict[str, int | None]:
    """`sanctioned_paise` and `works_left_out` as money_totals() gives them, for a whole list.

    One query reads the type, date and amount of each money event. Building every work's row
    for two numbers made a page of one work as slow as a page of a hundred.
    """

    def shown(field_key: str) -> Subquery:
        claims = shown_claims().filter(entity_id=OuterRef("id_id"), field_key=field_key)
        return Subquery(claims.order_by("-valid_from", "-chain_seq").values("value")[:1])

    works = works.order_by()
    events: dict[UUID, list[EventRow]] = defaultdict(list)
    for event_id, work_id, public_id, kind, on, amount in (
        live(MoneyEvent.objects.filter(work_id__in=works.values("entity_id")))
        .annotate(
            shown_type=shown("event_type_code"),
            shown_on=shown("event_on"),
            shown_amount=shown("amount_paise"),
        )
        .values_list("id_id", "work_id", "id__public_id", "shown_type", "shown_on", "shown_amount")
    ):
        events[work_id].append(
            EventRow(
                event_id=event_id,
                public_id=public_id,
                event_type_code=_text(kind),
                stage_code=None,
                event_on=as_date(on),
                order_reference=None,
                amount_paise=as_int(amount),
                amount_basis_code="transaction",  # changes how much, never whether it is known
            )
        )
    shares = split_shares(place_ids) if place_ids is not None else {}
    places: dict[UUID, list[UUID]] = defaultdict(list)
    if shares:
        links = live(WorkPlace.objects.filter(work_id__in=works.values("entity_id")))
        for work_id, place_id in links.values_list("work_id", "place_id"):
            places[work_id].append(place_id)
    amounts: list[int | None] = []
    left_out = 0
    for work_id, multi_seat in works.values_list("entity_id", "is_multi_seat"):
        money = work_money(sorted(events.get(work_id, []), key=_event_order))
        share = None if multi_seat else work_share(places.get(work_id, []), place_ids, shares)
        if share is None:
            left_out += any(getattr(money, name) is not None for name in MONEY_FIELDS)
        elif money.sanctioned_paise is not None:
            amounts.append(round(money.sanctioned_paise * share))
    return {"sanctioned_paise": sum_known(amounts), "works_left_out": left_out}


def works_by_status(place_ids: Iterable[UUID]) -> dict[str, int]:
    """How many works located in any of the places have each status (multi-seat included)."""
    counts: dict[str, int] = defaultdict(int)
    for row in work_rows(list(works_in(place_ids))):
        counts[row.status] += 1
    return dict(counts)
