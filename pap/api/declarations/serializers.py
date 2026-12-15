"""Declaration payloads: the summary (person page, lists) and the full declaration page."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from pap.api.common.claims import fact, source_cards, text_fact
from pap.api.common.record import check_summary, last_changed_at
from pap.api.declarations.helpers import Declaration, Line
from pap.api.people.serializers import person_ref


def _election(obj: Declaration) -> dict[str, Any] | None:
    if obj.contest is None:
        return None
    election = obj.contest.election
    return {"id": election.public_id, "name": election.name, "year": election.election_year}


def _seat(obj: Declaration) -> dict[str, Any] | None:
    if obj.contest is None:
        return None
    seat = obj.contest.seat
    return {
        "id": seat.public_id,
        "name": seat.name,
        "number": seat.eci_number if seat.eci_number is not None else seat.ward_number,
        "type": seat.seat_type_code or seat.place_type_code,
    }


class DeclarationSummarySerializer(serializers.Serializer):  # type: ignore[type-arg]
    """One affidavit as the person page shows it ("₹1.9 Cr assets · ₹12 L liabilities ·
    2 pending · 0 convicted")."""

    id = serializers.ReadOnlyField(source="current.public_id")
    election = serializers.SerializerMethodField()
    seat = serializers.SerializerMethodField()
    filed_on = serializers.SerializerMethodField()
    age = serializers.SerializerMethodField()
    occupation = serializers.SerializerMethodField()
    highest_education = serializers.SerializerMethodField()
    totals = serializers.SerializerMethodField()
    declared_case_count = serializers.SerializerMethodField()
    declared_conviction_count = serializers.SerializerMethodField()

    def get_election(self, obj: Declaration) -> Any:
        return _election(obj)

    def get_seat(self, obj: Declaration) -> Any:
        return _seat(obj)

    def get_filed_on(self, obj: Declaration) -> Any:
        return fact(self.context["facts"], obj.found, "filed_on")

    def get_age(self, obj: Declaration) -> Any:
        return fact(self.context["facts"], obj.found, "age_at_filing")

    def get_occupation(self, obj: Declaration) -> Any:
        return text_fact(self.context["facts"], obj.found, "occupation")

    def get_highest_education(self, obj: Declaration) -> Any:
        return fact(self.context["facts"], obj.found, "highest_education_code")

    def get_totals(self, obj: Declaration) -> dict[str, Any]:
        return obj.totals()

    def get_declared_case_count(self, obj: Declaration) -> Any:
        return fact(self.context["facts"], obj.found, "declared_case_count")

    def get_declared_conviction_count(self, obj: Declaration) -> Any:
        return fact(self.context["facts"], obj.found, "declared_conviction_count")


class DeclarationSerializer(DeclarationSummarySerializer):
    """The full declaration page."""

    person = serializers.SerializerMethodField()
    party = serializers.SerializerMethodField()
    name_in_affidavit = serializers.SerializerMethodField()
    education = serializers.SerializerMethodField()
    assets = serializers.SerializerMethodField()
    liabilities = serializers.SerializerMethodField()
    cases = serializers.SerializerMethodField()
    source = serializers.SerializerMethodField()
    updated_at = serializers.SerializerMethodField()
    check = serializers.SerializerMethodField()

    def _f(self, line: Line, key: str) -> Any:
        return fact(self.context["facts"], line.found, key)

    def _t(self, line: Line, key: str) -> Any:
        return text_fact(self.context["facts"], line.found, key)

    def get_person(self, obj: Declaration) -> Any:
        return person_ref(obj.person) if obj.person is not None else None

    def get_party(self, obj: Declaration) -> Any:
        candidate = obj.candidate
        if candidate is None:
            return None
        return self.context["facts"](candidate.party, candidate.fact_refs.get("party_id"))

    def get_name_in_affidavit(self, obj: Declaration) -> Any:
        return fact(self.context["facts"], obj.found, "name_in_affidavit")

    def get_education(self, obj: Declaration) -> list[dict[str, Any]]:
        return [
            {
                "id": line.public_id,
                "qualification": self._t(line, "qualification"),
                "institution": self._t(line, "institution"),
                "year": self._f(line, "year"),
            }
            for line in obj.education
        ]

    def get_assets(self, obj: Declaration) -> list[dict[str, Any]]:
        return [
            {
                "id": line.public_id,
                "kind": line.get("asset_kind_code"),
                "type": line.get("asset_type_code"),
                "owner": line.get("owner_code"),
                "amount_paise": self._f(line, "amount_paise"),
                "description": self._t(line, "description"),
                "is_subtotal": line.get("is_subtotal") is True,
            }
            for line in obj.assets
        ]

    def get_liabilities(self, obj: Declaration) -> list[dict[str, Any]]:
        return [
            {
                "id": line.public_id,
                "type": line.get("liability_type_code"),
                "owner": line.get("owner_code"),
                "amount_paise": self._f(line, "amount_paise"),
                "description": self._t(line, "description"),
            }
            for line in obj.liabilities
        ]

    def get_cases(self, obj: Declaration) -> list[dict[str, Any]]:
        """Cases as declared. `court_check` is the team's later look at the court record:
        shown beside the declared status, never instead of it."""
        out = []
        for line in obj.cases:
            check = None
            if line.get("court_status_code") is not None:
                check = {
                    "status": self._f(line, "court_status_code"),
                    "checked_on": line.get("status_checked_on"),
                    "next_hearing_on": line.get("next_hearing_on"),
                    "judgment_on": line.get("judgment_on"),
                }
            out.append(
                {
                    "id": line.public_id,
                    "case_number": self._f(line, "case_number"),
                    "court": self._t(line, "court"),
                    "police_station": self._t(line, "police_station"),
                    "sections": self._f(line, "sections"),
                    "declared_status": self._f(line, "declared_status_code"),
                    "convicted": self._f(line, "convicted"),
                    "sentence": self._t(line, "sentence"),
                    "court_check": check,
                }
            )
        return out

    def get_source(self, obj: Declaration) -> Any:
        source_id = obj.current.source_record_id
        return source_cards([source_id]).get(source_id) if source_id else None

    def get_updated_at(self, obj: Declaration) -> Any:
        return last_changed_at(obj.current.entity_id)

    def get_check(self, obj: Declaration) -> Any:
        return check_summary(obj.current.entity_id)
