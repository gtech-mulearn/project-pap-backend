from django.urls import path, re_path

from pap.api.places import views

# OCD IDs contain "/", so they are matched as a path; the sub-resources come first.
urlpatterns = [
    path("places", views.PlaceListView.as_view(), name="place-list"),
    re_path(
        r"^places/(?P<public_id>ocd-division/.+)/representatives$",
        views.PlaceRepresentativesView.as_view(),
        name="place-representatives",
    ),
    re_path(
        r"^places/(?P<public_id>ocd-division/.+)/wards$",
        views.PlaceWardsView.as_view(),
        name="place-wards",
    ),
    re_path(
        r"^places/(?P<public_id>ocd-division/.+)/composition$",
        views.PlaceCompositionView.as_view(),
        name="place-composition",
    ),
    re_path(
        r"^places/(?P<public_id>ocd-division/.+)/terms$",
        views.PlaceTermsView.as_view(),
        name="place-terms",
    ),
    re_path(
        r"^places/(?P<public_id>ocd-division/.+)$",
        views.PlaceDetailView.as_view(),
        name="place-detail",
    ),
]
