"""Place endpoints (Django REST framework generic views and mixins).

GET /places                          list, filter by type, parent (directly below), within
                                     (anywhere inside), slug (exact), q, and the official
                                     codes lgd_code and eci_number (exact)
GET /places/{id}                     the place page
GET /places/{id}/representatives     who represents it (?level=all|mp,mla,...
                                     ?year= ?tenure= ?election_type=)
GET /places/{id}/wards               a local body's ward grid
GET /places/{id}/composition         seats per party in a local council
GET /places/{id}/terms               the seat's terms, newest first
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from django.db.models import Q, QuerySet
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce
from rest_framework import generics

from pap.api.common.constants import LEVEL_ORDER, STRIP_LEVELS
from pap.api.common.facts import live
from pap.api.common.filters import PEOPLE_FILTERS, parse_filters
from pap.api.common.mixins import ApiViewMixin, NoHistoryMixin
from pap.api.people.holdings import current_holding_rows, holding_rows, holdings, no_party
from pap.api.people.serializers import RepresentativeSerializer
from pap.api.places import serializers as s
from pap.api.places.browse import child_ids
from pap.api.places.codes import eci_number, has_lgd_code
from pap.api.places.helpers import descendant_ids, get_place, place_rows
from pap.api.places.representatives import representatives_of
from pap.db.models import LegislatureTerm, PlaceCurrent
from pap.shared.constants import (
    PLACE_DISTRICT,
    PLACE_LOCAL_BODY,
    PLACE_STATE,
    PLACE_TYPES,
    ROLE_MLA,
    ROLE_MP,
    WARD_ROLES,
)
from pap.util.response import bad_request

LISTED_TYPES = (PLACE_STATE, *PLACE_TYPES, PLACE_DISTRICT)


class PlaceListView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    query_names = frozenset({"type", "parent", "within", "slug", "q", "lgd_code", "eci_number"})
    serializer_class = s.PlaceListSerializer
    page_rows: list[PlaceCurrent]

    def paginate_queryset(self, queryset: Any) -> Any:
        self.page_rows = list(super().paginate_queryset(queryset) or [])
        return self.page_rows

    def get_serializer_context(self) -> dict[str, Any]:
        # Heads and counts of the whole page together: asking per row made 100 wards take 5 s.
        return {**super().get_serializer_context(), "cards": s.PlaceCards(self.page_rows)}

    def get_queryset(self) -> QuerySet[PlaceCurrent]:
        params = self.request.query_params
        rows = place_rows()
        if params.get("type"):
            if params["type"] not in LISTED_TYPES:
                raise bad_request(f"type must be one of: {', '.join(LISTED_TYPES)}")
            rows = rows.filter(place_type_code=params["type"])
        if params.get("slug"):
            rows = rows.filter(slug=params["slug"])
        if params.get("lgd_code"):
            rows = rows.filter(has_lgd_code(params["lgd_code"]))
        if params.get("eci_number"):
            rows = rows.filter(eci_number=eci_number(params["eci_number"]))
        if params.get("parent"):
            rows = rows.filter(entity_id__in=child_ids(get_place(params["parent"])))
        if params.get("within"):
            within = get_place(params["within"])
            rows = rows.filter(entity_id__in=descendant_ids(within) - {within.entity_id})
        if params.get("q"):
            q = params["q"]
            rows = rows.filter(Q(name__en__icontains=q) | Q(name__ml__icontains=q))
        return rows.order_by(
            "place_type_code",
            Coalesce("eci_number", "ward_number"),
            KeyTextTransform("en", "name"),
            "public_id",
        )


class PlaceDetailView(NoHistoryMixin, ApiViewMixin, generics.RetrieveAPIView):
    serializer_class = s.PlaceDetailSerializer

    def get_object(self) -> PlaceCurrent:
        return get_place(self.kwargs["public_id"])


class PlaceRepresentativesView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    query_names = PEOPLE_FILTERS | {"level"}
    serializer_class = RepresentativeSerializer

    pagination_class = None

    def get_queryset(self) -> list[Any]:
        place = get_place(self.kwargs["public_id"])
        level = self.request.query_params.get("level")
        levels = None if level == "all" else (tuple(level.split(",")) if level else STRIP_LEVELS)
        if levels and not set(levels) <= set(LEVEL_ORDER):
            raise bad_request(f"level must be `all`, or any of: {', '.join(LEVEL_ORDER)}")
        return representatives_of(place, levels, parse_filters(self.request.query_params))


class PlaceWardsView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    serializer_class = s.WardSerializer
    pagination_class = None

    def get_queryset(self) -> list[Any]:
        body = get_place(self.kwargs["public_id"])
        if body.place_type_code != PLACE_LOCAL_BODY:
            raise bad_request("wards are listed for a local body")
        wards = list(
            PlaceCurrent.objects.filter(
                local_body_id=body.entity_id, place_type_code="ward"
            ).order_by("ward_number")
        )
        members: dict[Any, Any] = {}
        for holding in holdings(
            current_holding_rows().filter(
                place_id__in=[w.entity_id for w in wards], post__post__role_code__in=WARD_ROLES
            )
        ):
            members.setdefault(holding.place.entity_id, holding)
        return [SimpleNamespace(place=w, holding=members.get(w.entity_id)) for w in wards]


class PlaceCompositionView(NoHistoryMixin, ApiViewMixin, generics.RetrieveAPIView):
    serializer_class = s.CompositionSerializer

    def get_object(self) -> dict[str, Any]:
        body = get_place(self.kwargs["public_id"])
        return council_composition(body)


class PlaceTermsView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    pagination_class = None

    def get_serializer_class(self) -> Any:
        return (
            s.BodyTermSerializer
            if self._place().place_type_code == PLACE_LOCAL_BODY
            else s.TermSerializer
        )

    def _place(self) -> PlaceCurrent:
        if not hasattr(self, "_place_row"):
            self._place_row = get_place(self.kwargs["public_id"])
        return self._place_row  # type: ignore[no-any-return]

    def get_queryset(self) -> list[Any]:
        place = self._place()
        if place.place_type_code == PLACE_LOCAL_BODY:
            ward_ids = PlaceCurrent.objects.filter(
                local_body_id=place.entity_id, place_type_code="ward"
            ).values("entity_id")
            keys = {
                h.term_key
                for h in holdings(holding_rows().filter(place_id__in=ward_ids))
                if h.term_key
            }
            return [SimpleNamespace(term_key=k) for k in sorted(keys, reverse=True)]
        rows = holdings(
            holding_rows().filter(
                place_id=place.entity_id, post__post__role_code__in=(ROLE_MLA, ROLE_MP)
            )
        )
        return sorted(
            rows,
            key=lambda h: ((h.term_key or ""), (h.person.name or {}).get("en", "")),
            reverse=True,
        )


def council_composition(body: PlaceCurrent) -> dict[str, Any]:
    """Seats per party in the body's current council, counted from its ward members."""
    from collections import Counter

    terms = {
        t.id_id: t
        for t in live(
            LegislatureTerm.objects.filter(body_code="local_council", body_place_id=body.entity_id)
        )
    }
    rows = holdings(
        current_holding_rows().filter(
            legislature_term_id__in=list(terms), post__post__role_code__in=WARD_ROLES
        )
    )
    if not rows:
        return {"term": None, "seat_total": None, "majority_needed": None, "parties": []}
    term_ids = {h.legislature_term_id for h in rows if h.legislature_term_id}
    latest = max(term_ids, key=lambda i: terms[i].term_key)
    seats: Counter[Any] = Counter()
    party_of: dict[Any, Any] = {}
    for h in rows:
        if h.legislature_term_id == latest:
            key = h.party.public_id if h.party else h.is_independent
            seats[key] += 1
            party_of[key] = h.party
    total = PlaceCurrent.objects.filter(
        local_body_id=body.entity_id, place_type_code="ward"
    ).count()
    parties: list[dict[str, Any]] = [
        {
            "party": {"id": key, "short_name": party_of[key].short_name}
            if isinstance(key, str)
            else no_party(bool(key)),
            "seat_count": count,
        }
        for key, count in seats.items()
    ]
    parties.sort(
        key=lambda p: (
            p["party"]["id"] is None,
            p["party"].get("independent") is False,
            (p["party"].get("short_name") or {}).get("en", ""),
        )
    )
    return {
        "term": terms[latest].term_key,
        "seat_total": total,
        "majority_needed": total // 2 + 1,
        "parties": parties,
    }
