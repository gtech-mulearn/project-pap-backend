"""Party payloads."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from pap.api.common.fields import FactTextField
from pap.api.common.filters import parse_filters
from pap.api.parties import helpers
from pap.api.people.serializers import PartyHolderSerializer
from pap.db.models import PartyCurrent


class PartyListSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """A party card with its seats per level; independents come last, without a name."""

    id = serializers.ReadOnlyField(source="public_id")
    name = serializers.ReadOnlyField()
    short_name = serializers.ReadOnlyField()
    slug = serializers.ReadOnlyField()
    seats = serializers.ReadOnlyField()

    def to_representation(self, instance: Any) -> Any:
        if instance["public_id"] is None:
            return {"id": None, "independent": True, "seats": instance["seats"]}
        return super().to_representation(instance)


class PartyDetailSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField(source="public_id")
    name = FactTextField("name")
    short_name = FactTextField("short_name")
    slug = serializers.ReadOnlyField()
    seats = serializers.SerializerMethodField()
    representatives = serializers.SerializerMethodField()

    def get_seats(self, obj: PartyCurrent) -> dict[str, int]:
        return helpers.seats_in_lok_sabha_seats(obj)

    def get_representatives(self, obj: PartyCurrent) -> Any:
        request = self.context.get("request")
        filters = parse_filters(request.query_params) if request is not None else None
        return PartyHolderSerializer(
            helpers.current_holders(obj, filters), many=True, context=self.context
        ).data
