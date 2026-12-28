"""Manifesto endpoints.

GET /manifestos         manifestos (?issuer= ?election= ?place= ?person=), issuers alphabetical,
                        each with its promise count and counts per computed status;
                        ?person= keeps the manifestos that person stood on (their own,
                        their party's or their front's: pap/api/people/manifestos.py)
GET /manifestos/{id}    one manifesto: details, source, promises per topic
                        (its promises are listed by GET /promises?manifesto={id})

Manifesto IDs contain '#': URL-encode it (%23) in the path.
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics

from pap.api.common.mixins import ApiViewMixin, NoHistoryMixin
from pap.api.common.pagination import read_paging
from pap.api.manifestos import helpers
from pap.api.manifestos import serializers as s
from pap.api.places.helpers import descendant_ids, get_place


class ManifestoListView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    query_names = frozenset({"issuer", "election", "person", "place"})
    serializer_class = s.ManifestoSerializer

    def initial(self, request: Any, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        read_paging(request)

    def get_queryset(self) -> list[helpers.ManifestoRow]:
        params = self.request.query_params
        place_ids = descendant_ids(get_place(params["place"])) if params.get("place") else None
        rows = helpers.filter_manifestos(
            helpers.manifesto_queryset(),
            issuer=params.get("issuer"),
            election=params.get("election"),
            place_ids=place_ids,
        )
        if params.get("person"):
            from pap.api.people.manifestos import manifesto_ids_for

            rows = rows.filter(id_id__in=list(manifesto_ids_for(params["person"])))
        return helpers.manifesto_rows(list(rows))


class ManifestoDetailView(NoHistoryMixin, ApiViewMixin, generics.RetrieveAPIView):
    serializer_class = s.ManifestoDetailSerializer

    def get_object(self) -> helpers.ManifestoRow:
        return helpers.get_manifesto(self.kwargs["manifesto_id"])
