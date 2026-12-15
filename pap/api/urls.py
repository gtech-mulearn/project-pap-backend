"""Routes of /api/v1/: one include per topic folder. Place IDs are OCD division IDs, which
contain '/', so those routes are regular expressions (see each topic's urls.py)."""

from django.urls import include, path

app_name = "api"

urlpatterns = [
    path("", include("pap.api.elections.urls")),  # first: it owns places/{id}/elections
    path("", include("pap.api.places.urls")),
    path("", include("pap.api.people.urls")),
    path("", include("pap.api.declarations.urls")),
    path("", include("pap.api.parties.urls")),
    path("", include("pap.api.manifestos.urls")),
    path("", include("pap.api.promises.urls")),
    path("", include("pap.api.works.urls")),
    path("", include("pap.api.observations.urls")),
    path("", include("pap.api.funds.urls")),
    path("", include("pap.api.records.urls")),
    path("", include("pap.api.search.urls")),
    path("", include("pap.api.changes.urls")),
    path("", include("pap.api.overview.urls")),
    path("", include("pap.api.reports.urls")),
]
