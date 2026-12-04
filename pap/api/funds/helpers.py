"""Fund positions and loans, read when asked (no database views).

Money here is a stated position or loan balance from a published statement, shown as it was
stated. The debt of a local body is the sum of the outstanding balances of its loans.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db.models import Count, F, Max, OuterRef, QuerySet, Subquery, Sum
from django.db.models.fields.json import KeyTextTransform

from pap.db.models import FundPositionCurrent, FundSchemeCurrent, LoanCurrent, PlaceCurrent


def loans_of(body_id: UUID) -> QuerySet[LoanCurrent]:
    """The loans of a local body, by lender name."""
    return LoanCurrent.objects.filter(borrower_local_body_id=body_id).order_by(
        KeyTextTransform("en", "lender_name"), "public_id"
    )


def place_debt(place_id: UUID) -> dict[str, Any] | None:
    """Outstanding loans of a local body: {loan_count, outstanding_paise, balance_as_of}.

    None when the place has no loan on record.
    """
    found = LoanCurrent.objects.filter(borrower_local_body_id=place_id).aggregate(
        loan_count=Count("pk"),
        outstanding_paise=Sum("outstanding_paise"),
        balance_as_of=Max("balance_as_of"),
    )
    if not found["loan_count"]:
        return None
    outstanding = found["outstanding_paise"]
    return {
        "loan_count": found["loan_count"],
        "outstanding_paise": None if outstanding is None else int(outstanding),
        "balance_as_of": found["balance_as_of"],
    }


@dataclass
class PositionRow:
    """A fund position with the scheme it belongs to."""

    position: FundPositionCurrent
    scheme: dict[str, Any]


def fund_positions(place: PlaceCurrent, year: int | None) -> list[PositionRow]:
    """What the seat or local body was allocated, sanctioned, released and spent, newest
    financial year first, then by scheme name."""
    scheme_name = Subquery(
        FundSchemeCurrent.objects.filter(entity_id=OuterRef("scheme_id"))
        .annotate(name_en=KeyTextTransform("en", "name"))
        .values("name_en")[:1]
    )
    rows = FundPositionCurrent.objects.filter(recipient_id=place.entity_id)
    if year is not None:
        rows = rows.filter(financial_year_start=year)
    positions = list(
        rows.annotate(scheme_name_en=scheme_name).order_by(
            F("financial_year_start").desc(), "scheme_name_en", "public_id"
        )
    )
    schemes = {
        s.entity_id: s
        for s in FundSchemeCurrent.objects.filter(
            entity_id__in={p.scheme_id for p in positions if p.scheme_id}
        )
    }
    out: list[PositionRow] = []
    for p in positions:
        scheme = schemes.get(p.scheme_id) if p.scheme_id else None
        out.append(
            PositionRow(
                p,
                {
                    "id": scheme.public_id if scheme else None,
                    "name": scheme.name if scheme else None,
                    "group": scheme.fund_group_code if scheme else None,
                },
            )
        )
    return out
