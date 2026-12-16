"""Staff routes (/staff/v1/): not part of the public read-only API."""

from django.urls import path

from pap.staff.records import FieldView, KindRecordsView, KindsView, RecordView, RestoreView
from pap.staff.uploads import CollectionCheckView, CollectionUploadView

urlpatterns = [
    path("collection-uploads/check", CollectionCheckView.as_view(), name="collection-check"),
    path("collection-uploads", CollectionUploadView.as_view(), name="collection-upload"),
    path("kinds", KindsView.as_view(), name="staff-kinds"),
    path("kinds/<str:kind>/records", KindRecordsView.as_view(), name="staff-kind-records"),
    # Record IDs hold "/" (and an encoded "#"), so they are matched as paths; the longer
    # routes come first.
    path("records/<path:ref>/restore", RestoreView.as_view(), name="staff-record-restore"),
    path(
        "records/<path:ref>/fields/<str:field_key>",
        FieldView.as_view(),
        name="staff-record-field",
    ),
    path("records/<path:ref>", RecordView.as_view(), name="staff-record"),
]
