"""Declaration endpoints (ECI Form 26 affidavits).

GET /affidavits?person=   the affidavits a person filed, newest first (summaries)
GET /affidavits/{id}      the full declaration: personal details, education, assets,
                          liabilities, criminal cases as declared, and the source

Affidavit IDs contain '#' and '@': URL-encode them (%23, %40) in the path.
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics

from pap.api.common.mixins import ApiViewMixin, NoHistoryMixin
from pap.api.declarations import helpers
from pap.api.declarations import serializers as s
from pap.api.people.helpers import get_person
from pap.util.response import bad_request


class DeclarationListView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    query_names = frozenset({"person"})
    serializer_class = s.DeclarationSummarySerializer
    pagination_class = None

    def get_queryset(self) -> list[Any]:
        person_id = self.request.query_params.get("person")
        if not person_id:
            raise bad_request("person is required (a pap-person: ID)")
        rows = list(helpers.affidavits_of(get_person(person_id)))
        return helpers.declarations(rows, with_lines=False)


class DeclarationDetailView(NoHistoryMixin, ApiViewMixin, generics.RetrieveAPIView):
    serializer_class = s.DeclarationSerializer

    def get_object(self) -> helpers.Declaration:
        return helpers.get_affidavit(self.kwargs["affidavit_id"])
