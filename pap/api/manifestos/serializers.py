"""Manifesto payloads: the card (party page, place page) and the manifesto page."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from pap.api.common.claims import fact, first_source, source_cards, text_fact
from pap.api.common.record import check_summary, last_changed_at
from pap.api.manifestos.helpers import ManifestoRow, topic_labels
from pap.api.places.serializers import place_ref


class ManifestoSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField(source="public_id")
    title = serializers.SerializerMethodField()
    issuer = serializers.ReadOnlyField()
    election = serializers.SerializerMethodField()
    scope = serializers.SerializerMethodField()
    issued_on = serializers.SerializerMethodField()
    language = serializers.SerializerMethodField()
    page_count = serializers.SerializerMethodField()
    promise_count = serializers.SerializerMethodField()
    status_counts = serializers.SerializerMethodField()
    source = serializers.SerializerMethodField()

    def get_title(self, obj: ManifestoRow) -> Any:
        return text_fact(self.context["facts"], obj.found, "title")

    def get_election(self, obj: ManifestoRow) -> Any:
        e = obj.election
        if e is None:
            return None
        return {"id": e.public_id, "name": e.name, "year": e.election_year}

    def get_scope(self, obj: ManifestoRow) -> Any:
        """The local body or ward a local manifesto is for; None for a whole-state one."""
        return place_ref(obj.scope, type=obj.scope.place_type_code if obj.scope else None)

    def get_issued_on(self, obj: ManifestoRow) -> Any:
        return fact(self.context["facts"], obj.found, "issued_on")

    def get_language(self, obj: ManifestoRow) -> Any:
        return fact(self.context["facts"], obj.found, "language_tag")

    def get_page_count(self, obj: ManifestoRow) -> Any:
        return fact(self.context["facts"], obj.found, "page_count")

    def get_promise_count(self, obj: ManifestoRow) -> int:
        return len(obj.promises)

    def get_status_counts(self, obj: ManifestoRow) -> dict[str, int]:
        return obj.status_counts()

    def get_source(self, obj: ManifestoRow) -> Any:
        """The manifesto document (None when it is restricted, link-only)."""
        hash12 = first_source(obj.found)
        return source_cards(hashes=[hash12]).get(hash12) if hash12 else None


class ManifestoDetailSerializer(ManifestoSerializer):
    """The manifesto page; its promises are at /promises?manifesto={id}."""

    how_obtained = serializers.SerializerMethodField()
    topics = serializers.SerializerMethodField()
    updated_at = serializers.SerializerMethodField()
    check = serializers.SerializerMethodField()

    def get_how_obtained(self, obj: ManifestoRow) -> Any:
        return fact(self.context["facts"], obj.found, "how_obtained_code")

    def get_topics(self, obj: ManifestoRow) -> list[dict[str, Any]]:
        return obj.topic_counts(topic_labels([obj]))

    def get_updated_at(self, obj: ManifestoRow) -> Any:
        return last_changed_at(obj.entity_id)

    def get_check(self, obj: ManifestoRow) -> Any:
        return check_summary(obj.entity_id)
