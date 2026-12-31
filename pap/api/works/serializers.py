"""Work payloads."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from pap.api.common.claims import source_cards, text_fact
from pap.api.common.facts import live, published_facts, source_links
from pap.api.common.fields import FactField, FactTextField
from pap.api.common.record import check_summary, last_changed_at
from pap.api.common.refs import BODY_OF_PLACE, named_place
from pap.api.observations.helpers import observations_of_work
from pap.api.observations.serializers import ObservationSerializer
from pap.api.promises.helpers import promise_queryset, promise_rows
from pap.api.works.helpers import RECOMMENDED_ON, EventRow, WorkRow
from pap.db.models import EvidenceLink, PlaceCurrent, SourceRecord
from pap.shared.constants import PLACE_NOT_STATED


class WorkSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField(source="public_id")
    title = FactTextField("title")
    category = serializers.ReadOnlyField(source="category_code")
    fund = serializers.ReadOnlyField()
    financial_year_start = serializers.ReadOnlyField()
    project_reference = serializers.ReadOnlyField()
    carried_out_by = serializers.ReadOnlyField()
    carried_out_by_in_source = serializers.ReadOnlyField()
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
    source_card = serializers.SerializerMethodField()

    def get_source(self, obj: EventRow) -> Any:
        return _event_source(obj)

    def get_source_url(self, obj: EventRow) -> Any:
        hash12 = self.get_source(obj)
        return source_links([hash12]).get(hash12) if hash12 else None

    def get_source_card(self, obj: EventRow) -> Any:
        """The order or certificate as an evidence card (type, issuer, reference, date)."""
        hash12 = self.get_source(obj)
        return source_cards(hashes=[hash12]).get(hash12) if hash12 else None


def _event_source(obj: EventRow) -> Any:
    """The short ID of the document the event cites (its type claim, else any field)."""
    own = (obj.fact_refs.get("event_type_code") or {}).get("source")
    return own or next((r["source"] for r in obj.fact_refs.values() if r.get("source")), None)


class WorkDetailSerializer(WorkSerializer):
    paper_trail = PaperTrailSerializer(many=True, read_only=True, source="events")
    places = serializers.SerializerMethodField()
    place_not_stated = serializers.SerializerMethodField()
    recommended_on = serializers.SerializerMethodField()
    location_description = serializers.SerializerMethodField()
    promises = serializers.SerializerMethodField()
    site_checks = serializers.SerializerMethodField()
    sources = serializers.SerializerMethodField()
    updated_at = serializers.SerializerMethodField()
    check = serializers.SerializerMethodField()

    def get_location_description(self, obj: WorkRow) -> Any:
        found = published_facts([obj.entity_id]).get(obj.entity_id)
        return text_fact(self.context["facts"], found, "location_description")

    def get_place_not_stated(self, obj: WorkRow) -> Any:
        """The cited statement that the official record names no place. A place found later
        wins, so this is null as soon as the work has one."""
        found = published_facts([obj.entity_id]).get(obj.entity_id)
        if found is None or found.facts.get(PLACE_NOT_STATED) not in (True, "true"):
            return None
        if self.get_places(obj):
            return None
        return self.context["facts"](True, found.refs.get(PLACE_NOT_STATED))

    def get_recommended_on(self, obj: WorkRow) -> Any:
        """The date the proposer recommended the work, as its document prints it."""
        found = published_facts([obj.entity_id]).get(obj.entity_id)
        value = found.facts.get(RECOMMENDED_ON) if found else None
        if found is None or value is None:
            return None
        return self.context["facts"](value, found.refs.get(RECOMMENDED_ON))

    def get_promises(self, obj: WorkRow) -> list[dict[str, Any]]:
        """Promises this work is linked to by a document or its proposer (never inferred)."""
        links = live(
            EvidenceLink.objects.filter(
                work_id=obj.entity_id,
                evidence_source_id__in=SourceRecord.objects.filter(publishable=True).values("id"),
            )
        ).values("promise_id")
        rows = promise_rows(list(promise_queryset().filter(entity_id__in=links)))
        facts = self.context["facts"]
        return [
            {
                "id": r.public_id,
                "text": facts.text(r.promise_text, r.fact_refs, "promise_text"),
                "status": r.status,
                "manifesto_id": r.manifesto_id,
                "issuer": r.issuer,
            }
            for r in rows
        ]

    def get_site_checks(self, obj: WorkRow) -> Any:
        """What was seen at the site: beside the official record, never replacing it."""
        rows = observations_of_work(obj.entity_id)
        return ObservationSerializer(rows, many=True, context=self.context).data

    def to_representation(self, instance: WorkRow) -> dict[str, Any]:
        data: dict[str, Any] = super().to_representation(instance)
        # Last, because it lists what every other part of the answer cites.
        data["sources"] = self._sources(instance, data)
        return data

    def get_sources(self, obj: WorkRow) -> list[dict[str, Any]]:
        return []  # filled in by to_representation

    def _sources(self, obj: WorkRow, data: dict[str, Any]) -> list[dict[str, Any]]:
        """Every document the answer cites, once each: the work's own record, its paper
        trail, the promises it is linked to and the site checks (rule 1)."""
        found = published_facts([obj.entity_id]).get(obj.entity_id)
        hashes = {r.get("source") for r in (found.refs.values() if found else [])}
        hashes |= {_event_source(e) for e in obj.events}
        hashes |= self.context["facts"].sources()
        hashes |= {card["id"] for seen in data["site_checks"] for card in seen["sources"]}
        cards = source_cards(hashes=hashes)
        return sorted(
            {c["id"]: c for c in cards.values()}.values(),
            key=lambda c: (str(c["document_on"] or ""), c["id"] or ""),
        )

    def get_updated_at(self, obj: WorkRow) -> Any:
        return last_changed_at(obj.entity_id)

    def get_check(self, obj: WorkRow) -> Any:
        return check_summary(obj.entity_id)

    def get_places(self, obj: WorkRow) -> list[dict[str, Any]]:
        rows = PlaceCurrent.objects.select_related(BODY_OF_PLACE).filter(
            entity_id__in=obj.place_ids
        )
        return [named_place(p, type=p.place_type_code) for p in rows.order_by("public_id")]


class DepartmentSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField()  # send it as ?department= on GET /works
    name = serializers.ReadOnlyField()
    name_in_source = serializers.ReadOnlyField()
    works = serializers.ReadOnlyField()
