"""Fund position, loan and debt payloads."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rest_framework import serializers

from pap.api.common.constants import COVERAGE_AVAILABLE, COVERAGE_NOT_ADDED
from pap.api.common.fields import FactField
from pap.api.funds.helpers import PositionRow
from pap.db.models import LoanCurrent, PlaceCurrent


class LoanSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField(source="public_id")
    lender = serializers.ReadOnlyField(source="lender_name")
    purpose = serializers.ReadOnlyField()
    borrowed_paise = FactField("borrowed_paise")
    outstanding_paise = FactField("outstanding_paise")
    interest_rate_pct = serializers.ReadOnlyField()
    as_of = serializers.ReadOnlyField(source="balance_as_of")
    last_repayment_year = serializers.ReadOnlyField()


class LoansSerializer(serializers.Serializer):  # type: ignore[type-arg]
    debt = serializers.ReadOnlyField()
    loans = LoanSerializer(many=True, read_only=True)


class PositionSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField(source="position.public_id")
    fund = serializers.ReadOnlyField(source="scheme")
    financial_year_start = serializers.ReadOnlyField(source="position.financial_year_start")
    as_of = serializers.ReadOnlyField(source="position.statement_as_of")
    is_latest = serializers.ReadOnlyField()
    allocated_paise = serializers.SerializerMethodField()
    sanctioned_paise = serializers.SerializerMethodField()
    released_paise = serializers.SerializerMethodField()
    spent_paise = serializers.SerializerMethodField()

    def _fact(self, obj: PositionRow, name: str) -> Any:
        refs = obj.position.fact_refs or {}
        return self.context["facts"](getattr(obj.position, name), refs.get(name))

    def get_allocated_paise(self, obj: PositionRow) -> Any:
        return self._fact(obj, "allocated_paise")

    def get_sanctioned_paise(self, obj: PositionRow) -> Any:
        return self._fact(obj, "sanctioned_paise")

    def get_released_paise(self, obj: PositionRow) -> Any:
        return self._fact(obj, "released_paise")

    def get_spent_paise(self, obj: PositionRow) -> Any:
        return self._fact(obj, "spent_paise")


@dataclass
class FundsPage:
    """What GET /funds shows for one seat or local body."""

    place: PlaceCurrent
    positions: list[PositionRow]
    loans: list[LoanCurrent]


class FundsSerializer(serializers.Serializer):  # type: ignore[type-arg]
    place = serializers.SerializerMethodField()
    positions = PositionSerializer(many=True, read_only=True)
    loans = LoanSerializer(many=True, read_only=True)
    coverage = serializers.SerializerMethodField()

    def get_place(self, obj: FundsPage) -> dict[str, Any]:
        return {"id": obj.place.public_id, "name": obj.place.name}

    def get_coverage(self, obj: FundsPage) -> dict[str, str]:
        return {"funds": COVERAGE_AVAILABLE if obj.positions else COVERAGE_NOT_ADDED}
