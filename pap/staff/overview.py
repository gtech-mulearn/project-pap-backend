"""The staff dashboard (note N48, A31): every statistic of the console in one answer, in
shapes ready for charts. Everything is counted when asked, never stored (rule 5)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from pap.ingest.ledger import IS_SHOWN
from pap.shared.constants import VERIFIED_EVENT, WITHDRAWN
from pap.staff import labels as lb
from pap.staff import registry as r
from pap.staff.edits import Editor, bad
from pap.staff.lists import today

# The side-menu groups the dashboard totals are shown in (notes D16 to D25).
GROUPS: dict[str, tuple[str, ...]] = {
    "People and offices": (
        "person", "person_link", "post", "legislature_term", "office_term", "party_position",
    ),
    "Elections": ("election", "contest", "candidacy"),
    "Parties and fronts": ("front", "party", "front_membership", "party_role"),
    "Places": (
        "state", "constituency", "district", "local_body", "ward", "local_body_district",
        "place_overlap", "pin_code_ward", "boundary",
    ),
    "Manifestos and promises": (
        "manifesto", "promise", "promise_place", "evidence_link", "government_claim",
    ),
    "Works and site checks": ("work", "money_event", "work_place", "field_observation"),
    "Funds": ("fund_scheme", "fund_position", "loan"),
    "Declarations": (
        "affidavit", "affidavit_education", "affidavit_asset", "affidavit_liability",
        "affidavit_case",
    ),
    "Councils": ("council_meeting", "council_decision"),
    "Sources and reference": ("source_record", "entity_image", "organisation"),
}  # fmt: skip


def overview(editor: Editor, params: Any) -> dict[str, Any]:
    try:
        days = int(params.get("days") or 30)
    except (TypeError, ValueError) as exc:
        raise bad("`days` is a whole number") from exc
    if not 7 <= days <= 365:
        raise bad("`days` is between 7 and 365")
    state = params.get("state") or None
    cursor = editor.ledger.cursor

    # Records of every kind, live and withdrawn (a withdrawn record's latest `withdrawn`
    # claim is true).
    cursor.execute(
        "SELECT e.entity_type_code, count(*), count(*) FILTER (WHERE w.value = 'true') "
        "FROM entity e LEFT JOIN LATERAL (SELECT c.value FROM claim c WHERE c.entity_id = e.id "
        "AND c.field_key = %s ORDER BY c.valid_from DESC, c.chain_seq DESC LIMIT 1) w ON true "
        "WHERE (%s::text IS NULL OR e.state_code = %s) GROUP BY 1",
        (WITHDRAWN, state, state),
    )
    records = {kind: (int(total), int(gone)) for kind, total, gone in cursor.fetchall()}

    # Values shown now (the latest claim of each field), verified or still showing "?".
    cursor.execute(
        # The order picks the same claim as IS_SHOWN, in one pass over the claims (issue #104).
        "WITH latest AS (SELECT DISTINCT ON (c.state_code, c.entity_id, c.field_key) "
        "c.entity_id, c.id FROM claim c WHERE c.field_key <> %s "
        "ORDER BY c.state_code, c.entity_id, c.field_key, c.valid_from DESC, c.chain_seq DESC), "
        "checked AS (SELECT DISTINCT claim_id FROM claim_event WHERE event_type_code = %s) "
        "SELECT e.entity_type_code, count(k.claim_id), count(*) - count(k.claim_id) "
        "FROM latest t JOIN entity e ON e.id = t.entity_id "
        "LEFT JOIN checked k ON k.claim_id = t.id "
        "WHERE (%s::text IS NULL OR e.state_code = %s) GROUP BY 1",
        (WITHDRAWN, VERIFIED_EVENT, state, state),
    )
    values = {kind: (int(yes), int(no)) for kind, yes, no in cursor.fetchall()}

    sections = []
    totals = {"records": 0, "withdrawn": 0, "verified_values": 0, "unverified_values": 0}
    for group, kinds in GROUPS.items():
        rows = []
        for code in kinds:
            kind = r.KINDS.get(code)
            if kind is None:
                continue
            total, gone = records.get(code, (0, 0))
            yes, no = values.get(code, (0, 0))
            rows.append(
                {
                    "kind": code,
                    "label": kind.label,
                    "records": total - gone,
                    "withdrawn": gone,
                    "verified_values": yes,
                    "unverified_values": no,
                }
            )
            totals["records"] += total - gone
            totals["withdrawn"] += gone
            totals["verified_values"] += yes
            totals["unverified_values"] += no
        sections.append({"group": group, "kinds": rows})

    # Activity over the last `days` days: values added or changed, and values verified.
    start = today() - timedelta(days=days - 1)
    cursor.execute(
        "SELECT c.created_at::date, count(*) FROM claim c JOIN entity e ON e.id = c.entity_id "
        "WHERE c.created_at::date >= %s AND (%s::text IS NULL OR e.state_code = %s) GROUP BY 1",
        (start, state, state),
    )
    changed = {day: int(n) for day, n in cursor.fetchall()}
    cursor.execute(
        "SELECT v.created_at::date, count(*) FROM claim_event v JOIN claim c ON c.id = v.claim_id "
        "JOIN entity e ON e.id = c.entity_id WHERE v.event_type_code = %s "
        "AND v.created_at::date >= %s AND (%s::text IS NULL OR e.state_code = %s) GROUP BY 1",
        (VERIFIED_EVENT, start, state, state),
    )
    checked = {day: int(n) for day, n in cursor.fetchall()}
    activity = [
        {
            "date": (start + timedelta(days=i)).isoformat(),
            "values_changed": changed.get(start + timedelta(days=i), 0),
            "values_verified": checked.get(start + timedelta(days=i), 0),
        }
        for i in range(days)
    ]

    # Where checkers are needed most: the kinds with the most values showing "?".
    waiting = sorted(
        (
            {"kind": code, "label": r.KINDS[code].label, "unverified_values": no}
            for code, (_yes, no) in values.items()
            if no and code in r.KINDS
        ),
        key=lambda row: (-row["unverified_values"], row["label"]),
    )[:10]

    return {
        "as_of": today().isoformat(),
        "state": state,
        "totals": {
            **totals,
            "verified_share": _share(totals["verified_values"], totals["unverified_values"]),
        },
        "sections": sections,
        "people": _people(cursor, state),
        "waiting_for_checker": waiting,
        "activity": {"days": days, "series": activity},
        "coverage": _coverage(cursor, state),
        "queues": _queues(cursor, state),
    }


def _share(yes: int, no: int) -> float | None:
    return round(100 * yes / (yes + no), 1) if yes + no else None


def _people(cursor: Any, state: str | None) -> dict[str, Any]:
    """People published or not, and how many still lack a Malayalam name or a portrait."""
    cursor.execute(
        "SELECT count(*), count(pc.entity_id), "  # noqa: S608 - constant SQL fragments only
        "count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM claim c WHERE c.entity_id = e.id "
        "AND c.field_key = 'name.ml' AND " + IS_SHOWN + " AND c.value IS NOT NULL "
        "AND c.value <> 'null'::jsonb)), "
        "count(*) FILTER (WHERE pc.photo_file IS NOT NULL) "
        "FROM entity e LEFT JOIN person_current pc ON pc.entity_id = e.id "
        "WHERE e.entity_type_code = 'person' AND (%s::text IS NULL OR e.state_code = %s) "
        "AND NOT EXISTS (SELECT 1 FROM person_redirect p WHERE p.retired_person_id = e.id)",
        (state, state),
    )
    total, published, no_ml, portraits = (int(x) for x in cursor.fetchone())
    return {
        "total": total,
        "published": published,
        "not_published": total - published,
        "malayalam_name_missing": no_ml,
        "with_portrait": portraits,
    }


def _coverage(cursor: Any, state: str | None) -> dict[str, Any]:
    """The coverage register by dataset and state (for a stacked bar per dataset)."""
    cursor.execute(
        "SELECT c.dataset_code, c.coverage_state_code, count(*) FROM coverage_entry c "
        "JOIN entity e ON e.id = c.place_id "
        "WHERE (%s::text IS NULL OR e.state_code = %s) GROUP BY 1, 2 ORDER BY 1, 2",
        (state, state),
    )
    by_dataset: dict[str, dict[str, int]] = {}
    for dataset, code, n in cursor.fetchall():
        by_dataset.setdefault(dataset, {})[code] = int(n)
    states = sorted({code for counts in by_dataset.values() for code in counts})
    return {
        "states": [{"code": c, "label": lb.humanise(c)} for c in states],
        "datasets": [
            {
                "dataset": d,
                "label": lb.humanise(d),
                "counts": counts,
                "places": sum(counts.values()),
            }
            for d, counts in by_dataset.items()
        ],
    }


def _queues(cursor: Any, state: str | None) -> dict[str, int]:
    """Work waiting for staff: open merge cases, readers' reports and RTI requests."""
    cursor.execute("SELECT count(*) FROM merge_queue_item WHERE resolved_at IS NULL")
    merges = int(cursor.fetchone()[0])
    cursor.execute("SELECT count(*) FROM report WHERE closed_at IS NULL")
    reports = int(cursor.fetchone()[0])
    cursor.execute(
        "SELECT count(*) FROM rti_request q LEFT JOIN entity e ON e.id = q.target_entity_id "
        "WHERE q.closed_at IS NULL AND (%s::text IS NULL OR e.state_code = %s)",
        (state, state),
    )
    rti = int(cursor.fetchone()[0])
    return {"merge_cases_open": merges, "reports_open": reports, "rti_requests_open": rti}
