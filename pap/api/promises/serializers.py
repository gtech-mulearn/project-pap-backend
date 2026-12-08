"""Promise payloads."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from pap.api.common.fields import FactTextField
from pap.api.promises.helpers import PromiseRow
from pap.api.works.helpers import work_rows
from pap.db.models import WorkCurrent


class PromiseSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField(source="public_id")
    text = FactTextField("promise_text")
    number = serializers.ReadOnlyField()
    topic = serializers.ReadOnlyField()
    manifesto_id = serializers.ReadOnlyField()
    issuer = serializers.ReadOnlyField()
    status = serializers.ReadOnlyField()
    evidence_count = serializers.ReadOnlyField()
    target_quantity = serializers.ReadOnlyField()
    target_unit = serializers.ReadOnlyField()


class PromiseDetailSerializer(PromiseSerializer):
    evidence = serializers.SerializerMethodField()

    def get_evidence(self, obj: PromiseRow) -> list[dict[str, Any]]:
        """The works linked to the promise, with their computed status."""
        works = list(WorkCurrent.objects.filter(entity_id__in=obj.work_ids).order_by("public_id"))
        return [
            {"work_id": w.public_id, "title": w.title, "status_code": w.status}
            for w in work_rows(works)
        ]
