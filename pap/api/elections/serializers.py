"""Election, contest and candidate payloads."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from pap.api.common.fields import FactField
from pap.api.common.refs import named_place, slug_is_shared
from pap.api.elections.helpers import CandidateRow, ContestRow, contest_list
from pap.db.models import ElectionCurrent


class ElectionSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField(source="public_id")
    name = serializers.ReadOnlyField()
    type = serializers.ReadOnlyField(source="election_type_code")
    year = serializers.ReadOnlyField(source="election_year")
    poll_on = serializers.ReadOnlyField(source="poll_from")
    count_on = serializers.ReadOnlyField()
    authority = serializers.ReadOnlyField(source="authority_code")


class ElectionDetailSerializer(ElectionSerializer):
    contests = serializers.SerializerMethodField()

    def get_contests(self, obj: ElectionCurrent) -> Any:
        return ContestSerializer(
            contest_list(obj.public_id, None, None), many=True, context=self.context
        ).data


class CandidateSerializer(serializers.Serializer):  # type: ignore[type-arg]
    candidacy_id = serializers.ReadOnlyField()
    person = serializers.SerializerMethodField()
    name_on_ballot = FactField("name_on_ballot")
    party = FactField("party", key="party_id")
    symbol = FactField("symbol", key="symbol.en")
    age_at_election = FactField("age_at_election")
    evm_votes = FactField("evm_votes", key="votes_evm")
    postal_votes = FactField("postal_votes", key="votes_postal")
    votes = FactField("votes", key="votes_total")
    vote_share_pct = serializers.ReadOnlyField()
    position = serializers.ReadOnlyField()
    declared_winner = serializers.SerializerMethodField()

    def get_person(self, obj: CandidateRow) -> dict[str, Any]:
        person = obj.person
        return {
            "id": person.public_id if person else None,
            "name": person.name if person else None,
            "slug": person.slug if person else None,
            "slug_is_shared": slug_is_shared(person) if person else None,
        }

    def get_declared_winner(self, obj: CandidateRow) -> Any:
        if obj.declared_winner is None:
            return None
        if not obj.declared_winner:
            return {"value": False}
        return self.context["facts"](True, obj.fact_refs.get("result"))


class ContestSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """A contest with its totals; the candidates come with it when the row has them."""

    id = serializers.ReadOnlyField(source="public_id")
    election = serializers.SerializerMethodField()
    seat = serializers.SerializerMethodField()
    electors = FactField("electors")
    votes_polled = FactField("votes_polled", key="total_votes_polled")
    valid_votes = FactField("valid_votes")
    valid_votes_calculated = serializers.ReadOnlyField()
    nota_votes = FactField("nota_votes")
    rejected_votes = FactField("rejected_votes")
    tendered_votes = FactField("tendered_votes")
    turnout_pct = serializers.ReadOnlyField()
    margin_votes = serializers.ReadOnlyField()
    margin_pct_points = serializers.ReadOnlyField()
    candidates = CandidateSerializer(many=True, read_only=True)

    def get_election(self, obj: ContestRow) -> dict[str, Any]:
        return {
            "id": obj.election.public_id,
            "name": obj.election.name,
            "year": obj.election.election_year,
            "count_on": obj.election.count_on,
        }

    def get_seat(self, obj: ContestRow) -> dict[str, Any]:
        return named_place(obj.seat, number=obj.seat.eci_number, type=obj.seat.seat_type_code)

    def to_representation(self, instance: ContestRow) -> dict[str, Any]:
        data: dict[str, Any] = super().to_representation(instance)
        if instance.candidates is None:
            data.pop("candidates", None)
        return data
