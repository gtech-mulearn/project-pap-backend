"""Place payloads: the card (list item) and the full place page."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any
from uuid import UUID

from django.core.exceptions import ObjectDoesNotExist
from rest_framework import serializers

from pap.api.common.constants import LEVEL_BY_ROLE, STRIP_LEVELS
from pap.api.common.fields import FactField, FactTextField
from pap.api.common.record import check_summary, last_changed_at
from pap.api.funds.helpers import place_debt
from pap.api.observations.helpers import WARD_SABHA_VISIT, observations_in_wards
from pap.api.observations.serializers import ObservationSerializer
from pap.api.people.holdings import Holding, current_holding_rows, holdings
from pap.api.people.serializers import RepresentativeSerializer, party_value, person_ref
from pap.api.places import helpers
from pap.api.places.representatives import representatives_of
from pap.api.promises.helpers import scope_promise_summary
from pap.api.works.helpers import scope_work_summary
from pap.db.models import PlaceCurrent
from pap.shared.constants import (
    LEVEL_LOCAL_BODY_HEAD,
    LEVEL_MLA,
    LEVEL_MP,
    LEVEL_WARD_MEMBER,
    PLACE_LOCAL_BODY,
    PLACE_WARD,
)

# The office whose holder heads each kind of place on a list card.
HEAD_LEVEL = {"pc": LEVEL_MP, "ac": LEVEL_MLA}
HEAD_LEVEL_BY_TYPE = {PLACE_LOCAL_BODY: LEVEL_LOCAL_BODY_HEAD, PLACE_WARD: LEVEL_WARD_MEMBER}
# How many ward sabha visits the place page shows (the rest: GET /observations?place=).
VISITS_SHOWN = 5


def heads_of(places: Iterable[PlaceCurrent]) -> dict[UUID, Holding]:
    """The current holder of each place's own office: MP, MLA, local body head or ward
    member. A district, or a place with no one recorded, is left out. One query for all."""
    levels = {
        p.entity_id: HEAD_LEVEL.get(p.seat_type_code or "")
        or HEAD_LEVEL_BY_TYPE.get(p.place_type_code or "")
        for p in places
    }
    wanted = {level for level in levels.values() if level}
    if not wanted:
        return {}
    out: dict[UUID, Holding] = {}
    for holding in holdings(
        current_holding_rows()
        .filter(
            place_id__in=[place_id for place_id, level in levels.items() if level],
            post__post__role_code__in=[r for r, lvl in LEVEL_BY_ROLE.items() if lvl in wanted],
        )
        .order_by("place_id", "-start_on", "entity_id")
    ):
        place_id = holding.place.entity_id
        if LEVEL_BY_ROLE.get(holding.role_code) == levels[place_id]:
            out.setdefault(place_id, holding)
    return out


class PlaceCards:
    """What the cards of one page of places show beside their own row, read together."""

    def __init__(self, places: Sequence[PlaceCurrent]) -> None:
        self.heads = heads_of(places)
        self.counts = helpers.card_counts(places)


def place_ref(place: PlaceCurrent | None, **extra: Any) -> dict[str, Any] | None:
    if place is None:
        return None
    return {"id": place.public_id, "name": place.name, **extra}


def _current(entity: Any) -> PlaceCurrent | None:
    try:
        return entity.place_current if entity is not None else None  # type: ignore[no-any-return]
    except ObjectDoesNotExist:
        return None


class PlaceCardSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """A place in a list: name, kind, number and its official code (each sourced)."""

    id = serializers.ReadOnlyField(source="public_id")
    type = serializers.ReadOnlyField(source="place_type_code")
    name = FactTextField("name")
    slug = serializers.ReadOnlyField()
    seat_type = serializers.ReadOnlyField(source="seat_type_code")
    number = serializers.SerializerMethodField()
    delimitation_year = serializers.ReadOnlyField()
    local_body_type = serializers.ReadOnlyField(source="local_body_type_code")
    lgd_code = FactField("lgd_code")

    def get_number(self, obj: PlaceCurrent) -> int | None:
        return obj.eci_number if obj.eci_number is not None else obj.ward_number


class PlaceListSerializer(PlaceCardSerializer):
    """A card with its head and counts, from context["cards"] (PlaceCards of the page)."""

    ward_count = serializers.SerializerMethodField()
    local_body_count = serializers.SerializerMethodField()
    local_body = serializers.SerializerMethodField()
    head = serializers.SerializerMethodField()

    def get_head(self, obj: PlaceCurrent) -> dict[str, Any] | None:
        """Who holds the place's own office now, as the card shows it (person, role, party)."""
        holding = self.context["cards"].heads.get(obj.entity_id)
        if holding is None:
            return None
        return {
            "person": person_ref(holding.person),
            "role": holding.role_code,
            "party": party_value(holding),
        }

    def get_ward_count(self, obj: PlaceCurrent) -> int:
        return int(self.context["cards"].counts[obj.entity_id][1])

    def get_local_body_count(self, obj: PlaceCurrent) -> int:
        return int(self.context["cards"].counts[obj.entity_id][0])

    def get_local_body(self, obj: PlaceCurrent) -> dict[str, Any] | None:
        return place_ref(_current(obj.local_body))


