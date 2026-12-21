"""Party payloads."""

from __future__ import annotations

from typing import Any

from django.utils import timezone
from rest_framework import serializers

from pap.api.common.fields import FactTextField
from pap.api.common.filters import parse_filters
from pap.api.parties import helpers
from pap.api.people.serializers import PartyHolderSerializer, party_ref
from pap.db.models import PartyCurrent


class PartyListSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """A party card with its seats per level; independents come last, without a name."""

    id = serializers.ReadOnlyField(source="public_id")
    kind = serializers.ReadOnlyField()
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
    kind = serializers.SerializerMethodField()
    seats = serializers.SerializerMethodField()
    fronts = serializers.SerializerMethodField()
    members = serializers.SerializerMethodField()
    manifestos = serializers.SerializerMethodField()
    representatives = serializers.SerializerMethodField()

    def get_kind(self, obj: PartyCurrent) -> str:
        return helpers.kind_of(obj)

    def _links(self, obj: PartyCurrent) -> list[dict[str, Any]]:
        facts = self.context["facts"]
        ids = {m.front_id for m in helpers.front_links(obj)} | {
            m.party_id for m in helpers.front_links(obj)
        }
        names = {p.entity_id: p for p in PartyCurrent.objects.filter(entity_id__in=ids)}
        out = []
        for m in helpers.front_links(obj):
            other = names.get(m.party_id if helpers.kind_of(obj) == "front" else m.front_id)
            out.append(
                {
                    "membership_id": m.public_id,
                    "party" if helpers.kind_of(obj) == "front" else "front": party_ref(other),
                    "from_on": facts(
                        m.from_on.isoformat() if m.from_on else None, m.refs.get("from_on")
                    ),
                    "to_on": facts(m.to_on.isoformat() if m.to_on else None, m.refs.get("to_on")),
                    "is_current": m.holds_on(timezone.localdate()),
                }
            )
        return out

    def get_fronts(self, obj: PartyCurrent) -> list[dict[str, Any]] | None:
        """For a party: the fronts it was or is in, with dates. None for a front."""
        return None if helpers.kind_of(obj) == "front" else self._links(obj)

    def get_members(self, obj: PartyCurrent) -> list[dict[str, Any]] | None:
        """For a front: its parties, with dates. None for a party."""
        return self._links(obj) if helpers.kind_of(obj) == "front" else None

    def get_manifestos(self, obj: PartyCurrent) -> Any:
        """The published manifestos the party or front issued, newest election first."""
        from pap.api.manifestos.serializers import ManifestoSerializer

        return ManifestoSerializer(
            helpers.issued_manifestos(obj), many=True, context=self.context
        ).data

    def get_seats(self, obj: PartyCurrent) -> dict[str, int]:
        return helpers.seats_in_lok_sabha_seats(obj)

    def get_representatives(self, obj: PartyCurrent) -> Any:
        request = self.context.get("request")
        filters = parse_filters(request.query_params) if request is not None else None
        return PartyHolderSerializer(
            helpers.current_holders(obj, filters), many=True, context=self.context
        ).data
