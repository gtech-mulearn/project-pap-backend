"""Field observation endpoint.

GET /observations   site checks and ward sabha visits, newest first. One of `work` (a work
                    ID) or `place` (a place ID; wards inside it) is required; `kind` is
                    `work_site_check` or `ward_sabha_visit`.
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics

from pap.api.common.facts import live
from pap.api.common.mixins import ApiViewMixin, NoHistoryMixin
from pap.api.common.pagination import read_paging
from pap.api.observations import helpers
from pap.api.observations.serializers import ObservationSerializer
from pap.api.places.helpers import descendant_ids, get_place
from pap.db.models import WorkCurrent, WorkPlace
from pap.util.response import bad_request, not_found


class ObservationListView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    query_names = frozenset({"kind", "place", "work"})
    serializer_class = ObservationSerializer

    def initial(self, request: Any, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        read_paging(request)

    def get_queryset(self) -> list[helpers.ObservationRow]:
        params = self.request.query_params
        kind = params.get("kind")
        if kind and kind not in helpers.KINDS:
            raise bad_request(f"kind must be one of {', '.join(helpers.KINDS)}")
        rows = helpers.observation_queryset()
        if params.get("work"):
            work = WorkCurrent.objects.filter(public_id=params["work"]).first()
            if work is None:
                raise not_found("work")
            rows = rows.filter(work_id=work.entity_id)
        elif params.get("place"):
            place_ids = descendant_ids(get_place(params["place"]))
            works = live(WorkPlace.objects.filter(place_id__in=place_ids)).values("work_id")
            rows = rows.filter(ward_id__in=place_ids) | rows.filter(work_id__in=works)
        else:
            raise bad_request("work or place is required")
        if kind:
            rows = rows.filter(visit_kind_code=kind)
        return helpers.observation_rows(rows)
