"""Staff routes (/staff/v1/): not part of the public read-only API."""

from django.urls import path

from pap.staff.records import (
    CoverageView,
    ExternalIdRetireView,
    ExternalIdsView,
    FieldView,
    KindRecordsView,
    KindsView,
    LocalBodyTypesView,
    LocalBodyTypeView,
    ObservationSourcesView,
    RecordView,
    RestoreView,
    TopicLabelsView,
    TopicLabelView,
    TopicsView,
    TopicView,
)
from pap.staff.uploads import CollectionCheckView, CollectionUploadView

urlpatterns = [
    path("collection-uploads/check", CollectionCheckView.as_view(), name="collection-check"),
    path("collection-uploads", CollectionUploadView.as_view(), name="collection-upload"),
    path("kinds", KindsView.as_view(), name="staff-kinds"),
    path("topics", TopicsView.as_view(), name="staff-topics"),
    path("topics/<str:code>", TopicView.as_view(), name="staff-topic"),
    path(
        "topics/<str:code>/organisations",
        TopicLabelsView.as_view(),
        name="staff-topic-organisations",
    ),
    path(
        "topics/<str:code>/organisations/<path:ref>",
        TopicLabelView.as_view(),
        name="staff-topic-organisation",
    ),
    path("local-body-types", LocalBodyTypesView.as_view(), name="staff-local-body-types"),
    path("local-body-types/<str:code>", LocalBodyTypeView.as_view(), name="staff-local-body-type"),
    path("coverage", CoverageView.as_view(), name="staff-coverage"),
    path("kinds/<str:kind>/records", KindRecordsView.as_view(), name="staff-kind-records"),
    # Record IDs hold "/" (and an encoded "#"), so they are matched as paths; the longer
    # routes come first.
    path("records/<path:ref>/restore", RestoreView.as_view(), name="staff-record-restore"),
    path(
        "records/<path:ref>/external-ids",
        ExternalIdsView.as_view(),
        name="staff-record-external-ids",
    ),
    path(
        "records/<path:ref>/observation-sources",
        ObservationSourcesView.as_view(),
        name="staff-record-observation-sources",
    ),
    path(
        "external-ids/<uuid:pk>/retire",
        ExternalIdRetireView.as_view(),
        name="staff-external-id-retire",
    ),
    path(
        "records/<path:ref>/fields/<str:field_key>",
        FieldView.as_view(),
        name="staff-record-field",
    ),
    path("records/<path:ref>", RecordView.as_view(), name="staff-record"),
]
