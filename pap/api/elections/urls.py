from django.urls import path, re_path

from pap.api.elections import views

# Included before the places routes: it owns places/{id}/elections (OCD IDs contain "/").
urlpatterns = [
    re_path(
        r"^places/(?P<public_id>ocd-division/.+)/elections$",
        views.PlaceElectionsView.as_view(),
        name="place-elections",
    ),
    path("elections", views.ElectionListView.as_view(), name="elections"),
    re_path(
        r"^elections/(?P<election_id>pap-election:.+)$",
        views.ElectionDetailView.as_view(),
        name="election",
    ),
    path("contests", views.ContestListView.as_view(), name="contests"),
    re_path(
        r"^contests/(?P<contest_id>pap-contest:.+)$",
        views.ContestDetailView.as_view(),
        name="contest",
    ),
]
