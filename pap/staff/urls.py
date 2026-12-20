"""Staff routes (/staff/v1/): not part of the public read-only API."""

from django.urls import include, path

from pap.accounts.admin_views import UsersView
from pap.staff.records import (
    BoundariesView,
    BulkVerifyView,
    CitedByView,
    CoverageView,
    DocumentFileView,
    DocumentsView,
    ExternalIdRetireView,
    ExternalIdsView,
    FieldView,
    HistoryView,
    ImagesView,
    KindRecordsView,
    KindsView,
    ListsView,
    LocalBodyTypesView,
    LocalBodyTypeView,
    MergeQueueResolveView,
    MergeQueueView,
    MergeReverseView,
    MergesView,
    NamedTableView,
    ObservationSourcesView,
    OptionsView,
    PeopleView,
    PersonView,
    RecordView,
    ReportActionView,
    ReportsView,
    ReportView,
    RestoreView,
    RtiCloseView,
    RtiReplyView,
    RtiRequestsView,
    RtiRequestView,
    SectionsView,
    TopicLabelsView,
    TopicLabelView,
    TopicsView,
    TopicView,
    UnverifiedView,
    VerifyView,
)
from pap.staff.uploads import CollectionCheckView, CollectionUploadView

# Tables of a kind under readable paths (notes A3, A11, A14, A15, A16).
NAMED_TABLES = {
    "posts": "post",
    "house-terms": "legislature_term",
    "office-terms": "office_term",
    "elections": "election",
    "sources": "source_record",
}

urlpatterns = [
    path("auth/", include("pap.accounts.urls")),
    path("users", UsersView.as_view(), name="staff-users"),
    path("users/", include("pap.accounts.admin_urls")),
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
    path("reports", ReportsView.as_view(), name="staff-reports"),
    path("reports/<str:reference>", ReportView.as_view(), name="staff-report"),
    path(
        "reports/<str:reference>/<str:action>",
        ReportActionView.as_view(),
        name="staff-report-action",
    ),
    path("documents", DocumentsView.as_view(), name="staff-documents"),
    path("documents/<str:ref>/file", DocumentFileView.as_view(), name="staff-document-file"),
    path("unverified", UnverifiedView.as_view(), name="staff-unverified"),
    path("verify", BulkVerifyView.as_view(), name="staff-verify"),
    path("merge-queue", MergeQueueView.as_view(), name="staff-merge-queue"),
    path(
        "merge-queue/<uuid:pk>/resolve",
        MergeQueueResolveView.as_view(),
        name="staff-merge-queue-resolve",
    ),
    path("merges", MergesView.as_view(), name="staff-merges"),
    path("merges/<uuid:pk>/reverse", MergeReverseView.as_view(), name="staff-merge-reverse"),
    path("rti-requests", RtiRequestsView.as_view(), name="staff-rti-requests"),
    path("rti-requests/<uuid:pk>", RtiRequestView.as_view(), name="staff-rti-request"),
    path("rti-requests/<uuid:pk>/replies", RtiReplyView.as_view(), name="staff-rti-replies"),
    path("rti-requests/<uuid:pk>/close", RtiCloseView.as_view(), name="staff-rti-close"),
    path("kinds/<str:kind>/records", KindRecordsView.as_view(), name="staff-kind-records"),
    *[
        path(route, NamedTableView.as_view(kind=kind), name=f"staff-{route}")
        for route, kind in NAMED_TABLES.items()
    ],
    path("options/<str:kind>", OptionsView.as_view(), name="staff-options"),
    path("lists", ListsView.as_view(), name="staff-lists"),
    path("people", PeopleView.as_view(), name="staff-people"),
    path("people/<path:ref>", PersonView.as_view(), name="staff-person"),
    # Record IDs hold "/" (and an encoded "#"), so they are matched as paths; the longer
    # routes come first.
    path("records/<path:ref>/restore", RestoreView.as_view(), name="staff-record-restore"),
    path("records/<path:ref>/sections", SectionsView.as_view(), name="staff-record-sections"),
    path("records/<path:ref>/history", HistoryView.as_view(), name="staff-record-history"),
    path("records/<path:ref>/cited-by", CitedByView.as_view(), name="staff-record-cited-by"),
    path("records/<path:ref>/verify", VerifyView.as_view(), name="staff-record-verify"),
    path("records/<path:ref>/images", ImagesView.as_view(), name="staff-record-images"),
    path("records/<path:ref>/boundaries", BoundariesView.as_view(), name="staff-record-boundaries"),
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
