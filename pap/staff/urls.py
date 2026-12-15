"""Staff routes (/staff/v1/): not part of the public read-only API."""

from django.urls import path

from pap.staff.uploads import CollectionUploadView

urlpatterns = [
    path("collection-uploads", CollectionUploadView.as_view(), name="collection-upload"),
]
