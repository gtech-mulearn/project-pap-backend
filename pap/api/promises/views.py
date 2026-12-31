"""Promise endpoints (Django REST framework generic views and mixins).

GET /promises         promises (?place= ?manifesto= ?person= ?topic= ?status=
                      ?issuer= ?election=), with counts per status; ?issuer= and
                      ?election= keep those of the manifestos of one party or front, or of
                      one election; ?person= keeps the promises of the manifestos that person
                      stood on (their own, their party's or their front's)
GET /promises/{id}    one promise with the works linked to it
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from rest_framework import generics
from rest_framework.request import Request
from rest_framework.response import Response

from pap.api.common.constants import STATUS_CODES
from pap.api.common.mixins import ApiViewMixin, NoHistoryMixin
from pap.api.common.pagination import read_paging
from pap.api.places.helpers import descendant_ids, get_place
from pap.api.promises import serializers as s
from pap.api.promises.helpers import PromiseRow, promise_queryset, promise_rows, promises_in
from pap.util.response import bad_request, not_found


class PromiseListView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    query_names = frozenset(
        {"place", "manifesto", "issuer", "election", "person", "topic", "status"}
    )
    serializer_class = s.PromiseSerializer
    status_counts: dict[str, int]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        read_paging(request)  # a wrong limit or offset is answered before anything else

    def get_queryset(self) -> list[PromiseRow]:
        params = self.request.query_params
        rows = promise_queryset()
        if params.get("place"):
            rows = promises_in(descendant_ids(get_place(params["place"])))
        if params.get("manifesto"):
            rows = rows.filter(manifesto__public_id=params["manifesto"])
        if params.get("issuer") or params.get("election"):
            from pap.api.manifestos.helpers import filter_manifestos, manifesto_queryset

            manifestos = filter_manifestos(
                manifesto_queryset(), params.get("issuer"), params.get("election")
            )
            rows = rows.filter(manifesto_id__in=manifestos.values("id_id"))
        if params.get("person"):
            from pap.api.people.manifestos import manifesto_ids_for

            rows = rows.filter(manifesto_id__in=list(manifesto_ids_for(params["person"])))
        if params.get("topic"):
            rows = rows.filter(topic_code=params["topic"])
        status = params.get("status")
        if status and status not in STATUS_CODES:
            raise bad_request(f"status must be one of {', '.join(STATUS_CODES)}")
        found = promise_rows(list(rows))
        # The counts ignore the status filter, so the site can show every tab's number.
        self.status_counts = dict(Counter(r.status or "" for r in found))
        return [r for r in found if r.status == status] if status else found

    def get_paginated_response(self, data: Any) -> Response:
        response: Response = super().get_paginated_response(data)
        response.data["meta"]["status_counts"] = self.status_counts
        return response


class PromiseDetailView(ApiViewMixin, generics.RetrieveAPIView):
    serializer_class = s.PromiseDetailSerializer

    def get_object(self) -> PromiseRow:
        promise = promise_queryset().filter(public_id=self.kwargs["promise_id"]).first()
        if promise is None:
            raise not_found("promise")
        return promise_rows([promise])[0]
