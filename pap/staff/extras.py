"""Worked-out columns for the console's tables (notes A3, A11, A14, A15, A16, A20, A22 to
A25). Each is read when asked, never stored (rule 5); statuses and money come from the
rules engine the public API uses (pap/api/works/helpers.py, pap/api/promises/helpers.py),
so staff see the same status as the public page.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import date
from typing import Any
from uuid import UUID

from pap.staff import registry as r
from pap.staff.lists import Item, Lists, today

Extra = Callable[[Lists, list[Item]], None]


def _live(lists: Lists, kind: str) -> list[Item]:
    return [i for i in lists.items(r.KINDS[kind]) if not i.withdrawn]


def _on(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _running(start: Any, end: Any, day: date) -> bool:
    first, last = _on(start), _on(end)
    return (first is None or first <= day) and (last is None or last >= day)


def posts(lists: Lists, items: list[Item]) -> None:
    """Current holder of each post (a live term with no end), from the office terms."""
    holders: dict[str, list[str]] = defaultdict(list)
    terms = _live(lists, "office_term")
    day = today()
    for t in terms:
        if _running(t.values.get("start_on"), t.values.get("end_on"), day):
            holders[str(t.values.get("post_id"))].append(str(t.values.get("person_id")))
    lists.labels.prepare({p for ps in holders.values() for p in ps})
    for item in items:
        found = holders.get(item.public_id, [])
        item.extra["current_holders"] = [{"id": p, "label": lists.labels.label(p)} for p in found]
        item.extra["holder"] = lists.labels.label(found[0]) if found else None


def house_terms(lists: Lists, items: list[Item]) -> None:
    """Members entered (live office terms in the House term) against its seats."""
    counts = Counter(str(t.values.get("legislature_term_id")) for t in _live(lists, "office_term"))
    day = today()
    for item in items:
        entered = counts.get(item.public_id, 0)
        seats = item.values.get("seat_count")
        item.extra["members_entered"] = {
            "entered": entered,
            "seats": seats,
            "sort": entered,
        }
        item.extra["sitting"] = _running(
            item.values.get("start_on"), item.values.get("end_on"), day
        )


def elections(lists: Lists, items: list[Item]) -> None:
    """Upcoming, polled or counted (from the dates and today), contests and manifestos."""
    contests = Counter(str(c.values.get("election_id")) for c in _live(lists, "contest"))
    manifestos = Counter(str(m.values.get("election_id")) for m in _live(lists, "manifesto"))
    day = today()
    for item in items:
        poll, count = _on(item.values.get("poll_on")), _on(item.values.get("count_on"))
        if poll is None or poll > day:
            when = "upcoming"
        elif count is None or count > day:
            when = "polled"
        else:
            when = "counted"
        # Upcoming first (soonest first, undated last), then held ones newest first.
        if when == "upcoming":
            order = (0, poll.toordinal() if poll else 10**7)
        else:
            order = (1, -poll.toordinal() if poll else 0)
        item.extra["when"] = {"code": when, "label": WHEN_LABELS[when], "sort": order}
        item.extra["contests"] = contests.get(item.public_id, 0)
        item.extra["manifestos"] = manifestos.get(item.public_id, 0)


WHEN_LABELS = {"upcoming": "Upcoming", "polled": "Polled, not counted", "counted": "Counted"}


def parties(lists: Lists, items: list[Item]) -> None:
    """A party's current front (from the memberships and today); a front's member parties."""
    memberships = _live(lists, "front_membership")
    day = today()
    current = [m for m in memberships
               if _running(m.values.get("from_on"), m.values.get("to_on"), day)]  # fmt: skip
    lists.labels.prepare({str(m.values.get("front_id")) for m in current}
                         | {str(m.values.get("party_id")) for m in current})  # fmt: skip
    for item in items:
        if item.kind.code == "party":
            fronts = [str(m.values.get("front_id")) for m in current
                      if str(m.values.get("party_id")) == item.public_id]  # fmt: skip
            item.extra["current_front"] = (
                {"id": fronts[0], "label": lists.labels.label(fronts[0])} if fronts else None
            )
        else:
            members = [str(m.values.get("party_id")) for m in current
                       if str(m.values.get("front_id")) == item.public_id]  # fmt: skip
            item.extra["member_parties"] = {
                "count": len(members),
                "parties": sorted(lists.labels.label(p) or p for p in members),
                "sort": len(members),
            }


def places(lists: Lists, items: list[Item]) -> None:
    """Counts of what a place holds (wards, local bodies, Assembly seats) and its district."""
    kind = items[0].kind.code if items else None
    day = today()
    if kind == "local_body":
        wards = Counter(str(w.values.get("local_body_id")) for w in _live(lists, "ward"))
        links = [x for x in _live(lists, "local_body_district")
                 if _running(x.values.get("from_on"), x.values.get("to_on"), day)]  # fmt: skip
        district = {
            str(x.values.get("local_body_id")): str(x.values.get("district_id")) for x in links
        }
        lists.labels.prepare(district.values())
        for item in items:
            item.extra["wards"] = wards.get(item.public_id, 0)
            d = district.get(item.public_id)
            item.extra["district_now"] = {"id": d, "label": lists.labels.label(d)} if d else None
    elif kind == "district":
        links = [x for x in _live(lists, "local_body_district")
                 if _running(x.values.get("from_on"), x.values.get("to_on"), day)]  # fmt: skip
        bodies = Counter(str(x.values.get("district_id")) for x in links)
        for item in items:
            item.extra["local_bodies_now"] = bodies.get(item.public_id, 0)
    elif kind == "constituency":
        seats = Counter(str(c.values.get("parent_pc_id")) for c in _live(lists, "constituency"))
        overlaps = Counter(
            str(o.values.get("assembly_seat_id")) for o in _live(lists, "place_overlap")
        )
        for item in items:
            item.extra["assembly_seats"] = seats.get(item.public_id, 0)
            item.extra["wards_and_bodies"] = overlaps.get(item.public_id, 0)


def promises(lists: Lists, items: list[Item]) -> None:
    """Status and documented progress from the rules engine (published promises only)."""
    from pap.api.promises.helpers import promise_queryset, promise_rows

    rows = {row.entity_id: row for row in promise_rows(list(
        promise_queryset().filter(entity_id__in=[i.entity_id for i in items])
    ))}  # fmt: skip
    for item in items:
        row = rows.get(item.entity_id)
        item.extra["status"] = _status(row.status if row else None)
        item.extra["progress"] = (
            {
                "documented": _num(row.documented_quantity),
                "target": _num(row.target_quantity),
                "unit": row.target_unit,
                "evidence": row.evidence_count,
            }
            if row
            else None
        )


def works(lists: Lists, items: list[Item]) -> None:
    """Status and money from the rules engine (published works only)."""
    from pap.api.works.helpers import work_rows
    from pap.db.models import WorkCurrent

    found = list(WorkCurrent.objects.filter(entity_id__in=[i.entity_id for i in items]))
    rows = {row.entity_id: row for row in work_rows(found)}
    for item in items:
        row = rows.get(item.entity_id)
        item.extra["status"] = _status(row.status if row else None)
        item.extra["money"] = (
            {
                "sanctioned_paise": row.sanctioned_paise,
                "released_paise": row.released_paise,
                "spent_paise": row.spent_paise,
                "spent_pct_of_released": _num(row.spent_pct_of_released),
            }
            if row
            else None
        )
        item.extra["multi_seat"] = bool(item.values.get("is_multi_seat"))


def affidavits(lists: Lists, items: list[Item]) -> None:
    """Assets and liabilities per owner, summed from the lines (subtotal lines left out)."""
    totals: dict[str, dict[str, dict[str, int]]] = defaultdict(lambda: defaultdict(dict))
    for kind, side in (("affidavit_asset", "assets"), ("affidavit_liability", "liabilities")):
        for line in _live(lists, kind):
            if line.values.get("is_subtotal"):
                continue
            amount = line.values.get("amount_paise")
            if not isinstance(amount, int):
                continue
            owner = str(line.values.get("owner_code") or "unknown")
            bucket = totals[str(line.values.get("affidavit_id"))][side]
            bucket[owner] = bucket.get(owner, 0) + amount
    for item in items:
        found = totals.get(item.public_id, {})
        item.extra["totals_paise"] = {
            side: {**found.get(side, {}), "all": sum(found.get(side, {}).values())}
            for side in ("assets", "liabilities")
        }


def sources(lists: Lists, items: list[Item]) -> None:
    """Where each source is cited, whether it is a file or a link, and when it was added."""
    lists.cursor.execute(
        "SELECT source_record_id, count(*), count(DISTINCT entity_id) FROM claim "
        "WHERE source_record_id = ANY(%s::uuid[]) GROUP BY 1",
        ([str(i.entity_id) for i in items],),
    )
    cited = {UUID(str(a)): (int(b), int(c)) for a, b, c in lists.cursor.fetchall()}
    lists.cursor.execute(
        "SELECT r.id, c.hash12, r.archive_key IS NOT NULL, r.publishable, r.collected_at, "
        "r.media_type, r.size_bytes FROM source_record r "
        "LEFT JOIN source_current c ON c.entity_id = r.id WHERE r.id = ANY(%s::uuid[])",
        ([str(i.entity_id) for i in items],),
    )
    rows = {UUID(str(row[0])): row[1:] for row in lists.cursor.fetchall()}
    for item in items:
        claims, records = cited.get(item.entity_id, (0, 0))
        hash12, is_file, publishable, added, media, size = rows.get(
            item.entity_id, (None, False, None, None, None, None)
        )
        item.extra["hash12"] = hash12
        item.extra["file"] = {"media_type": media, "size_bytes": size} if is_file else None
        item.extra["link_only"] = publishable is False
        item.extra["cited"] = {"claims": claims, "records": records, "sort": records}
        item.extra["added_at"] = added.isoformat() if added else None


def meetings(lists: Lists, items: list[Item]) -> None:
    decisions = Counter(str(d.values.get("meeting_id")) for d in _live(lists, "council_decision"))
    for item in items:
        item.extra["decisions"] = decisions.get(item.public_id, 0)


# The status words of the specs (CLAUDE.md, "Promise/work status"); order = the rules' order.
STATUS_LABELS = {
    "no_record": "No official record yet",
    "in_progress": "In progress",
    "stalled": "Stalled",
    "modified": "Modified",
    "completed": "Completed",
    "dropped": "Dropped",
}


def _status(code: str | None) -> dict[str, Any]:
    if code is None:
        return {"code": None, "label": "Not published yet", "sort": len(STATUS_LABELS)}
    order = list(STATUS_LABELS)
    return {
        "code": code,
        "label": STATUS_LABELS.get(code, code),
        "sort": order.index(code) if code in order else len(order),
    }


def _num(value: Any) -> Any:
    return None if value is None else float(value)


EXTRAS: dict[str, Extra] = {
    "post": posts,
    "legislature_term": house_terms,
    "election": elections,
    "party": parties,
    "front": parties,
    "local_body": places,
    "district": places,
    "constituency": places,
    "promise": promises,
    "work": works,
    "affidavit": affidavits,
    "source_record": sources,
    "council_meeting": meetings,
}

# Default sort of each table where label order is not the best one.
DEFAULT_SORT = {
    "election": "when",
    "source_record": "-added_at",
    "office_term": "-start_on",
    "money_event": "-event_on",
    "council_meeting": "-met_on",
}