class PlaceDetailSerializer(PlaceCardSerializer):
    """The place page: header, counts, who represents it, and how well it is checked."""

    local_body = serializers.SerializerMethodField()
    lok_sabha_seat = serializers.SerializerMethodField()
    assembly_seats = serializers.SerializerMethodField()
    district = serializers.SerializerMethodField()
    districts = serializers.SerializerMethodField()
    summary = serializers.SerializerMethodField()
    representatives = serializers.SerializerMethodField()
    ward_sabha_visits = serializers.SerializerMethodField()
    coverage = serializers.SerializerMethodField()
    updated_at = serializers.SerializerMethodField()
    check = serializers.SerializerMethodField()

    def get_local_body(self, obj: PlaceCurrent) -> dict[str, Any] | None:
        body = _current(obj.local_body)
        return place_ref(body, slug=body.slug) if body else None

    def get_district(self, obj: PlaceCurrent) -> dict[str, Any] | None:
        """The one district of the place; None when a seat spans several (see districts)."""
        return place_ref(helpers.district_of(obj))

    def get_districts(self, obj: PlaceCurrent) -> list[dict[str, Any] | None]:
        """Every district the place lies in (a Lok Sabha seat often spans two)."""
        return [place_ref(d) for d in helpers.districts_of(obj)]

    def get_ward_sabha_visits(self, obj: PlaceCurrent) -> Any:
        """The latest ward sabha visits in the place's wards, newest first."""
        rows = [
            r
            for r in observations_in_wards(helpers.descendant_ids(obj))
            if r.kind == WARD_SABHA_VISIT
        ][:VISITS_SHOWN]
        return ObservationSerializer(rows, many=True, context=self.context).data

    def get_coverage(self, obj: PlaceCurrent) -> list[dict[str, Any]]:
        """The coverage register: per dataset, available, partial, missing, requested (by
        RTI), not added yet or later phase. Drives the designed empty states."""
        return helpers.coverage_register(obj)

    def get_lok_sabha_seat(self, obj: PlaceCurrent) -> dict[str, Any] | None:
        seat = helpers.lok_sabha_seat_of(obj)
        return place_ref(seat, number=seat.eci_number) if seat else None

    def get_assembly_seats(self, obj: PlaceCurrent) -> list[dict[str, Any]]:
        return [
            {"id": s.public_id, "name": s.name, "number": s.eci_number}
            for s in helpers.assembly_seats_of(obj)
        ]

    def get_summary(self, obj: PlaceCurrent) -> dict[str, Any]:
        counts = helpers.scope_counts(obj)
        ids = counts["place_ids"]
        works = scope_work_summary(ids)
        promises = scope_promise_summary(ids)
        strip_roles = [role for role, level in LEVEL_BY_ROLE.items() if level in STRIP_LEVELS]
        people = (
            current_holding_rows()
            .filter(place_id__in=ids, post__post__role_code__in=strip_roles)
            .count()
        )
        return {
            "assembly_seat_count": counts["assembly_seat_count"],
            "local_body_count": counts["local_body_count"],
            "local_body_counts": counts["local_body_counts"],
            "ward_count": counts["ward_count"],
            "people_in_office": people,
            "work_count": works["work_count"],
            "completed_work_count": works["completed_work_count"],
            "money": {
                "sanctioned_paise": works["sanctioned_paise"],
                "released_paise": works["released_paise"],
                "spent_paise": works["spent_paise"],
                "works_left_out": works["works_left_out"],
            },
            "promise_count": promises["promise_count"],
            "moving_promise_count": promises["moving_promise_count"],
            "debt": place_debt(obj.entity_id),
        }

    def get_representatives(self, obj: PlaceCurrent) -> Any:
        return RepresentativeSerializer(
            representatives_of(obj, STRIP_LEVELS), many=True, context=self.context
        ).data

    def get_updated_at(self, obj: PlaceCurrent) -> Any:
        return last_changed_at(obj.entity_id)

    def get_check(self, obj: PlaceCurrent) -> dict[str, Any] | None:
        return check_summary(obj.entity_id)


class WardSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """A ward in a local body's grid: its number, member and party."""

    id = serializers.ReadOnlyField(source="place.public_id")
    number = serializers.ReadOnlyField(source="place.ward_number")
    member = serializers.SerializerMethodField()
    party = serializers.SerializerMethodField()

    def get_member(self, obj: Any) -> dict[str, Any] | None:
        holding = obj.holding
        if holding is None:
            return None
        return {"id": holding.person.public_id, "name": holding.person.name}

    def get_party(self, obj: Any) -> dict[str, Any] | None:
        holding = obj.holding
        return None if holding is None else party_value(holding)


class CompositionPartySerializer(serializers.Serializer):  # type: ignore[type-arg]
    party = serializers.ReadOnlyField()
    seat_count = serializers.ReadOnlyField()


class CompositionSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """Seats per party in a local council ('Council, 2025 to 2030')."""

    term = serializers.ReadOnlyField()
    seat_total = serializers.ReadOnlyField()
    majority_needed = serializers.ReadOnlyField()
    parties = CompositionPartySerializer(many=True)


class TermSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """One term of a seat ('One seat, four terms')."""

    term = serializers.ReadOnlyField(source="term_key")
    role = serializers.ReadOnlyField(source="role_code")
    is_current = serializers.ReadOnlyField()
    person = serializers.SerializerMethodField()
    party = serializers.SerializerMethodField()
    start_on = serializers.SerializerMethodField()

    def get_person(self, obj: Any) -> dict[str, Any]:
        return {"id": obj.person.public_id, "name": obj.person.name, "slug": obj.person.slug}

    def get_party(self, obj: Any) -> Any:
        return self.context["facts"](party_value(obj), obj.fact_refs.get("party"))

    def get_start_on(self, obj: Any) -> Any:
        return self.context["facts"](obj.start_on, obj.fact_refs.get("start_on"))


class BodyTermSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """One term of a local council."""

    term = serializers.ReadOnlyField(source="term_key")
