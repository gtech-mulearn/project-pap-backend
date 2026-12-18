"""Work status and money, worked out when asked from official events (no database views).

A work's money events (orders, releases, bills, certificates) are claims on `money_event`
records. Rules (the old work_status and work_finance views):

Status, first match wins:
    dropped      a cancellation order;
    completed    a completion or utilisation certificate;
    stalled      a stop order, or a due date more than 12 months ago with no money event
                 in the last 12 months;
    modified     a revised order;
    in_progress  any other money event (sanction, work order, release, bill, payment);
    no_record    nothing yet ("No official record yet", never "Not started").

Money:
    sanctioned   the amount of the latest sanction or revised order;
    released     the latest cumulative release if there is one, else the sum of releases;
    spent        the latest cumulative bill or payment if there is one, else their sum.

The plain rules come first so they can be tested without a database. Works located in
several seats (statewide KIIFB projects) are left out of every per-place total.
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

from django.db.models import QuerySet
from django.utils import timezone

from pap.api.common.constants import (
    STATUS_COMPLETED,
    STATUS_DROPPED,
    STATUS_IN_PROGRESS,
    STATUS_MODIFIED,
    STATUS_NO_RECORD,
    STATUS_STALLED,
)
from pap.api.common.facts import live, published_facts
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
from pap.db.models import (
    FundSchemeCurrent,
    MoneyEvent,
    OrganisationCurrent,
    PersonCurrent,
    WorkCurrent,
    WorkPlace,
)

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
    dated = [e.event_on for e in events if e.event_on is not None]
    quiet = not dated or max(dated) < cutoff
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
    """Sanctioned, released and spent amounts from a work's events."""
    sanctions = _latest((e for e in events if e.event_type_code in SANCTION_EVENTS), False)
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
        rows.sort(key=lambda e: (e.event_on is None, e.event_on or date.min, e.public_id))
    return out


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
    today = timezone.localdate()
    out: list[WorkRow] = []
    for w in works:
        own = events.get(w.entity_id, [])
        money = work_money(own)
        scheme = schemes.get(w.scheme_id) if w.scheme_id else None
        org = orgs.get(w.implementing_org_id) if w.implementing_org_id else None
        person = people.get(w.proposed_by_person_id) if w.proposed_by_person_id else None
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
                carried_out_by=org.name
                if org and org.name is not None
                else w.implementing_office_name,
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


def scope_work_summary(place_ids: Iterable[UUID]) -> dict[str, Any]:
    """Counts and money of the works located in any of the places, for place headers.

    Multi-seat works (for example statewide KIIFB projects) are left out so a total never
    counts one work twice. Returns work_count, completed_work_count, sanctioned_paise,
    released_paise and spent_paise (the money is None when there is no work).
    """
    rows = work_rows(list(works_in(place_ids).exclude(is_multi_seat=True)))
    return {
        "work_count": len(rows),
        "completed_work_count": sum(1 for r in rows if r.status == STATUS_COMPLETED),
        "sanctioned_paise": sum_known(r.sanctioned_paise for r in rows),
        "released_paise": sum_known(r.released_paise for r in rows),
        "spent_paise": sum_known(r.spent_paise for r in rows),
    }


def works_by_status(place_ids: Iterable[UUID]) -> dict[str, int]:
    """How many works located in any of the places have each status (multi-seat included)."""
    counts: dict[str, int] = defaultdict(int)
    for row in work_rows(list(works_in(place_ids))):
        counts[row.status] += 1
    return dict(counts)
