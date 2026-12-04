"""Work payloads."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from pap.api.common.facts import source_links
from pap.api.common.fields import FactField, FactTextField
from pap.api.works.helpers import EventRow, WorkRow
from pap.db.models import PlaceCurrent


class WorkSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField(source="public_id")
    title = FactTextField("title")
    category = serializers.ReadOnlyField(source="category_code")
    fund = serializers.ReadOnlyField()
    financial_year_start = serializers.ReadOnlyField()
    project_reference = serializers.ReadOnlyField()
    carried_out_by = serializers.ReadOnlyField()
    proposed_by = serializers.ReadOnlyField()
    status = serializers.ReadOnlyField()
    sanctioned_paise = serializers.ReadOnlyField()
    released_paise = serializers.ReadOnlyField()
    spent_paise = serializers.ReadOnlyField()
    spent_pct_of_released = serializers.ReadOnlyField()
    due_on = serializers.ReadOnlyField()
    is_multi_seat = serializers.ReadOnlyField()


class PaperTrailSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """One order, payment or certificate in the work's paper trail."""

    type = serializers.ReadOnlyField(source="event_type_code")
    stage = serializers.ReadOnlyField(source="stage_code")
    on = serializers.ReadOnlyField(source="event_on")
    order_reference = serializers.ReadOnlyField()
    amount_paise = FactField("amount_paise")
    source = serializers.SerializerMethodField()
    source_url = serializers.SerializerMethodField()

    def get_source(self, obj: EventRow) -> Any:
        return (obj.fact_refs.get("event_type_code") or {}).get("source")

    def get_source_url(self, obj: EventRow) -> Any:
        hash12 = self.get_source(obj)
        return source_links([hash12]).get(hash12) if hash12 else None


class WorkDetailSerializer(WorkSerializer):
    paper_trail = PaperTrailSerializer(many=True, read_only=True, source="events")
    places = serializers.SerializerMethodField()

    def get_places(self, obj: WorkRow) -> list[dict[str, Any]]:
        rows = PlaceCurrent.objects.filter(entity_id__in=obj.place_ids).order_by("public_id")
        return [{"id": p.public_id, "name": p.name, "type": p.place_type_code} for p in rows]
