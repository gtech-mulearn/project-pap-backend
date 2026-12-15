"""Promise payloads."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from rest_framework import serializers

from pap.api.common.claims import fact, text_fact
from pap.api.common.fields import FactTextField
from pap.api.common.record import check_summary, last_changed_at
from pap.api.places.serializers import place_ref
from pap.api.promises import detail
from pap.api.promises.helpers import PromiseRow
from pap.api.works.helpers import work_rows
from pap.db.models import WorkCurrent


def progress(row: PromiseRow) -> dict[str, Any] | None:
    """Documented progress toward a quantified promise ("120 of 500 homes"), or None."""
    if not row.target_quantity:
        return None
    done = row.documented_quantity
    share = None
    if done is not None:
        share = float(min(done / row.target_quantity, Decimal(1)))
    return {
        "documented_quantity": done,
        "target_quantity": row.target_quantity,
        "unit": row.target_unit,
        "share": None if share is None else round(share, 4),
    }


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
    progress = serializers.SerializerMethodField()

    def get_progress(self, obj: PromiseRow) -> Any:
        return progress(obj)


class PromiseDetailSerializer(PromiseSerializer):
    evidence = serializers.SerializerMethodField()
    timeline = serializers.SerializerMethodField()
    government_statements = serializers.SerializerMethodField()
    places = serializers.SerializerMethodField()
    manifesto = serializers.SerializerMethodField()
    manifesto_page = serializers.SerializerMethodField()
    department = serializers.SerializerMethodField()
    due_on = serializers.SerializerMethodField()
    updated_at = serializers.SerializerMethodField()
    check = serializers.SerializerMethodField()

    def get_evidence(self, obj: PromiseRow) -> list[dict[str, Any]]:
        """The works linked to the promise, with their computed status."""
        works = list(WorkCurrent.objects.filter(entity_id__in=obj.work_ids).order_by("public_id"))
        return [
            {"work_id": w.public_id, "title": w.title, "status_code": w.status}
            for w in work_rows(works)
        ]

    def get_timeline(self, obj: PromiseRow) -> list[dict[str, Any]]:
        """Every evidence document, oldest first: kind, date, stated quantity, work, source."""
        facts = self.context["facts"]
        return [
            {
                "id": item.public_id,
                "kind": item.kind,
                "event_on": fact(facts, item.found, "event_on"),
                "documented_quantity": fact(facts, item.found, "documented_quantity"),
                "is_cumulative": fact(facts, item.found, "is_cumulative"),
                "order_target": fact(facts, item.found, "order_target"),
                "work": item.work,
                "source": item.source,
            }
            for item in detail.evidence_items(obj)
        ]

    def get_government_statements(self, obj: PromiseRow) -> list[dict[str, Any]]:
        """The government's own statements, shown beside the documented status and never
        merged into it."""
        facts = self.context["facts"]
        return [
            {
                "id": s.public_id,
                "issued_by": text_fact(facts, s.found, "issued_by"),
                "statement": text_fact(facts, s.found, "statement"),
                "issued_on": fact(facts, s.found, "issued_on"),
                "period_from": fact(facts, s.found, "period_from"),
                "period_to": fact(facts, s.found, "period_to"),
                "stated_figure": fact(facts, s.found, "stated_figure"),
                "stated_total": fact(facts, s.found, "stated_total"),
                "source": s.source,
            }
            for s in detail.government_statements(obj.entity_id)
        ]

    def get_places(self, obj: PromiseRow) -> list[Any]:
        return [
            place_ref(p, type=p.seat_type_code or p.place_type_code)
            for p in detail.promise_places(obj.entity_id)
        ]

    def get_manifesto(self, obj: PromiseRow) -> Any:
        return detail.manifesto_of(obj)

    def get_manifesto_page(self, obj: PromiseRow) -> Any:
        return detail.manifesto_page(obj.entity_id)

    def get_department(self, obj: PromiseRow) -> Any:
        return detail.department_of(obj.entity_id)

    def get_due_on(self, obj: PromiseRow) -> Any:
        if obj.due_on is None:
            return None
        return self.context["facts"](obj.due_on, obj.fact_refs.get("due_on"))

    def get_updated_at(self, obj: PromiseRow) -> Any:
        return last_changed_at(obj.entity_id)

    def get_check(self, obj: PromiseRow) -> Any:
        return check_summary(obj.entity_id)
