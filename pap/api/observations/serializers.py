"""Field observation payload (site checks and ward sabha visits)."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from pap.api.common.claims import fact, text_fact
from pap.api.observations.helpers import ObservationRow
from pap.db.models import PlaceCurrent, WorkCurrent


class ObservationSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """One observation. `source_kind` is always `our_observation`: it is shown beside the
    official record and never replaces an official figure."""

    id = serializers.ReadOnlyField(source="public_id")
    kind = serializers.ReadOnlyField()
    source_kind = serializers.SerializerMethodField()
    observed_on = serializers.SerializerMethodField()
    how_known = serializers.SerializerMethodField()
    observation = serializers.SerializerMethodField()
    stage_seen = serializers.SerializerMethodField()
    work_done_pct = serializers.SerializerMethodField()
    amount_spent_stated_paise = serializers.SerializerMethodField()
    expected_on = serializers.SerializerMethodField()
    work = serializers.SerializerMethodField()
    ward = serializers.SerializerMethodField()
    sources = serializers.ReadOnlyField()

    def _fact(self, obj: ObservationRow, key: str) -> Any:
        return fact(self.context["facts"], obj.found, key)

    def get_source_kind(self, obj: ObservationRow) -> str:
        return "our_observation"

    def get_observed_on(self, obj: ObservationRow) -> Any:
        return self._fact(obj, "observed_on")

    def get_how_known(self, obj: ObservationRow) -> Any:
        return self._fact(obj, "how_known_code")

    def get_observation(self, obj: ObservationRow) -> Any:
        return text_fact(self.context["facts"], obj.found, "observation")

    def get_stage_seen(self, obj: ObservationRow) -> Any:
        return self._fact(obj, "stage_seen_code")

    def get_work_done_pct(self, obj: ObservationRow) -> Any:
        return self._fact(obj, "work_done_pct")

    def get_amount_spent_stated_paise(self, obj: ObservationRow) -> Any:
        return self._fact(obj, "amount_spent_stated_paise")

    def get_expected_on(self, obj: ObservationRow) -> Any:
        return self._fact(obj, "expected_on")

    def get_work(self, obj: ObservationRow) -> Any:
        if obj.work_id is None:
            return None
        work = WorkCurrent.objects.filter(entity_id=obj.work_id).first()
        return {"id": work.public_id, "title": work.title} if work else None

    def get_ward(self, obj: ObservationRow) -> Any:
        if obj.ward_id is None:
            return None
        ward = PlaceCurrent.objects.filter(entity_id=obj.ward_id).first()
        return {"id": ward.public_id, "name": ward.name} if ward else None
